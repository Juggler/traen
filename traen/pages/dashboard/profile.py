"""The Profile's builder (its Overview and Zones tabs), off the snapshot's own reads:

  1. the goals (``goals``): what the athlete aims at, in the plan store's words; their week (``schedule``): what they
     can do when; and their own limits, preferences and equipment (``profile_entries``);
  2. the body: each measure's newest value, the number its Stats card leads with
     (``wellness.BodyFigure``), and where nothing newer was measured the value the athlete stated (a
     standing fact's ``declares``, `traen.plan.items_read.declared_values`). The Profile keeps no copy
     of a measured value: it showed the stated ones alone, however old, beside the Garmin readings;
  3. who the athlete is: the sex on their own record (`athletes.sex`), and the day of birth and the
     height they stated;
  4. the athlete's episodes, as the injuries and illnesses, each with the rules in force it set;
  5. the training-zone grid: every sport, in both its prescribing metric (power or pace) and heart
     rate, computed from the threshold pipeline's live anchors, never by hand (the AGENTS.md rule),
     via the shared zone defaults in `traen.zone_defaults`. Each table carries what its anchor rests
     on: its day, the FTP's W/kg (`weight_measures.print_w_per_kg`) and the sport's maximum heart rate.

Everything degrades gracefully: when the DB carries no threshold evidence yet, each zone surface
ships an `unavailable` reason rather than vanishing.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.models import (
    AnchorId,
    AnchorSport,
)
from traen.analytics.threshold_state.status import STALE_BANDS
from traen.analytics.weight_measures import print_w_per_kg, w_per_kg_text
from traen.clock_text import clock_text
from traen.db.context import current_athlete_id
from traen.db.errors import log_swallowed
from traen.db.identity import Athlete
from traen.db.models import WellnessMetric
from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE
from traen.pages.dashboard.goals import build_goals
from traen.pages.dashboard.profile_entries import build_profile_entries
from traen.pages.dashboard.schedule import build_my_week
from traen.pages.dashboard.wellness import BodyFigure, build_wellness_views
from traen.plan.items_read import DeclaredValue, declared_values, illness_spans, profile_episodes
from traen.schemas.dashboard import (
    InjuryRule,
    ProfileBody,
    ProfileBodyRow,
    ProfileFlag,
    ProfileInjury,
    ProfilePayload,
    ProfilePerKg,
    ProfileZone,
    ProfileZoneScale,
)
from traen.schemas.plan_items import WPerKgMeasure
from traen.zone_defaults import (
    BIKE_HR_DEFAULTS,
    BIKE_POWER_DEFAULTS,
    RUN_HR_DEFAULTS,
    RUN_PACE_DEFAULTS,
    SWIM_PACE_DEFAULTS,
    ZONE_RANKS,
    ZoneBoundary,
)

logger = structlog.get_logger(__name__)

_EN = "–"  # en-dash for ranges (Traen micro-format)


def _age(dob: dt.date, as_of: dt.date) -> int:
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def _fmt_pace_per_km(mps: float) -> str:
    return f"{clock_text(1000.0 / mps)} /km"


def _fmt_pace_per_100m(mps: float) -> str:
    return f"{clock_text(100.0 / mps)} /100 m"


#: The body's rows, in the order the Profile shows them: the measure, the value the athlete may have
#: stated for it, its name and its unit.
_BODY_ROWS = (
    (WellnessMetric.WEIGHT, "weight_kg", "Weight", "kg"),
    (WellnessMetric.RESTING_HR, "resting_hr", "Resting HR", "bpm"),
    (WellnessMetric.OVERNIGHT_HRV, "hrv_ms", "HRV", "ms"),
)


def body_rows(figures: Mapping[WellnessMetric, BodyFigure],
              declared: Mapping[str, DeclaredValue]) -> list[ProfileBodyRow]:
    """The body as it stands: each measure's newest value, by one rule. The later day wins, the newest
    measured or the stated, a tie going to the measurement; a statement with no day stands only where nothing was
    measured. So an athlete with no scale, or whose last weigh-in is long ago, has the weight they gave,
    and a statement never stands over a newer measurement. A stated value is marked as the athlete's own
    (E-S126) and is compared with nothing: a stated HRV names no metric or window (E-S86)."""
    out: list[ProfileBodyRow] = []
    for metric, name, label, unit in _BODY_ROWS:
        figure, said = figures.get(metric), declared.get(name)
        if said is not None and said.name == name and (
                figure is None or (said.said_on is not None and said.said_on > figure.measured_on)):
            out.append(ProfileBodyRow(label=label, value=_num(said.value), unit=unit, on=said.said_on, stated=True))
        elif figure is not None:
            out.append(ProfileBodyRow(
                label=f"{label}, 7 nights" if figure.seven_day else label,
                value=f"{figure.value:.1f}" if metric is WellnessMetric.WEIGHT else f"{figure.value:.0f}", unit=unit,
                on=figure.on, usual=f"{figure.usual:.0f} {unit}" if figure.usual is not None else None))
    return out


def you_line(athlete: Athlete | None, declared: Mapping[str, DeclaredValue], as_of: dt.date) -> str | None:
    """Who the athlete is, on one line ("Female, 37 years, 180 cm"): the sex on their own record
    (``athletes.sex``), which the HR load is weighted by, their age today and their height as they
    stated them. What is not known is left out; None with none of it."""
    said = {value.name: value.value for value in declared.values()}
    parts = [athlete.sex if athlete is not None else None,
             f"{_age(said['born_on'], as_of)} years" if "born_on" in said else None,
             f"{_num(said['height_cm'])} cm" if "height_cm" in said else None]
    return ", ".join(part for part in parts if part) or None


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def build_body(
    session: Session, *, as_of: dt.date, figures: Mapping[WellnessMetric, BodyFigure] | None = None,
) -> ProfileBody:
    """The athlete's body on their day ``as_of``, and what they stated of it for the form they change that in.
    ``figures`` is each measure's newest, as the snapshot's body cards read it; read here where none is given, for the
    answer to a value just stated."""
    if figures is None:
        figures = build_wellness_views(session, as_of=as_of, illnesses=illness_spans(session, today=as_of)).figures
    declared = declared_values(session)
    said = {value.name: value.value for value in declared.values()}
    weight = declared.get("weight_kg")
    return ProfileBody(
        body=body_rows(figures, declared),
        you=you_line(session.get(Athlete, current_athlete_id()), declared, as_of),
        born_on=said.get("born_on"), height_cm=said.get("height_cm"),
        weight_today=weight.value if weight is not None and weight.said_on == as_of else None)


class _Anchor(BaseModel):
    """One authoritative anchor, with the facts the display must keep apart.

    `stale` is about AGE and nothing else. `prescribing` is about TRUST — whether
    the pipeline will let this anchor set zones and session targets. They are
    independent: a value declared yesterday is fresh and untrusted at once, and
    an aging protocol test is trusted and old. Collapsing them into one boolean
    is what made the dashboard call a one-day-old CSS test "stale".
    """

    model_config = ConfigDict(frozen=True)

    value: float
    on: dt.date | None = None        # the source day: the test, the reading or the declaration it rests on
    stale: bool                      # age crossed this anchor's staleness band
    prescribing: bool                # usable_for_zone_setting — drives real targets
    limiting: tuple[str, ...] = ()   # the pipeline's own reasons, when it is not


def _load_anchors(session: Session, as_of: dt.date) -> dict[tuple[AnchorSport, AnchorId], _Anchor]:
    """Fetch authoritative anchors keyed by (sport, anchor_id); empty when the pipeline selects
    none, which leaves each zone table saying what would set it.

    Read at the instant that ends the athlete's day ``as_of`` (``normalise_as_of``), as the tools
    read it: a test done today is on Zones today. Any error in the read propagates: a failed read
    is a failure, never an untested athlete."""
    from traen.analytics.threshold_state.service import get_threshold_state
    from traen.analytics.zones_view import normalise_as_of

    result = get_threshold_state(
        # All three sports explicitly: the default resolves to whichever
        # sports happen to carry a recent candidate, which would silently
        # drop a sport's zone tables from the grid rather than showing them
        # as untested.
        sports=[AnchorSport.CYCLING, AnchorSport.RUNNING, AnchorSport.SWIMMING],
        anchor_ids=None, anchor_families=None,
        as_of=normalise_as_of(as_of),
        include_candidates=False,
        max_candidates_per_anchor=1, include_stale_candidates=False, session=session,
        include_execution_flags=False,
    )
    out: dict[tuple[AnchorSport, AnchorId], _Anchor] = {}
    for sport, state in result.sport_states.items():
        conf_by_id = {c.anchor_id: c for c in state.confidence.per_anchor}
        for a in state.interpretation.authoritative_anchors:
            # Non-positive is nonsense for every anchor here and would divide by
            # zero in the pace math — drop it at the one ingest point rather than
            # guarding each formatter.
            if a.value is None or a.value <= 0:
                continue
            conf = conf_by_id.get(a.anchor_id)
            out[(sport, a.anchor_id)] = _Anchor(
                value=a.value, on=a.source_date,
                stale=a.staleness_band in STALE_BANDS,
                # The pipeline's own verdict, not a re-derivation: this is the
                # exact flag zones_view and build_threshold_dict filter on, so
                # the page cannot claim a prescribing anchor the exporter skips.
                prescribing=bool(conf and conf.usable_for_zone_setting),
                limiting=tuple(conf.limiting_factors) if conf else (),
            )
    return out


#: The pipeline states its limiting factors in its own vocabulary. This page is
#: read by the athlete, so the known ones are said in words they can act on;
#: anything unmapped falls through verbatim rather than being dropped.
_LIMITING_COPY = {
    "best source is manual_entry": "it was self-reported rather than measured from a completed test",
    "best source is vendor_estimate": "it came from a device estimate rather than a test",
    "best source is submax_model": "it was modelled from submaximal data rather than a test",
    "best source is workout_derived": "it was inferred from ordinary training rather than a test",
    "evidence is very stale": "the evidence behind it is very old",
    "major disagreement between trustworthy sources": "two trustworthy tests disagree sharply",
}


def _why_not_prescribing(anchor: _Anchor) -> str:
    reasons = [_LIMITING_COPY.get(f, f) for f in anchor.limiting]
    return "; ".join(reasons) if reasons else "the threshold pipeline does not rate it usable"


# ── Training zones ───────────────────────────────────────────────────────────
#
# One surface per (sport × metric): the metric each sport is prescribed in, plus
# heart rate, for all three sports. Band names are the PRESCRIPTION vocabulary —
# the exporter's resolver matches `{"zone": "Z5a"}` against `zone_defaults` by
# name — so they render verbatim and the descriptive label rides alongside.
#
# `tone` is the zone's intensity rank (``zone_defaults.ZONE_RANKS``): one colour, one intensity.

_COGGAN6: dict[str, str] = {  # bike power, % of FTP
    "Z1": "Active recovery", "Z2": "Endurance", "Z3": "Tempo",
    "Z4": "Threshold", "Z5": "VO₂max", "Z6": "Anaerobic",
}
_FRIEL7: dict[str, str] = {  # bike HR, run HR, run pace — Friel's names
    "Z1": "Recovery", "Z2": "Aerobic", "Z3": "Tempo",
    "Z4": "Sub-threshold", "Z5a": "Super-threshold",
    "Z5b": "Aerobic capacity", "Z5c": "Anaerobic capacity",
}
_CSS6: dict[str, str] = {  # swim pace, % of CSS speed
    "Recovery": "Easy, technique", "Endurance": "Aerobic base", "Tempo": "Just below CSS",
    "Threshold": "At CSS", "VO2max": "Fast aerobic", "Sprint": "Speed",
}

#: Boundaries stay out of the Pydantic surface model below — they are the shared
#: `zone_defaults` rows, and a union-typed dict field would copy and re-validate
#: them on every import for no gain.
_BAND_SETS: dict[str, tuple[list[ZoneBoundary], dict[str, str]]] = {
    "coggan6": (BIKE_POWER_DEFAULTS, _COGGAN6),
    "friel7_bike_hr": (BIKE_HR_DEFAULTS, _FRIEL7),
    "friel7_run_hr": (RUN_HR_DEFAULTS, _FRIEL7),
    "friel7_run_pace": (RUN_PACE_DEFAULTS, _FRIEL7),
    "css6": (SWIM_PACE_DEFAULTS, _CSS6),
}


class _ZoneSurface(BaseModel):
    """Static definition of one zone table on the Profile screen."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sport: str                          # "swim" | "bike" | "run"
    metric: str                         # "power" | "pace" | "heart_rate"
    metric_label: str
    #: None for a surface no anchor can populate (swim HR) — it is always
    #: rendered as its `missing` copy.
    anchor_sport: AnchorSport | None = None
    anchor_id: AnchorId | None = None
    anchor_name: str = ""               # "FTP" · "LTHR" · "CSS" · "Threshold pace"
    pct_of: str = ""                    # what the percentages are of, as printed
    band_set: str = ""                  # key into _BAND_SETS
    note: str | None = None             # basis caveat that always applies here
    missing: str                        # empty state: what is absent, and what fixes it


_ZONE_SURFACES: list[_ZoneSurface] = [
    _ZoneSurface(
        sport="swim", metric="pace", metric_label="Pace",
        anchor_sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS,
        anchor_name="CSS", pct_of="CSS", band_set="css6",
        note="Percentages are of CSS speed, so they climb as a band's paces get faster. "
             "Paces are written fast → slow, the lower number first. "
             "Swim sets are prescribed as an offset from CSS.",
        missing="No CSS anchor yet. A 400 m + 200 m time-trial test (css_400_200) sets it.",
    ),
    _ZoneSurface(
        sport="swim", metric="heart_rate", metric_label="Heart rate",
        missing="Swimming is not prescribed by heart rate: there is no swim HR anchor, and a "
                "wrist HR trace in the water is not trustworthy. Swim intensity is anchored "
                "to CSS.",
    ),
    _ZoneSurface(
        sport="bike", metric="power", metric_label="Power",
        anchor_sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP,
        anchor_name="FTP", pct_of="FTP", band_set="coggan6",
        missing="No FTP anchor yet. A 20-minute test (ftp_20min) sets it — or a ramp test "
                "(ftp_ramp) if you are newer to testing.",
    ),
    _ZoneSurface(
        sport="bike", metric="heart_rate", metric_label="Heart rate",
        anchor_sport=AnchorSport.CYCLING, anchor_id=AnchorId.LTHR_CYCLING,
        anchor_name="LTHR", pct_of="LTHR", band_set="friel7_bike_hr",
        missing="No cycling LTHR anchor yet. It cannot be read off an FTP test — it needs "
                "its own method-qualified HR test.",
    ),
    _ZoneSurface(
        sport="run", metric="pace", metric_label="Pace",
        anchor_sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE,
        anchor_name="Threshold", pct_of="speed", band_set="friel7_run_pace",
        note="Percentages are of threshold speed, not pace, so they climb as a band's paces get "
             "faster. Paces are written fast → slow, the lower number first.",
        missing="No threshold pace anchor yet. A 30-minute time-trial test "
                "(threshold_pace_30min) sets it.",
    ),
    _ZoneSurface(
        sport="run", metric="heart_rate", metric_label="Heart rate",
        anchor_sport=AnchorSport.RUNNING, anchor_id=AnchorId.LTHR_RUNNING,
        anchor_name="LTHR", pct_of="LTHR", band_set="friel7_run_hr",
        missing="No running LTHR anchor yet. It cannot be read off a pace test — it needs "
                "its own method-qualified HR test.",
    ),
]

_STALE_NOTE = "Reflects historical fitness — retest before setting intensity."
_ABS_UNIT = {"power": "W", "heart_rate": "bpm"}

#: Each sport's maximum heart rate: an anchor of the pipeline, never a stated profile value (WORKLOG D167).
_MAX_HR = {
    "bike": (AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING),
    "run": (AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING),
}


def _max_hr(anchors: dict[tuple[AnchorSport, AnchorId], _Anchor], surface: _ZoneSurface) -> str | None:
    """The sport's selected maximum heart rate, for its heart-rate table."""
    key = _MAX_HR.get(surface.sport) if surface.metric == "heart_rate" else None
    anchor = anchors.get(key) if key is not None else None
    return f"{round(anchor.value)} bpm" if anchor is not None else None


def _flags(anchor: _Anchor) -> list[ProfileFlag]:
    """The caveats on one anchor — at most one per independent fact.

    Both can fire (an old anchor is often untrusted BECAUSE it is old) and
    neither implies the other, which is the whole point of splitting them.
    """
    flags: list[ProfileFlag] = []
    if anchor.stale:
        flags.append(ProfileFlag(label="Stale", detail=_STALE_NOTE))
    if not anchor.prescribing:
        flags.append(
            ProfileFlag(
                label="Reference only",
                detail=(
                    "These bands are shown for reference but do not set session targets, "
                    f"because {_why_not_prescribing(anchor)}."
                ),
            )
        )
    return flags
_PACE_UNIT = {"run": (1000.0, "/km"), "swim": (100.0, "/100 m")}


def _pct(frac: float) -> str:
    return str(int(round(frac * 100)))


def _pct_range(lo: float, hi: float | None, pct_of: str) -> str:
    if hi is None:
        return f"≥{_pct(lo)}% {pct_of}"
    if lo <= 0:
        return f"<{_pct(hi)}% {pct_of}"
    return f"{_pct(lo)}{_EN}{_pct(hi)}% {pct_of}"


def _abs_range(surface: _ZoneSurface, value: float, lo: float, hi: float | None) -> str:
    unit = _ABS_UNIT.get(surface.metric)
    if unit is not None:
        if hi is None:
            return f"≥{round(lo * value)} {unit}"
        if lo <= 0:
            return f"<{round(hi * value)} {unit}"
        return f"{round(lo * value)}{_EN}{round(hi * value)} {unit}"

    # Pace. The boundaries are fractions of SPEED, so a band's faster end is its
    # HIGHER fraction. A range reads low number first, as a runner reads it: the
    # faster pace, the smaller m:ss, comes first ("4:33–5:08 /km"), while the
    # percentages beside it climb. The open bottom band is "this pace or slower",
    # the open top "or faster".
    metres, pace_unit = _PACE_UNIT[surface.sport]

    def pace(frac: float) -> str:
        return clock_text(metres / (frac * value))

    if hi is None:
        return f"≤{pace(lo)} {pace_unit}"
    if lo <= 0:
        return f"≥{pace(hi)} {pace_unit}"
    return f"{pace(hi)}{_EN}{pace(lo)} {pace_unit}"


def _anchor_label(surface: _ZoneSurface, value: float) -> str:
    unit = _ABS_UNIT.get(surface.metric)
    if unit is not None:
        return f"{surface.anchor_name} {round(value)} {unit}"
    fmt = _fmt_pace_per_km if surface.sport == "run" else _fmt_pace_per_100m
    return f"{surface.anchor_name} {fmt(value)}"


def _zone_scales(anchors: dict, *, per_kg: ProfilePerKg | None = None,
                 unreadable: bool = False) -> list[ProfileZoneScale]:
    """Build every (sport × metric) zone table, present or not.

    An absent anchor yields a card carrying `unavailable` rather than no card at
    all: a zone table the athlete cannot see is indistinguishable from one that
    does not exist, and only one of those is worth a test. ``unreadable``: the read
    failed, so an anchored table says so instead of naming a test. ``per_kg`` is the
    FTP's W/kg (:func:`_per_kg`), on the table the FTP sets.
    """
    scales: list[ProfileZoneScale] = []
    for surface in _ZONE_SURFACES:
        anchor = (
            anchors.get((surface.anchor_sport, surface.anchor_id))
            if surface.anchor_id is not None
            else None
        )
        if anchor is None:
            scales.append(
                ProfileZoneScale(
                    sport=surface.sport, metric=surface.metric,
                    metric_label=surface.metric_label, anchor_label="", max_hr=_max_hr(anchors, surface),
                    unavailable=(THRESHOLDS_UNREADABLE if unreadable and surface.anchor_id is not None
                                 else surface.missing),
                )
            )
            continue

        value = anchor.value
        bands, meta = _BAND_SETS[surface.band_set]
        zones: list[ProfileZone] = []
        for band in bands:
            name = str(band["name"])
            lo = float(band["lower"])
            hi = float(band["upper"]) if band["upper"] is not None else None
            label, tone = meta.get(name, ""), ZONE_RANKS.get(name, 1)
            zones.append(
                ProfileZone(
                    name=name, label=label, tone=tone,
                    pct_range=_pct_range(lo, hi, surface.pct_of),
                    abs_range=_abs_range(surface, value, lo, hi),
                )
            )
        scales.append(
            ProfileZoneScale(
                sport=surface.sport, metric=surface.metric,
                metric_label=surface.metric_label,
                anchor_label=_anchor_label(surface, value), on=anchor.on,
                per_kg=per_kg if surface.anchor_id is AnchorId.FTP else None, max_hr=_max_hr(anchors, surface),
                note=surface.note, flags=_flags(anchor), zones=zones,
            )
        )
    return scales


def _per_kg(session: Session, as_of: dt.date) -> ProfilePerKg | None:
    """The FTP over body weight, as the measure printer gives it (``print_w_per_kg``): over the
    7-day mean of measured weight to the FTP's source day, the table's own day, else over the weight
    the athlete stated, said so with the day they gave it (E-S89, E-S126). None without an FTP or a
    weight."""
    value = print_w_per_kg(session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=as_of)
    if value.threshold.source_date is None or not value.threshold.value:
        return None
    if value.available and value.w_per_kg is not None and value.weight is not None:
        return ProfilePerKg(text=w_per_kg_text(value.w_per_kg))
    if value.declared is not None and value.declared.kg > 0:
        return ProfilePerKg(text=w_per_kg_text(value.threshold.value / value.declared.kg), stated=True,
                            stated_on=value.declared.declared_on)
    return None


def _injuries(session: Session) -> list[ProfileInjury]:
    """The athlete's episodes, injuries and illnesses, the withdrawn left out: active, then
    monitoring, then resolved (``profile_episodes``). The episode's id keys the row, since two
    episodes can share a site; the site is the location, the episode type the kind, the current state
    the note; an onset given as text stays that text, and ``ended`` is its last day with symptoms
    as stored (WORKLOG D221). The rules in force that name the episode stand with it: what it asks of
    the training."""
    return [
        ProfileInjury(id=e.id, location=e.site, status=e.status, onset=e.onset, ended=e.closed_on,
                      kind=e.episode_type, note=e.current_state,
                      rules=[InjuryRule(id=r.id or "", title=r.title, limit=r.limit) for r in e.rules])
        for e in profile_episodes(session)
    ]


def build_profile_payload(
    session: Session, *, as_of: dt.date, figures: Mapping[WellnessMetric, BodyFigure],
) -> ProfilePayload:
    """The Profile for the athlete the session is scoped to, on their day ``as_of``. ``figures``: each
    body measure's newest figure, as the snapshot's body cards read it (``wellness.BodyRead``), so the
    Profile and Stats never disagree.

    A failed threshold read is never a 500 on the snapshot (m003 ARCH-005) and never "not
    tested" (issue 829): the zone tables say the thresholds could not be read. A database failure
    still surfaces."""
    try:
        anchors, unreadable = _load_anchors(session, as_of), False
        per_kg = _per_kg(session, as_of) if (AnchorSport.CYCLING, AnchorId.FTP) in anchors else None
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log_swallowed(logger, "profile: thresholds unavailable", exc)
        anchors, unreadable, per_kg = {}, True, None
    return ProfilePayload(
        today=as_of,
        **dict(build_goals(session, as_of=as_of)),
        **dict(build_body(session, as_of=as_of, figures=figures)),
        my_week=build_my_week(session, as_of=as_of),
        entries=build_profile_entries(session, as_of=as_of),
        zones=_zone_scales(anchors, per_kg=per_kg, unreadable=unreadable),
        injuries=_injuries(session),
    )
