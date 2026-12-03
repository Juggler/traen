"""Profile view builder for the dashboard snapshot (Maintain / Profile screen).

Assembles a read-only ProfilePayload from four sources:
  1. the athlete's own records: the name and the sex (`athletes.name`, `athletes.sex`);
  2. the plan store (plan-store package 5, read through `traen.plan.items_read`): each
     profile value a standing fact declares (`declares`: the descriptor, the day of birth,
     height, weight, resting HR, HRV), the latest said per name and shown "declared <day>",
     and the athlete's episodes as the injuries;
  3. live threshold anchors from the threshold pipeline (FTP, run threshold pace,
     swim CSS, the HR maxima) — never hand-computed, per the AGENTS.md rule; the FTP's
     W/kg is the measure printer's (`weight_measures.print_w_per_kg`), each weight dated;
  4. the full training-zone grid — every sport, in both its prescribing metric
     (power or pace) and heart rate — computed from those anchors via the shared
     zone defaults in `traen.zone_defaults`.

Goal races and blocks are on no screen: the season plan lives in the athlete's
Claude. Everything degrades gracefully: when the DB
carries no threshold evidence yet, the threshold rows render as "not tested" and
each zone surface ships an `unavailable` reason rather than vanishing.
"""
from __future__ import annotations

import datetime as dt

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
from traen.db.identity import SEED_ATHLETE_NAME, Athlete
from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE
from traen.plan.items_read import DeclaredValue, declared_values, profile_episodes
from traen.schemas.dashboard import (
    ProfileFlag,
    ProfileInjury,
    ProfilePayload,
    ProfileStat,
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
    ZoneBoundary,
)

logger = structlog.get_logger(__name__)

_EN = "–"  # en-dash for ranges (Traen micro-format)


def _initials(name: str) -> str:
    parts = [p for p in name.replace("-", " ").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


def _age(dob: dt.date | None, as_of: dt.date) -> int | None:
    if dob is None:
        return None
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def _fmt_pace_per_km(mps: float) -> str:
    return f"{clock_text(1000.0 / mps)} /km"


def _fmt_pace_per_100m(mps: float) -> str:
    return f"{clock_text(100.0 / mps)} /100 m"


#: The declared rows, in the order the Profile shows them, with each value's unit.
_DECLARED_ROWS = (
    ("born_on", "Age", ""), ("height_cm", "Height", "cm"), ("weight_kg", "Weight", "kg"),
    ("resting_hr", "Resting HR", "bpm"), ("hrv_ms", "HRV", "ms"),
)


def declared_rows(declared: dict[str, DeclaredValue], as_of: dt.date) -> list[ProfileStat]:
    """The rows of the profile values the athlete declared (``FactFormat.declares``): Age from
    ``born_on``, Height, Weight, Resting HR, HRV. Each but Age carries the day it was said (``on``),
    which the screen sets once under "Declared" (E-S126: a declared weight is labelled as declared),
    or says "declared, date not stated"; an age is today's, so its day said is not shown. HRV names
    no metric or window, so it shows as declared and nothing else (E-S86)."""
    out: list[ProfileStat] = []
    for name, label, unit in _DECLARED_ROWS:
        found = declared.get(name)
        if found is None or found.name != name:
            continue
        if name == "born_on":
            out.append(ProfileStat(label=label, value=str(_age(found.value, as_of))))
            continue
        out.append(ProfileStat(label=label, value=f"{_num(found.value)} {unit}", on=found.said_on,
                               sub=None if found.said_on else "declared, date not stated"))
    return out


def _bio_stats(athlete: Athlete | None, declared: dict[str, DeclaredValue],
               anchors: dict[tuple[AnchorSport, AnchorId], _Anchor], as_of: dt.date,
               *, unreadable: bool = False) -> list[ProfileStat]:
    """The identity and physiology rows. The sex row is the athlete's own record
    (``athletes.sex``), the value the HR load is weighted by; the declared rows follow, and the Max
    HR row is the threshold pipeline's selected HR maxima, never a declared number; when the threshold
    read failed it says so, as the threshold rows do."""
    out: list[ProfileStat] = []
    if athlete is not None and athlete.sex:
        out.append(ProfileStat(label="Sex", value=athlete.sex))
    rows = declared_rows(declared, as_of)
    out += [row for row in rows if row.label != "HRV"]
    max_hr = _max_hr_label(anchors)
    if unreadable:
        out.append(ProfileStat(label="Max HR", value="Couldn't be read", stale=True))
    elif max_hr:
        out.append(ProfileStat(label="Max HR", value=max_hr))
    out += [row for row in rows if row.label == "HRV"]
    return out


def _max_hr_label(anchors: dict[tuple[AnchorSport, AnchorId], _Anchor]) -> str | None:
    run = anchors.get((AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING))
    bike = anchors.get((AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING))
    if run is not None and bike is not None:
        return f"{round(run.value)} run · {round(bike.value)} bike"
    one = run or bike
    return f"{round(one.value)} bpm" if one is not None else None


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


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
    none, which is what renders a threshold row "not tested".

    Read at the instant that ends the athlete's day ``as_of`` (``normalise_as_of``), as Zones and
    the tools read it: a test done today is on Profile today. Any error in the read propagates:
    a failed read is a failure, never an untested athlete."""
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


def _threshold_stats(anchors: dict[tuple[AnchorSport, AnchorId], _Anchor],
                     w_per_kg: str | None, *, unreadable: bool = False) -> list[ProfileStat]:
    """The three headline anchors, each dated by its source day (``on``) and saying which fact is
    wrong with it.

    `stale` drives the muted row and now means AGE only — a fresh but untrusted
    anchor reads at full strength and says "not setting targets" in its sub-line,
    which is the true statement about it. ``unreadable``: the read failed, so each
    row says that, never "Not tested". ``w_per_kg`` is the FTP's W/kg (:func:`_w_per_kg`).
    """
    out: list[ProfileStat] = []

    for label, key, fmt in (
        ("FTP", (AnchorSport.CYCLING, AnchorId.FTP), lambda v: f"{round(v)} W"),
        ("Threshold pace", (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE), _fmt_pace_per_km),
        ("Swim CSS", (AnchorSport.SWIMMING, AnchorId.CSS), _fmt_pace_per_100m),
    ):
        anchor = anchors.get(key)
        if anchor is None:
            out.append(ProfileStat(label=label, value="Couldn't be read" if unreadable else "Not tested", stale=True))
            continue
        subs: list[str] = []
        if label == "FTP" and w_per_kg:
            subs.append(w_per_kg)
        if not anchor.prescribing:
            subs.append("not setting targets")
        out.append(
            ProfileStat(
                label=label,
                value=fmt(anchor.value),
                sub=" · ".join(subs) or None,
                on=anchor.on,
                stale=anchor.stale,
            )
        )

    return out


# ── Training zones ───────────────────────────────────────────────────────────
#
# One surface per (sport × metric): the metric each sport is prescribed in, plus
# heart rate, for all three sports. Band names are the PRESCRIPTION vocabulary —
# the exporter's resolver matches `{"zone": "Z5a"}` against `zone_defaults` by
# name — so they render verbatim and the descriptive label rides alongside.
#
# `tone` is an intensity RANK, not a row index: Z5a and Z5b are the same domain
# as Z5, and the swim's "Threshold" band sits where Z4 sits. Ranking rather than
# counting is what makes one colour mean one intensity across tables of 5, 6 and
# 7 bands.

_COGGAN6: dict[str, tuple[str, int]] = {  # bike power, % of FTP
    "Z1": ("Active recovery", 1), "Z2": ("Endurance", 2), "Z3": ("Tempo", 3),
    "Z4": ("Threshold", 4), "Z5": ("VO₂max", 5), "Z6": ("Anaerobic", 6),
}
_FRIEL7: dict[str, tuple[str, int]] = {  # bike HR, run HR, run pace — Friel's names
    "Z1": ("Recovery", 1), "Z2": ("Aerobic", 2), "Z3": ("Tempo", 3),
    "Z4": ("Sub-threshold", 4), "Z5a": ("Super-threshold", 5),
    "Z5b": ("Aerobic capacity", 5), "Z5c": ("Anaerobic capacity", 6),
}
_CSS5: dict[str, tuple[str, int]] = {  # swim pace, % of CSS speed
    "Recovery": ("Easy, technique", 1), "Endurance": ("Aerobic base", 2),
    "Threshold": ("At CSS", 4), "VO2max": ("Fast aerobic", 5), "Sprint": ("Speed", 6),
}

#: Boundaries stay out of the Pydantic surface model below — they are the shared
#: `zone_defaults` rows, and a union-typed dict field would copy and re-validate
#: them on every import for no gain.
_BAND_SETS: dict[str, tuple[list[ZoneBoundary], dict[str, tuple[str, int]]]] = {
    "coggan6": (BIKE_POWER_DEFAULTS, _COGGAN6),
    "friel7_bike_hr": (BIKE_HR_DEFAULTS, _FRIEL7),
    "friel7_run_hr": (RUN_HR_DEFAULTS, _FRIEL7),
    "friel7_run_pace": (RUN_PACE_DEFAULTS, _FRIEL7),
    "css5": (SWIM_PACE_DEFAULTS, _CSS5),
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
        anchor_name="CSS", pct_of="CSS", band_set="css5",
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


def _zone_scales(anchors: dict, *, unreadable: bool = False) -> list[ProfileZoneScale]:
    """Build every (sport × metric) zone table, present or not.

    An absent anchor yields a card carrying `unavailable` rather than no card at
    all: a zone table the athlete cannot see is indistinguishable from one that
    does not exist, and only one of those is worth a test. ``unreadable``: the read
    failed, so an anchored table says so instead of naming a test.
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
                    metric_label=surface.metric_label, anchor_label="",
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
            label, tone = meta.get(name, ("", 1))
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
                anchor_label=_anchor_label(surface, value),
                note=surface.note, flags=_flags(anchor), zones=zones,
            )
        )
    return scales


def _w_per_kg(session: Session, as_of: dt.date) -> str | None:
    """The FTP over body weight, as the measure printer gives it (``print_w_per_kg``): over the
    7-day mean of measured weight to the FTP's source day, else over the declared weight, said so
    (E-S89, E-S126). The days are on the screen once each: the week ends on the FTP's source day,
    the row's own day (``on``), and the declared weight's day is its row's in Physiology (D167).
    None without an FTP or a weight."""
    value = print_w_per_kg(session, WPerKgMeasure(measure="w_per_kg", anchor="ftp"), on=as_of)
    if value.threshold.source_date is None or not value.threshold.value:
        return None
    if value.available and value.w_per_kg is not None and value.weight is not None:
        return w_per_kg_text(value.w_per_kg)
    if value.declared is not None and value.declared.kg > 0:
        return f"{w_per_kg_text(value.threshold.value / value.declared.kg)} over the declared weight"
    return None


def _injuries(session: Session) -> list[ProfileInjury]:
    """The athlete's episodes, the withdrawn left out: active, then monitoring, then resolved
    (``profile_episodes``). The episode's id keys the row, since two episodes can share a site; the
    site is the location, the episode type the kind, the current state the note; an onset given as
    text stays that text."""
    return [
        ProfileInjury(id=e.id, location=e.site, status=e.status, onset=e.onset, kind=e.episode_type,
                      note=e.current_state)
        for e in profile_episodes(session)
    ]


#: The header's name when the athlete has none on record: a neutral word, over a "?" avatar.
_NO_NAME = "Athlete"


def _own_name(athlete: Athlete | None) -> str:
    """``athletes.name``, stripped; empty when none is recorded (null, blank, or the seed's)."""
    name = (athlete.name or "").strip() if athlete is not None else ""
    return "" if name == SEED_ATHLETE_NAME else name


def build_profile_payload(session: Session, *, as_of: dt.date) -> ProfilePayload:
    """Assemble the read-only Profile payload: the athlete's own records, what the athlete
    declared and the episodes from the plan store, the thresholds and the zones. No season row
    is read (plan-store package 5).

    A failed threshold read is never a 500 on the snapshot (m003 ARCH-005) and never "not
    tested" (issue 829): the rows and tables say the thresholds could not be read, and the FTP
    has no W/kg. A database failure still surfaces."""
    athlete = session.get(Athlete, current_athlete_id())
    declared = declared_values(session)
    try:
        anchors, unreadable = _load_anchors(session, as_of), False
        w_per_kg = _w_per_kg(session, as_of) if (AnchorSport.CYCLING, AnchorId.FTP) in anchors else None
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 — see the docstring
        log_swallowed(logger, "profile: thresholds unavailable", exc)
        anchors, unreadable, w_per_kg = {}, True, None
    name = _own_name(athlete)
    descriptor = declared.get("descriptor")
    return ProfilePayload(
        name=name or _NO_NAME,
        initials=_initials(name),
        descriptor=str(descriptor.value) if descriptor is not None else None,
        bio=_bio_stats(athlete, declared, anchors, as_of, unreadable=unreadable),
        core_stats=_threshold_stats(anchors, w_per_kg, unreadable=unreadable),
        zones=_zone_scales(anchors, unreadable=unreadable),
        injuries=_injuries(session),
    )
