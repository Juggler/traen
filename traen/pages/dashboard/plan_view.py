"""Plan/session view builder for the dashboard snapshot.

Flattens plan-file prescriptions into a display-ready, Pydantic-validated
payload (PlanPayload) joined to executed activities, so the web front-end can
render sessions with no text-parsing. All Traen micro-formatting happens here.

Each work and rest step also carries its intensity target in absolute terms and
its segment of the session's intensity profile (m003 TASK-008). Both are computed
from the threshold values and zone tables the snapshot reads once, through the
selection pipeline, so the client does no threshold, pace or watt arithmetic.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Sequence
from itertools import groupby

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.audit.common import is_rehab, session_minutes
from traen.analytics.commitment_view import occurrences_for
from traen.analytics.execution import build_matched_session_report, build_week_execution_report

# The estimator's own per-bout resolution, reused rather than copied: the profile's
# durations and the plan's derived session duration must come from one bout model.
from traen.analytics.forecast.distance import (
    ESTIMATED_SPORTS,
    SpeedBook,
    estimate_distance_km,
    load_speed_book,
)
from traen.analytics.forecast.estimator import bout_duration_hours, bout_if, send_off_rest_hours
from traen.analytics.prediction.models import OwnHrUsed, PredictionRecord
from traen.analytics.prediction.scoring import RevisionStamp, record_in_force, session_revisions
from traen.analytics.response.models import BoutExpectation, ExpectedHr, ExpectedRpe
from traen.analytics.strength_catalogue import kind_of
from traen.analytics.strength_execution import build_planned_strength_rows, exercise_identity
from traen.analytics.strength_progression import StrengthPast, strength_past
from traen.analytics.strength_suggestion import last_time, set_starts
from traen.analytics.week import get_week_execution_summary, status_on
from traen.analytics.zones_view import (
    AsOf,
    build_threshold_dict,
    get_current_training_zones,
    normalise_as_of,
    scoring_horizon,
    to_resolver_dict,
)
from traen.clock_text import clock_text, duration_text
from traen.db.errors import log_swallowed
from traen.enums import SportType
from traen.intensity_domains import base_zone_name
from traen.intensity_resolver import (
    IntensityTarget,
    anchor_zone_key,
    canonical_of,
    intensity_fraction,
)
from traen.intensity_resolver import resolve as resolve_intensity
from traen.pages.dashboard.cited import cited_ids, cited_names
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.pages.dashboard.session_changes import session_changes
from traen.pages.dashboard.week_roles import week_roles
from traen.plan.commitment_read import list_commitments
from traen.plan.dates import iso_week_of, monday_of, week_monday, weekday_abbr
from traen.plan.items_read import own_week, set_weeks
from traen.plan.loader import load_weeks, stored_week_labels
from traen.plan.match_source import day_of_week
from traen.plan.my_week import NOTHING_SAID, Planned, days_outside
from traen.plan.schema import PlannedSession, WeekFile
from traen.schemas.dashboard import (
    BlockView,
    CommitmentDayView,
    CompletionSummary,
    DeltaView,
    DrillView,
    ExecutionView,
    ExerciseView,
    ExpectedStepView,
    IntensityTargetView,
    LastTimeView,
    PlanPayload,
    ProfileSegmentView,
    ProfileStepSummary,
    ScoreComponentView,
    SessionPreview,
    SessionSummary,
    SessionView,
    SetCompareView,
    SportHours,
    StepView,
    StructureView,
    TodayPlan,
    UnplannedActivityView,
    WeekRoleView,
    WeekRollup,
    WeekSummaryView,
    WeekView,
    ZoneCompareView,
)
from traen.schemas.execution import (
    EXECUTED_STATUSES,
    Provenance,
    SessionExecutionReport,
    WeekExecutionReport,
)
from traen.schemas.interval_adherence import BoutOutcome
from traen.schemas.plan_items import WeekFormat
from traen.schemas.plan_vocabulary import is_key_session
from traen.schemas.strength import StrengthSetActual, StrengthSetComparison
from traen.timezone import athlete_day
from traen.transformers.plan_flattener import flatten_plan, segment_orders, send_off_shares
from traen.zone_defaults import ZONE_RANKS, get_defaults, zone_containing

logger = structlog.get_logger(__name__)

_EN = "–"  # en-dash for ranges (Traen micro-format)


def fmt_distance_m(meters: float) -> str:
    return f"{int(round(meters)):,} m"


def fmt_km(km: float) -> str:
    return f"{int(km)} km" if float(km).is_integer() else f"{km:.1f} km"


def fmt_rest(seconds: float) -> str:
    return f"rest {duration_text(seconds)}"


def fmt_count(n: int, noun: str) -> str:
    """A count whose (regular) noun agrees with it: "1 leg", "2 legs", never "leg(s)"."""
    return f"{n} {noun}{'' if n == 1 else 's'}"


def fmt_distance_label(sport: str, general_info: dict) -> str | None:
    if sport == "swim":
        m = general_info.get("estimated_distance_meters")
        return fmt_distance_m(m) if m is not None else None
    km = general_info.get("estimated_distance_km")
    return fmt_km(km) if km is not None else None


def estimated_distance_label(
    ps: PlannedSession, general_info: dict, status: str, book: SpeedBook | None, metrics: dict | None,
    zone_sets: dict | None,
) -> str | None:
    """A run or ride still to come, with no distance of its own: its distance estimated from
    the athlete's recent laps (``analytics.forecast.distance``), as a label; else None. The screen shows the plan's own
    distance first, its steps' metres summed among them (``planDistance``), so this is read only
    where the plan states none."""
    if book is None or status not in ("today", "planned") or fmt_distance_label(ps.sport, general_info):
        return None
    try:
        km = estimate_distance_km(ps, book, metrics or {}, zone_sets or {})
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 - an estimate must never break the page
        log_swallowed(logger, "dashboard distance estimate failed; the session shows none", exc, session_id=ps.id)
        return None
    return fmt_km(km) if km else None


def _range(lo, hi, unit: str = "") -> str:
    suffix = f" {unit}".rstrip() if unit else ""
    if hi is None or lo == hi:
        return f"{_num(lo)}{suffix}"
    if lo is None:
        return f"{_num(hi)}{suffix}"
    return f"{_num(lo)}{_EN}{_num(hi)}{suffix}"


def _num(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def fmt_rpe(rpe: dict | None) -> str | None:
    if not rpe:
        return None
    lo, hi = rpe.get("min"), rpe.get("max")
    if lo is None and hi is None:
        return None
    return "RPE " + _range(lo, hi)


def fmt_dose(dose: dict | None) -> str | None:
    if not dose:
        return None
    sets = dose.get("sets")
    side = dose.get("side")
    side_sfx = "/side" if side == "each_side" else ""
    if dose.get("mode") == "time":
        secs = dose.get("seconds")
        base = duration_text(secs) if secs is not None else ""
        return f"{sets} \xd7 {base}{side_sfx}".strip()
    reps = dose.get("reps") or {}
    rep_str = _range(reps.get("min"), reps.get("max"))
    return f"{sets} \xd7 {rep_str}{side_sfx}"


def fmt_load(load: dict | None) -> str | None:
    if not load:
        return None
    mode = load.get("mode")
    if mode == "bodyweight":
        return "Bodyweight"
    if mode in ("kg", "lb"):
        lo, hi, note = load.get("min"), load.get("max"), load.get("note")
        if lo is None and hi is None:
            return note
        return _range(lo, hi, mode)
    # assisted / other
    return load.get("note") or "Assisted"


def fmt_effort(effort: dict | None) -> str | None:
    if not effort:
        return None
    tag = (effort.get("mode") or "").upper()
    lo, hi = effort.get("min"), effort.get("max")
    if lo is None and hi is None:
        return None
    return f"{tag} {_range(lo, hi)}"


_FORMAT_KIND = {
    "straight_sets": "Straight sets", "circuit": "Circuit", "superset": "Superset",
    "flow": "Flow", "cooldown": "Cool-down",
}


def fmt_format(fmt: dict | None) -> str | None:
    if not fmt:
        return None
    parts = [_FORMAT_KIND.get(fmt.get("kind"), (fmt.get("kind") or "").replace("_", " ").title())]
    rounds = fmt.get("rounds")
    if rounds and rounds > 1:
        parts.append(f"{rounds} rounds")
    rbr = fmt.get("rest_between_rounds_seconds")
    if rbr:
        parts.append(f"{duration_text(rbr)} between")
    return " \xb7 ".join(p for p in parts if p)


def _humanize(value: str) -> str:
    return value.replace("_", " ")


def _drill(info: dict | None) -> DrillView | None:
    """A swim step's ``drill_info`` as the step's title and focus; None without a drill name."""
    if not info or not (info.get("drill_name") or "").strip():
        return None
    return DrillView(name=info["drill_name"].strip(), focus=(info.get("focus_cue") or "").strip() or None)


def _step_kind(step: dict) -> str:
    if step.get("type") in ("repeat", "block"):
        return "group"
    if step.get("activity") == "rest":
        return "rest"
    return "work"


def _measure(step: dict) -> str | None:
    p = step.get("prescription") or {}
    mode = p.get("mode")
    if mode == "distance" and p.get("distance_meters") is not None:
        return fmt_distance_m(p["distance_meters"])
    if mode == "time":
        if p.get("time_seconds") is not None:
            return duration_text(p["time_seconds"])
        if p.get("time_minutes") is not None:
            return duration_text(p["time_minutes"] * 60)
    if mode == "open":
        return p.get("open_instruction") or "open"
    return None


def _zone_label(zone: str) -> str:
    """A zone target's label, written once.

    Stored as authored: the band's own name (the contract's Z2, swim's Endurance,
    run's Z5a) already carries any Z. Only a bare number lacks it.
    """
    return f"Z{zone}" if zone[:1].isdigit() else zone


def _target_chips(targets: dict | None) -> list[str]:
    """Display chips for non-RPE targets (intensity/cadence/stroke/speed/position)."""
    if not targets:
        return []
    chips: list[str] = []
    inten = targets.get("intensity")
    if inten:
        of = inten.get("of") or ""
        if inten.get("zone"):
            chips.append(_zone_label(inten["zone"]))
        elif inten.get("percent") is not None:
            chips.append(f"{_num(inten['percent'])}% {of}".strip())
        elif inten.get("offset"):
            chips.append(f"{inten['offset']} {of}".strip())
    for key, unit in (("cadence_spm", "spm"), ("cadence_rpm", "rpm")):
        c = targets.get(key)
        if c and (c.get("min") is not None or c.get("max") is not None):
            chips.append(_range(c.get("min"), c.get("max"), unit))
    sr = targets.get("stroke_rate")
    if sr and (sr.get("min") is not None or sr.get("max") is not None):
        chips.append(_range(sr.get("min"), sr.get("max"), "spm"))
    sc = targets.get("stroke_count")
    if sc and (sc.get("min") is not None or sc.get("max") is not None):
        chips.append("strokes " + _range(sc.get("min"), sc.get("max")))
    return chips


# ── Absolute targets and the intensity profile (m003 FEAT-004, FEAT-005) ─────
#
# Both read the threshold values and zone tables `build_plan_payload`
# takes from the selection pipeline once per snapshot (`build_threshold_dict`,
# `get_current_training_zones`), through the exporters' resolver: the numbers a
# step shows are the numbers a Garmin or Zwift push of it would send.

#: A target's threshold in the words the athlete reads.
_THRESHOLD_NAME = {
    "ftp": "FTP", "lthr_bike": "LTHR", "lthr_run": "LTHR",
    "threshold_pace": "threshold pace", "css": "CSS",
}
#: The unit a target's absolute value is written in. A pace target resolves to a
#: speed (m/s) and is written per kilometre for a run and per 100 m for a swim.
_TARGET_UNIT = {"ftp": "W", "lthr_bike": "bpm", "lthr_run": "bpm", "threshold_pace": "/km", "css": "/100 m"}
_PACE_METRES = {"/km": 1000.0, "/100 m": 100.0}
#: The resolver's own offset grammar ("+5s/100m"), so the words match what resolves.
_OFFSET = re.compile(r"^([+-]\d+)s/100m$")


def _usable_thresholds(metrics: dict[str, float | None] | None) -> dict[str, float]:
    """The threshold values a target may be resolved against: set and positive.

    A non-positive anchor is nonsense for every threshold here and would divide by
    zero in the pace and fraction arithmetic, so it reads as absent (as the Profile
    builder drops it at its own ingest point).
    """
    return {key: value for key, value in (metrics or {}).items() if value is not None and value > 0}


def _relative_label(intensity: dict) -> str:
    """The target as authored, in words: "98% FTP", "CSS +5 s/100 m", "CSS", "Z2".

    A zero offset is the threshold itself, so it reads as the name alone ("CSS +0 s/100 m"
    said a change that is not there; the design critic of 2026-12-02).
    """
    name = _THRESHOLD_NAME[intensity["of"]]
    if intensity.get("zone"):
        return _zone_label(intensity["zone"])
    if intensity.get("percent") is not None:
        return f"{_num(intensity['percent'])}% {name}"
    offset = intensity.get("offset") or ""
    match = _OFFSET.match(offset)
    if match and int(match.group(1)) == 0:
        return name
    return f"{name} {match.group(1)} s/100 m" if match else f"{name} {offset}".strip()


def _absolute_value(unit: str, lower: float, upper: float | None) -> str:
    """A resolved target in its unit, a range written low number first.

    A range reads low to high, as a runner reads it, and the Profile's zone tables
    write it the same way, so a zone reads the same on both screens. ``lower``/``upper``
    are the resolver's numbers: watts, bpm, or a speed in m/s for a pace. Watts and bpm
    start from ``lower``. A pace's faster end is its ``upper``, whose m:ss is the
    smaller number, so it comes first: "4:33–5:08". An open-topped band has no
    ``upper``; an open-bottomed one starts at zero.
    """
    metres = _PACE_METRES.get(unit)

    def show(amount: float) -> str:
        return clock_text(metres / amount) if metres is not None else str(round(amount))

    if upper is None:  # open-topped: this much or more — for a pace, this fast or faster
        return f"≤{show(lower)}" if metres is not None else f"≥{show(lower)}"
    if lower <= 0:  # open-bottomed: under this — for a pace, this slow or slower
        return f"≥{show(upper)}" if metres is not None else f"<{show(upper)}"
    first, last = (upper, lower) if metres is not None else (lower, upper)
    low, high = show(first), show(last)
    return low if low == high else f"{low}{_EN}{high}"


def _threshold_label(of: str, value: float) -> str:
    """The threshold a target was resolved from: "FTP 250 W", "Threshold pace 4:00 /km"."""
    unit = _TARGET_UNIT[of]
    metres = _PACE_METRES.get(unit)
    shown = clock_text(metres / value) if metres is not None else str(round(value))
    name = _THRESHOLD_NAME[of]
    return f"{name[:1].upper()}{name[1:]} {shown} {unit}"


def _intensity_target(
    intensity: dict | None, thresholds: dict[str, float], zone_sets: dict
) -> tuple[IntensityTargetView | None, float | None]:
    """A step's intensity target, and that target as a fraction of its threshold.

    Absolute wherever the exporters' resolver can resolve it against the athlete's
    usable thresholds and zone tables. Where it cannot — no such threshold, or a zone
    the athlete's table does not hold — the target stays as authored and says it is
    relative. Its fraction is still the target's own where the target fixes one: a
    percent is ``percent / 100`` and a zone is its band's share of the threshold,
    whatever the threshold's value (the owner, 2026-10-05: "98% FTP" is drawn at 0.98
    before the athlete has an FTP). An offset ("CSS +5 s/100 m") is a fraction only of a
    known threshold, so without one its fraction is None: nothing is estimated.
    """
    if not intensity or not intensity.get("of"):
        return None, None
    of = intensity["of"]
    relative = _relative_label(intensity)
    try:
        target = IntensityTarget(
            zone=intensity.get("zone"), percent=intensity.get("percent"),
            offset=intensity.get("offset"), of=of,
        )
    except (ValueError, KeyError):
        return IntensityTargetView(of=of, relative=relative, is_relative=True), None
    try:
        resolved = resolve_intensity(target, thresholds, zone_sets)
        fraction = intensity_fraction(target, thresholds, zone_sets)
    except (ValueError, KeyError):  # the resolver's "cannot resolve", as the estimator reads it
        try:
            own = intensity_fraction(target, thresholds, zone_sets)
        except (ValueError, KeyError):  # an offset without its threshold, or a zone no table holds
            own = None
        return IntensityTargetView(of=of, relative=relative, is_relative=True), own
    unit = _TARGET_UNIT[of]
    if "value" in resolved:
        value = _absolute_value(unit, resolved["value"], resolved["value"])
    else:
        value = _absolute_value(unit, resolved["lower"], resolved["upper"])
    view = IntensityTargetView(
        of=of, relative=relative, is_relative=False, value=value, unit=unit,
        threshold=_threshold_label(of, thresholds[canonical_of(of)]),
    )
    return view, fraction


def _zone_rank(intensity: dict | None, fraction: float | None, zone_sets: dict) -> int | None:
    """The intensity rank of the zone a step's target sits in (``zone_defaults.ZONE_RANKS``), the
    colour its profile segment is drawn in. A zone target is its own zone ("Z2-high" is Z2); a percent
    or an offset is the zone of the athlete's table (else the sport's defaults) its fraction falls in.
    None without a fraction, which is never guessed: no target, or an offset whose threshold is
    missing."""
    if fraction is None or not intensity or not intensity.get("of"):
        return None
    zone = intensity.get("zone")
    if zone:
        return ZONE_RANKS.get(base_zone_name(str(zone)))
    try:
        key = anchor_zone_key(intensity["of"])
    except KeyError:
        return None
    name = zone_containing(fraction, zone_sets.get(key) or get_defaults(*key))
    return ZONE_RANKS.get(name) if name else None


def _profile_segment(
    step: dict, *, sport: str, intensity: float | None,
    thresholds: dict[str, float], zone_sets: dict, send_off_share: float | None = None,
) -> ProfileSegmentView:
    """One step's profile segment, from the forecast estimator's bout model.

    The bout is the estimator's (`flatten_plan` over this one step) and so is the
    duration rule: a time step counts directly, a distance step divides by its speed
    anchor. A targeted distance step runs at its target, which is also how an offset
    (the swim's "+5 s/100 m") gets its speed: the estimator's bout carries no offset,
    so its own fallback would time that set at an RPE or default guess. An untargeted step is
    timed at the estimator's fallback (an RPE in its sport's zone system, else the default
    endurance intensity), exactly as the plan's derived duration times it
    (``session_duration_minutes``); its ``intensity`` stays None.
    """
    shown = round(intensity, 3) if intensity is not None else None
    rank = _zone_rank((step.get("targets") or {}).get("intensity"), intensity, zone_sets)
    bouts = flatten_plan(SportType(sport), [step])
    if not bouts:  # not a timed segment at all
        return ProfileSegmentView(intensity=shown, zone_rank=rank, unresolved="open_step")
    bout = bouts[0].model_copy(update={"send_off_share_seconds": send_off_share})
    pace_if = intensity if intensity is not None else bout_if(bout, thresholds, zone_sets, sport)[0]
    hours = bout_duration_hours(bout, pace_if, thresholds, sport)
    if hours is None:
        reason = "distance_without_speed_anchor" if bout.distance_meters is not None else "open_step"
        return ProfileSegmentView(intensity=shown, zone_rank=rank, unresolved=reason)
    # A send-off's wall rest is this step's too: no rest step stands for it in the profile.
    hours += send_off_rest_hours(bout, hours)
    return ProfileSegmentView(duration_s=round(hours * 3600.0, 1), intensity=shown, zone_rank=rank)


def _set_total_meters(step: dict) -> float:
    """Total work distance under a step (recurses repeats/blocks; ignores rest)."""
    if step.get("type") in ("repeat", "block"):
        count = ((step.get("repeat") or {}).get("count")) or 1
        inner = sum(_set_total_meters(c) for c in (step.get("children") or []))
        return count * inner
    if _step_kind(step) == "rest":
        return 0.0
    p = step.get("prescription") or {}
    return float(p.get("distance_meters") or 0.0)


#: A step's expected line, or None (``_expectation_from_record``); absent on a session that
#: is not upcoming or has no prediction record.
ExpectFn = Callable[[dict], ExpectedStepView | None]


def _bpm_span(low: int | None, high: int | None) -> tuple[str, str]:
    if low is not None and high is not None:
        return f"{low}–{high}", f"{low} to {high}"
    if low is not None:
        return f"over {low}", f"over {low}"
    return f"under {high}", f"under {high}"


def _output_text(expectation: BoutExpectation) -> tuple[str, str] | None:
    o = expectation.output
    if o is None:
        return None
    if o.metric == "power":
        low = f"{o.low:.0f}" if o.low is not None else None
        high = f"{o.high:.0f}" if o.high is not None else None
        unit, spoken_unit = "W", "watts"
    else:
        swim = o.of == "css"
        per, unit, spoken_unit = (100.0, "/100m", "per 100 metres") if swim else (1000.0, "/km", "per kilometre")
        # The quicker pace is the higher speed: a pace range reads quick to slow.
        low = clock_text(per / o.high) if o.high else None
        high = clock_text(per / o.low) if o.low else None
    if low is not None and high is not None and low != high:
        shown, said = f"{low}–{high}", f"{low} to {high}"
    elif low is not None and high is not None:
        shown = said = low
    elif low is not None:
        shown = said = (f"over {low}" if o.metric == "power" else f"slower than {low}")
    else:
        shown = said = (f"under {high}" if o.metric == "power" else f"quicker than {high}")
    return f"≈ {shown} {unit}", f"about {said} {spoken_unit}"


def _rpe_text(expectation: BoutExpectation) -> tuple[str, str] | None:
    r = expectation.rpe
    if r is None:
        return None
    if r.low is not None and r.high is not None:
        return f"RPE {r.low:g}–{r.high:g}", f"RPE {r.low:g} to {r.high:g}"
    if r.low is not None:
        return f"RPE {r.low:g}+", f"RPE {r.low:g} or more"
    return f"RPE under {r.high:g}", f"RPE under {r.high:g}"


_TABLES_NOTE = (
    "A prediction from population tables, not a target: it is not sent to your watch. "
    "People differ, so read it as a guide"
)


def _own_hr_note(own: OwnHrUsed) -> str:
    """The athlete's own range (WORKLOG D307): what it is of, what it rests on and how it has held."""
    return (
        "Average heart rate from minute 3 to the end: an estimate from your own rides of the last 90 days, for riding "
        f"indoors. Tried on your indoor zone 2 efforts of the last six months, it held {own.held} of {own.judged}. "
        "Anything else here is from population tables. Not a target: it is not sent to your watch."
    )


def _own_hr_text(reps: Sequence[ExpectedHr | None]) -> tuple[str, str]:
    """The athlete's own range of a step's repetitions: it climbs with each one's place in the session and stops where
    nothing was tested (``response.own_hr``), so a set says the first's, the last's, and which one that is."""
    given = [hr for hr in reps if hr is not None]
    (first, said_first), (last, said_last) = (_bpm_span(hr.low_bpm, hr.drift_high_bpm) for hr in (given[0], given[-1]))
    shown, said = f"HR {first} bpm", f"heart rate {said_first} beats per minute"
    if len(given) == 1 < len(reps):
        shown, said = f"{shown} in rep 1", f"{said} in repetition 1"
    elif last != first or len(given) < len(reps):
        shown, said = f"{shown}, {last} by rep {len(given)}", f"{said}, {said_last} by repetition {len(given)}"
    apart = "," if len(reps) > 1 else ""
    return f"{shown}{apart} if ridden indoors", f"{said}{apart} if ridden indoors"


def expected_step_view(
    expectation: BoutExpectation | None, reps: Sequence[ExpectedHr | None] = (), own: OwnHrUsed | None = None
) -> ExpectedStepView | None:
    """The expected line's text (session stimulus W2b), shown and spoken; None when there
    is nothing to show. ``reps`` are the heart rates of a repeated step's bouts, in turn, and ``own``
    the athlete's own line when that is where they came from."""
    if expectation is None or expectation.empty:
        return None
    hr = said_hr = None
    if expectation.hr is None or expectation.hr.basis != "own_rides_indoors":
        own = None
    if expectation.hr is not None:
        shown, said = _bpm_span(expectation.hr.low_bpm, expectation.hr.drift_high_bpm)
        hr, said_hr = f"HR {shown} bpm from min 3", f"heart rate {said} beats per minute, judged from minute 3"
        if own:
            hr, said_hr = _own_hr_text(reps or [expectation.hr])
    output = _output_text(expectation)
    rpe = _rpe_text(expectation)
    spoken = [p for p in (said_hr, output[1] if output else None, rpe[1] if rpe else None) if p]
    return ExpectedStepView(
        hr=hr,
        output=output[0] if output else None,
        rpe=rpe[0] if rpe else None,
        label="Expected, not a target: " + "; ".join(spoken),
        note=_own_hr_note(own) if own else _TABLES_NOTE + ("; heart rate is judged from minute 3." if hr else "."),
    )


def _expectation_from_record(sport: str, steps: list[dict], record: PredictionRecord, day: dt.date) -> ExpectFn:
    """The expected line of one work step of a ``sport`` session on ``day``, read from ``record``: the
    prediction recorded on the revision the athlete will execute (session stimulus W2c; the
    doc's W2 item 4). Never recomputed under today's anchors or tables. The record keys
    each expectation on the flattened bout's order; a step is the first bout it flattens to
    (a repeat's children are shown once, and each repetition was predicted alike but for the
    athlete's own heart-rate range, which is read for every one).
    ``steps`` are the very structure dicts the view renders."""
    orders = segment_orders(SportType(sport), steps)
    own = record.inputs.own_hr if record.inputs else None
    hr = {order: entry.hr for entry in record.expected_hr_on(day) for order in entry.orders}
    rpe = {
        order: ExpectedRpe(label=group.label, low=group.low, high=group.high)
        for group in record.expected_rpe for order in group.orders
    }
    output = {order: group.output for group in record.expected_output for order in group.orders}

    def expect(step: dict) -> ExpectedStepView | None:
        reps = orders.get(id(step))
        if not reps:
            return None
        first = reps[0]
        return expected_step_view(BoutExpectation(hr=hr.get(first), output=output.get(first), rpe=rpe.get(first)),
                                  [hr.get(order) for order in reps], own)

    return expect


def _latest_record(revisions: dict[str, list[RevisionStamp]], session_id: str | None) -> PredictionRecord | None:
    """The prediction record on ``session_id``'s latest revision, the one the athlete will
    execute, when it predicted; else None ("not predicted": no expected values)."""
    if not session_id:
        return None
    in_force = record_in_force(revisions.get(session_id, []), at=None)
    return in_force.record if in_force.predicted else None


def _normalize_step(
    step: dict, *, sport: str, thresholds: dict[str, float], zone_sets: dict,
    expect: ExpectFn | None = None, send_off_share: float | None = None,
) -> StepView:
    kind = _step_kind(step)
    if kind == "group":
        rep = step.get("repeat") or {}
        total_m = _set_total_meters(step)
        shares = send_off_shares(step)
        send_off = rep.get("send_off_seconds")
        return StepView(
            kind="group", name=step.get("name") or "",
            intent=step.get("intent"),
            count=rep.get("count"),
            label=rep.get("label"),
            set_total=fmt_distance_m(total_m) if total_m else None,
            send_off=clock_text(send_off) if send_off and send_off > 0 else None,
            equipment=[_humanize(e) for e in (step.get("equipment") or [])],
            children=[
                _normalize_step(c, sport=sport, thresholds=thresholds, zone_sets=zone_sets, expect=expect,
                                send_off_share=shares.get(id(c)))
                for c in (step.get("children") or [])
            ],
        )
    targets = step.get("targets") or {}
    intensity_target, fraction = _intensity_target(targets.get("intensity"), thresholds, zone_sets)
    return StepView(
        kind=kind, name=step.get("name") or "",
        intent=step.get("intent"), activity=step.get("activity"),
        measure=_measure(step),
        rpe=fmt_rpe(targets.get("rpe")),
        targets=_target_chips(targets),
        equipment=[_humanize(e) for e in (step.get("equipment") or [])],
        stroke=step.get("stroke"),
        cue=(step.get("description") or None),
        drill=_drill(step.get("drill_info")),
        intensity_target=intensity_target,
        profile=_profile_segment(
            step, sport=sport, intensity=fraction, thresholds=thresholds, zone_sets=zone_sets,
            send_off_share=send_off_share,
        ),
        expected=expect(step) if expect is not None and kind == "work" else None,
    )


def normalize_steps(
    steps: list[dict],
    *,
    sport: str,
    metrics: dict[str, float | None] | None = None,
    zone_sets: dict | None = None,
    expect: ExpectFn | None = None,
) -> list[StepView]:
    """An endurance session's steps, display-ready.

    ``metrics`` and ``zone_sets`` are the snapshot's one threshold read
    (`build_threshold_dict`, `to_resolver_dict(get_current_training_zones(...))`);
    absent, the athlete has no usable threshold and every target stays relative.
    ``expect`` gives a work step its expected line, read from the prediction record
    (`_expectation_from_record`); absent, no step carries one.
    """
    thresholds = _usable_thresholds(metrics)
    return [
        _normalize_step(s, sport=sport, thresholds=thresholds, zone_sets=zone_sets or {}, expect=expect)
        for s in steps
    ]


def _normalize_item(
    item: dict,
    *,
    block_index: int = 0,
    item_index: int = 0,
    set_rows: dict[tuple[int, int], list[StrengthSetComparison]] | None = None,
    past: StrengthPast | None = None,
    day: dt.date | None = None,
    session_id: str | None = None,
) -> ExerciseView:
    dose = item.get("dose") or {}
    rest_secs = dose.get("rest_after_item_seconds")
    load = item.get("load_prescription") or {}
    load_label = fmt_load(load)
    sets = (set_rows or {}).get((block_index, item_index), [])
    planned = [row for row in sets if row.outcome != "extra"]
    last = last_time(past.logs, planned, before=day, session_id=session_id) if past and day and planned else None
    return ExerciseView(
        kind=item.get("type") or "exercise",
        title=item.get("title") or "",
        subtitle=item.get("subtitle"),
        cue=item.get("cue"),
        dose_label=fmt_dose(dose),
        load_label=load_label,
        load_note=note if (note := load.get("note")) != load_label else None,
        effort_label=fmt_effort(item.get("effort_target")),
        tempo=dose.get("tempo"),
        rest_label=fmt_rest(rest_secs) if rest_secs else None,
        rest_seconds=rest_secs,
        equipment=item.get("equipment") or [],
        priority=item.get("priority") or "must_do",
        regression=item.get("regression"),
        program_exercise_id=item.get("program_exercise_id"),
        prescription_id=item.get("prescription_id"),
        rep_max=kind_of(item.get("program_exercise_id"), item.get("title") or "").estimated,
        sets=sets,
        starts=set_starts(planned, last, day=day) if day else [],
        last=LastTimeView(date=last.day, label=_sets_label(last.sets)) if last else None,
        progression=past.progressions.get(
            exercise_identity(item.get("program_exercise_id"), item.get("prescription_id")) or ""
        ) if past else None,
    )


def _sets_label(sets: list[StrengthSetActual]) -> str:
    """Sets as they were done, those in a row at one load together: "80 kg × 5, 5, 4", "40 kg × 5 · 60 kg × 3",
    "9, 9, 8 reps"; "as planned" where one was ticked against a range, which says no figures."""
    if any((v.actual_reps if v.mode == "reps" else v.actual_seconds) is None for v in sets):
        return "as planned"
    side = "/side" if sets[0].side == "each_side" else ""
    parts = []
    for load, group in groupby(sets, key=lambda value: value.actual_load):
        rows = list(group)
        amounts = ", ".join(f"{v.actual_reps}" if v.mode == "reps" else duration_text(v.actual_seconds) for v in rows)
        if load is None:
            parts.append(f"{amounts} reps" if rows[0].mode == "reps" else amounts)
            continue
        plus = "+" if rows[0].load_semantics == "added_to_bodyweight" else ""
        unit = {"bodyweight": "kg", "assisted": "assist"}.get(rows[0].load_unit, rows[0].load_unit)
        parts.append(f"{plus}{_num(load)} {unit} × {amounts}")
    return " · ".join(parts) + side


def normalize_blocks(
    blocks: list[dict],
    *,
    set_rows: dict[tuple[int, int], list[StrengthSetComparison]] | None = None,
    past: StrengthPast | None = None,
    day: dt.date | None = None,
    session_id: str | None = None,
) -> list[BlockView]:
    return [
        BlockView(
            block_type=b.get("block_type") or "",
            title=b.get("title") or "",
            summary=b.get("summary"),
            format_label=fmt_format(b.get("format")),
            format_kind=(b.get("format") or {}).get("kind"),
            rounds=(b.get("format") or {}).get("rounds"),
            rest_between_rounds_seconds=(b.get("format") or {}).get(
                "rest_between_rounds_seconds"
            ),
            items=[
                _normalize_item(
                    it,
                    block_index=block_index,
                    item_index=item_index,
                    set_rows=set_rows,
                    past=past,
                    day=day,
                    session_id=session_id,
                )
                for item_index, it in enumerate(b.get("items") or [])
            ],
        )
        for block_index, b in enumerate(blocks)
    ]


def _part_from_title(title: str) -> str | None:
    m = re.search(r"\b(AM|PM)\b", title)
    return m.group(1) if m else None


def _rpe_overall(steps: list[StepView]) -> str | None:
    los: list[int] = []
    his: list[int] = []

    def walk(s: StepView) -> None:
        if s.kind == "work" and s.rpe:
            nums = re.findall(r"\d+", s.rpe)
            if nums:
                los.append(int(nums[0]))
                his.append(int(nums[-1]))
        for c in s.children:
            walk(c)

    for st in steps:
        walk(st)
    if not los:
        return None
    lo, hi = min(los), max(his)
    return "RPE " + (f"{lo}" if lo == hi else f"{lo}{_EN}{hi}")


def _collect_equipment(steps: list[StepView]) -> list[str]:
    """Union of equipment across an endurance step tree, order-preserving.

    Swim/bike/run general_info carries no equipment list — gear lives on each
    step — so session-level equipment must be aggregated from the structure.
    """
    seen: list[str] = []

    def walk(s: StepView) -> None:
        for e in s.equipment:
            if e not in seen:
                seen.append(e)
        for c in s.children:
            walk(c)

    for s in steps:
        walk(s)
    return seen


def _signed_label(delta: float | None, unit: str, *, decimals: int = 0) -> str | None:
    """"+3 min" / "−1.2 km" — Traen minus sign; None when zero/uncomputable."""
    if delta is None:
        return None
    d = round(delta, decimals) if decimals else int(round(delta))
    if not d:
        return None
    sign = "+" if d > 0 else "−"
    suffix = f" {unit}" if unit else ""
    return f"{sign}{_num(abs(d))}{suffix}"


_DELTA_FMT = {
    # metric on the report → (view metric, label, value formatter, unit, decimals)
    "duration_min": ("duration", "Duration", lambda m: duration_text(m * 60), "min", 0),
    "distance_km": ("distance", "Distance", fmt_km, "km", 1),
    "load": ("load", "Load", lambda v: _num(round(v)), "", 0),
}


def _km_in_metres(km: float) -> str:
    return fmt_distance_m(km * 1000)


def _signed_metres(delta_km: float | None) -> str | None:
    """"−50 m" / "+1,200 m" for a difference in km; None when it rounds to no metre."""
    if delta_km is None:
        return None
    d = int(round(delta_km * 1000))
    if not d:
        return None
    return f"{'+' if d > 0 else '−'}{fmt_distance_m(abs(d))}"


def delta_views(report: SessionExecutionReport) -> list[DeltaView]:
    """The planned → done rows of a session's result, with their units ("45 min", "1,800 m", "+2 min"),
    as the Session screen and the activity's "How it went" both draw them (activity_detail)."""
    out: list[DeltaView] = []
    for d in report.deltas:
        fmt = _DELTA_FMT.get(d.metric)
        if fmt is None or (d.planned is None and d.actual is None):
            continue
        metric, label, value_fmt, unit, decimals = fmt
        delta_label = _signed_label(d.delta, unit, decimals=decimals)
        # A swim's planned distance reads in metres (`fmt_distance_label`), so a swim with one has its
        # whole distance row in metres ("1,800 m", "1,750 m", "−50 m"): never a tenth of a km beside
        # metres (UX-002). The done distance comes to 10 m (a hundredth of a km, execution.py), so the
        # difference is taken from the two distances, not from the report's delta, which
        # `_metric_delta` rounds to a tenth of a km (100 m). With no planned distance the done
        # distance keeps its km label, and the screen writes it in the unit of the plan's steps
        # (sessionView.js).
        if d.metric == "distance_km" and report.sport == "swim" and d.planned is not None:
            value_fmt = _km_in_metres
            delta_label = _signed_metres(d.actual - d.planned) if d.actual is not None else None
        out.append(DeltaView(
            metric=metric,
            label=label,
            planned_label=value_fmt(d.planned) if d.planned is not None else None,
            actual_label=value_fmt(d.actual) if d.actual is not None else None,
            planned=d.planned,
            actual=d.actual,
            delta_label=delta_label,
            delta_pct=d.delta_pct,
        ))
    return out


def _set_compare_views(report: SessionExecutionReport) -> list[SetCompareView]:
    """A row per planned set in the plan's order ("3 × 4min hard"), the reps beyond the plan last.

    A rep planned outside any repeat is a set with those of its own name: the roll-up holds every such rep
    and every extra as one (``adherence._roll_up_sets``), so a 200 left out read as part of the 400 swum.
    """
    # ``report.bouts`` are these comparisons, one for one, or none (a report read without its detail).
    actuals = [c.get("actual") for c in (report.comparison or {}).get("bout_comparisons") or []]
    rows: dict[tuple[bool, int | None, str | None], SetCompareView] = {}
    for b, actual in zip(report.bouts, actuals, strict=False):
        extra = b.outcome == BoutOutcome.EXTRA
        row = rows.setdefault((extra, b.set_id, b.planned_name if b.set_id is None else None),
                              SetCompareView(label=b.planned_name))
        row.planned_count += not extra
        row.actual_count += actual is not None and not extra
        row.outcomes.append(b.outcome)
        # A bout read from laps has no time and no set of its own (``adherence._lap_bouts``).
        placed = actual is not None and actual.get("start_sec") is not None
        row.done_in.append(actual["actual_set_order"] if placed else None)
    for row in rows.values():
        if row.label and row.planned_count > 1:
            row.label = f"{row.planned_count} × {row.label}"
    return [row for _, row in sorted(rows.items(), key=lambda item: item[0][0])]


def _execution_view(report: SessionExecutionReport | None) -> ExecutionView | None:
    if report is None or report.provenance is Provenance.NONE:
        return None
    components: list[ScoreComponentView] = []
    score = None
    if report.scores is not None:
        score = report.scores.composite
        for name in ("duration", "intensity", "structure"):
            value = getattr(report.scores, name)
            if value is not None:
                components.append(ScoreComponentView(
                    name=name, value=value, weight=report.scores.weights.get(name, 0.0),
                ))
    return ExecutionView(
        executed=True,
        provenance=report.provenance.value,
        no_device_data="no_device_data" in report.flags,
        score=score,
        components=components,
        adherence_score=report.adherence_score,
        adherence_verdict=report.adherence_verdict,
        deltas=delta_views(report),
        sets=_set_compare_views(report),
        zones=[
            ZoneCompareView(sport=z.sport, metric=z.metric, zone=z.zone, planned_min=z.planned_min,
                            actual_min=z.actual_min)
            for z in report.zones
        ],
        strength=report.strength,
        judged_sets=report.strength.judged if report.strength else None,
    )


def _structure_view(
    ps: PlannedSession,
    report: SessionExecutionReport | None = None,
    past: StrengthPast | None = None,
    prediction: PredictionRecord | None = None,
    *,
    day: dt.date,
    metrics: dict[str, float | None] | None = None,
    zone_sets: dict | None = None,
) -> StructureView:
    dump = ps.prescription.model_dump()
    if ps.sport == "strength":
        rows = (
            [row for exercise in report.strength.exercises for row in exercise.sets]
            if report is not None and report.strength is not None
            else build_planned_strength_rows(ps)
        )
        by_item: dict[tuple[int, int], list] = {}
        for row in rows:
            by_item.setdefault((row.block_index, row.item_index), []).append(row)
        return StructureView(
            kind="strength",
            blocks=normalize_blocks(
                dump.get("blocks") or [],
                set_rows=by_item,
                past=past,
                day=day,
                session_id=ps.id,
            ),
            # A blocks tree has no time axis (the authoring contract), so there is
            # no shape to draw — said once, for the session, never invented.
            profile_unresolved="strength",
        )
    if ps.sport == "other":
        return StructureView(kind="simple", effort=dump.get("effort"),
                             activity_type=dump.get("activity_type"),
                             profile_unresolved="no_steps")
    steps = dump.get("session_structure") or []
    expect = (
        _expectation_from_record(ps.sport, steps, prediction, day)
        if prediction is not None and prediction.predicted and ps.sport in ("run", "bike", "swim")
        else None
    )
    views = normalize_steps(steps, sport=ps.sport, metrics=metrics, zone_sets=zone_sets, expect=expect)
    return StructureView(kind="endurance", steps=views, profile_unresolved=None if views else "no_steps")


def pick_current_week(week_isos: list[str], as_of: dt.date) -> str | None:
    if not week_isos:
        return None
    here = iso_week_of(as_of)
    if here in week_isos:
        return here
    future = sorted((w for w in week_isos if week_monday(w) >= week_monday(here)),
                    key=week_monday)
    return future[0] if future else sorted(week_isos, key=week_monday)[-1]


_SPORT_ORDER = ["swim", "bike", "run", "strength", "other"]


def _week_rollup(sessions: list[SessionView], report: WeekExecutionReport | None) -> WeekRollup:
    by_min: dict[str, float] = {}
    for s in sessions:
        by_min[s.sport] = by_min.get(s.sport, 0.0) + (s.duration_min or 0.0)
    total_min = sum(by_min.values())
    by_sport = [
        SportHours(sport=sp, hours=round(by_min[sp] / 60, 1))
        for sp in _SPORT_ORDER if sp in by_min
    ]
    executed_hours = None
    mean_score = None
    if report is not None:
        if report.duration.actual is not None:
            executed_hours = round(report.duration.actual / 60, 1)
        if report.mean_scores is not None:
            mean_score = report.mean_scores.composite
    return WeekRollup(
        total_hours=round(total_min / 60, 1),
        session_count=len(sessions),
        key_count=sum(1 for s in sessions if s.key),
        by_sport=by_sport,
        done_count=sum(1 for s in sessions if s.status in EXECUTED_STATUSES),
        missed_count=sum(1 for s in sessions if s.status == "missed"),
        executed_hours=executed_hours,
        mean_score=mean_score,
    )


def _commitment_minutes(occurrences: list) -> dict[str, float]:
    """A week's expected occurrences as minutes by sport, in the order the sports first occur."""
    minutes: dict[str, float] = {}
    for occ in sorted(occurrences, key=lambda o: o.day):
        minutes[occ.sport] = minutes.get(occ.sport, 0.0) + occ.duration_minutes
    return {sport: round(total, 1) for sport, total in minutes.items()}


def _commitment_day_views(occurrences: list) -> list[CommitmentDayView]:
    """Collapse expected occurrences into one calendar line per (date, commitment).

    A two-leg commute is one muted row with a count, not two prescription cards —
    the whole point of gap 22 is that these are not sessions.
    """
    grouped: dict[tuple[dt.date, str | None], list] = {}
    for o in occurrences:
        grouped.setdefault((o.day, o.commitment_id), []).append(o)
    out: list[CommitmentDayView] = []
    for (day, cid), occs in sorted(
        grouped.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")
    ):
        first = occs[0]
        total_km = sum(o.distance_km for o in occs if o.distance_km is not None)
        out.append(CommitmentDayView(
            commitment_id=cid,
            date=day,
            label=first.label,
            sport=first.sport,
            count=len(occs),
            duration_min=round(sum(o.duration_minutes for o in occs), 1),
            distance_label=fmt_km(total_km) if total_km else None,
            load_basis=first.load_basis,
        ))
    return out


def _unplanned_views(
    report: WeekExecutionReport | None,
    *,
    activity_key_by_uuid: dict[str, str],
    title_by_uuid: dict[str, str | None],
) -> list[UnplannedActivityView]:
    """Executed-but-unmatched activities, display-ready for the calendar."""
    if report is None:
        return []
    out: list[UnplannedActivityView] = []
    for u in report.unplanned:
        if u.distance_km:
            distance = (
                fmt_distance_m(u.distance_km * 1000) if u.sport == "swim"
                else fmt_km(u.distance_km)
            )
        else:
            distance = None
        out.append(UnplannedActivityView(
            activity_key=activity_key_by_uuid.get(u.activity_id),
            date=u.date,
            sport=u.sport,
            title=title_by_uuid.get(u.activity_id),
            duration_min=float(u.minutes),
            distance_label=distance,
            load_label=str(round(u.load_score)) if u.load_score is not None else None,
            commitment_id=u.commitment_id,
            commitment_label=u.commitment_label,
        ))
    return out


#: Stats judges recent weeks on their own-day anchors. Its older weeks retain the
#: existing coarse current-anchor treatment; explicitly requested weeks are bounded.
PLAN_WINDOW_PAST_WEEKS = 2


def in_plan_window(start_date: dt.date, iso_week: str, *, today: dt.date, current_week: str | None) -> bool:
    """Whether a week is in the window: this week, the ``PLAN_WINDOW_PAST_WEEKS`` before
    it, every later week, and always the rows' current week (``pick_current_week``: an
    ended plan's last row keeps its own-day anchors)."""
    window_start = monday_of(today) - dt.timedelta(weeks=PLAN_WINDOW_PAST_WEEKS)
    return start_date >= window_start or iso_week == current_week


def target_context(session: Session, *, as_of: AsOf = None) -> tuple[dict, dict]:
    """The canonical display targets, today's unless ``as_of`` names a day's, with the same failure
    policy on every view."""
    try:
        metrics = build_threshold_dict(session, as_of=as_of)
        zone_sets = to_resolver_dict(get_current_training_zones(session, as_of=as_of))
    except SQLAlchemyError:
        raise  # a DB failure must surface, not render as "no thresholds"
    except Exception as exc:  # noqa: BLE001 — missing thresholds must not break the snapshot
        # Logged: every session target now reads relative, and nothing on the
        # screen says why. The snapshot still renders — never a 500 for this.
        log_swallowed(logger, "dashboard thresholds unavailable; session targets shown relative", exc)
        metrics, zone_sets = {}, {}
    return metrics, zone_sets


def executed_week_sessions(session: Session, iso_week: str) -> set[str]:
    """The ids of the week's sessions its summary saw done: the status a failed report falls
    back on, so a done session never reads missed. Empty when the summary fails too."""
    try:
        summary = get_week_execution_summary(session, iso_week)
    except SQLAlchemyError:
        raise
    except Exception:  # noqa: BLE001 — the report's failure is logged already
        return set()
    return {entry.id for entry in summary.planned.sessions if entry.executed} if summary.planned else set()


def prime_target_context(
    session: Session, *, as_of: dt.date, own_day_weeks: list[str], session_ids: set[str] | None = None,
) -> None:
    """Prime every threshold read a plan read is about to make, in one batch
    (``threshold_state.candidates.prime_threshold_reads``): today's targets
    (:func:`target_context`) and the own day of each matched session in ``own_day_weeks``,
    the weeks judged on their own-day anchors (of ``session_ids`` alone when given).

    Batching keeps every fallback: a week whose summary cannot be built is left to its
    report, and a batch that fails is logged and left to the reads, which then fail soft or
    succeed exactly as they would have unprimed. Without a request memo there is nothing to
    seed, and nothing is read.
    """
    from traen.analytics.execution import own_day_horizons
    from traen.analytics.threshold_state.candidates import prime_threshold_reads
    from traen.memo import memo_active

    if not memo_active():
        return
    horizons = [normalise_as_of(None)]
    for iso_week in own_day_weeks:
        try:
            horizons += own_day_horizons(session, iso_week, as_of=as_of, session_ids=session_ids)
        except SQLAlchemyError:
            raise
        except Exception:  # noqa: BLE001 — the week's report keeps the bad-week fallback
            continue
    try:
        prime_threshold_reads(session, horizons)
    except SQLAlchemyError:
        raise
    except Exception:  # noqa: BLE001 — the reads keep their own missing-threshold fallback
        logger.warning("threshold batching unavailable; each date reads its own sources", exc_info=True)


def build_session_detail(session: Session, *, as_of: dt.date, iso_week: str, session_id: str) -> SessionView | None:
    """One presentation model; matching still sees all siblings in the containing week.

    Unlike a Calendar read this does not build sibling execution details, strength
    progressions, predictions, commitments, unplanned rows or week/macro rollups.

    A done session reads on the thresholds of the day it was done, at any age: its report and its
    planned targets here, as its recording's parts do beside them (``recording_parts``). On today's,
    a target the plan and the recording both name would read as two.
    """
    from uuid import UUID

    from sqlalchemy import select

    from traen.db.models import ActivityResult, RawActivity

    weeks = load_weeks(session, [iso_week])
    if not weeks:
        return None
    week = weeks[0]
    ps = next((ps for ps in week.sessions if ps.id == session_id), None)
    if ps is None:
        return None
    monday = week_monday(iso_week)
    prime_target_context(session, as_of=as_of, own_day_weeks=[iso_week], session_ids={session_id})
    metrics, zone_sets = target_context(session)
    revisions = session_revisions(session, [ps.id]) if ps.id else {}
    executed = False
    try:
        report = build_matched_session_report(
            session, iso_week, session_id, as_of=as_of,
            metrics=metrics, zone_sets=zone_sets,
            own_day_anchors=True,
            revisions=revisions,
        )
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 - same missing-analysis fallback as Calendar
        log_swallowed(logger, "dashboard session report failed; the session shows its status alone", exc,
                      iso_week=iso_week)
        report = None
        executed = session_id in executed_week_sessions(session, iso_week)
    activity_keys, swim_reports = {}, {}
    if report is not None and report.matched_activity_id:
        row = session.execute(
            select(RawActivity.provider_activity_id, RawActivity.provider, RawActivity.raw_data["swim_report"],
                   ActivityResult.started_at)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
            .where(ActivityResult.id == UUID(report.matched_activity_id))
        ).one_or_none()
        if row:
            metrics, zone_sets = target_context(session, as_of=scoring_horizon(min(athlete_day(row[3]), as_of)))
            activity_keys[report.matched_activity_id] = row[0]
            if row[1] == "manual" and row[2]:
                swim_reports[report.matched_activity_id] = row[2]
    past = strength_past(session, as_of=as_of) if ps.sport == "strength" else None
    to_come = ps.sport in ESTIMATED_SPORTS and monday + dt.timedelta(days=day_of_week(ps.day)) >= as_of
    book = load_speed_book(session, as_of=as_of, profile=metrics, zone_sets=zone_sets) if to_come else None
    view = build_session_view(
        monday, ps, report, as_of, activity_key_by_uuid=activity_keys,
        swim_report_by_uuid=swim_reports, past=past,
        prediction=_latest_record(revisions, ps.id), metrics=metrics, zone_sets=zone_sets, executed=executed,
        speed_book=book,
    )
    # The session's changes, from the revisions read above for the prediction: the page only. The ids
    # their reasons cite read as the Plan screen names them.
    stamps = revisions.get(ps.id, [])
    names = cited_names(session, cited_ids(stamp.reason for stamp in stamps), shown=SHOWN_KINDS)
    view.changes = session_changes(stamps, names)
    return view


#: How many sessions after today Today's payload carries (``TodayPlan.upcoming``): the desktop's "Coming
#: up" lists five, and a few more leave room for the ones the screen drops (done ahead of their day).
UPCOMING = 8


def build_plan_payload(
    session: Session, *, as_of: dt.date, requested_weeks: list[str], summary_only: bool = False,
    week_items: dict[str, WeekFormat] | None = None,
) -> PlanPayload | TodayPlan | None:
    """The plan payload of the ``requested_weeks`` (ISO weeks), filtered in SQL before
    prescriptions are materialized. ``summary_only`` omits detailed analysis and returns the
    distinct TodayPlan contract, keeping its completion semantics.

    Requested weeks carry their role from the plan's ``week`` item (``week_roles``). ``week_items``
    hands over the week items the caller has read already (the Calendar's), so they are not read
    twice. A requested week with no stored row is built as an empty plan week through the same
    loop: no sessions, but its standing commitments' occurrences and the activities recorded in it
    (the execution report's unplanned part), so a synced run shows on a week the plan never wrote.
    Under ``summary_only`` (Today) the shown week is the athlete's present ISO week, with or without
    a row; there only that week is built so, and the payload is None only when the athlete has
    neither a stored week nor a ``set`` week item.
    """
    labels = stored_week_labels(session)
    stored = load_weeks(session, requested_weeks)
    roles = week_roles(session, requested_weeks, week_items=week_items)
    if not stored and not labels and not roles and not (summary_only and set_weeks(session)):
        return None
    # Two weeks, kept apart. The anchor week is the rows' rule (``pick_current_week``): an ended
    # plan's last row keeps its own-day anchors (``in_plan_window``), on every screen alike. The
    # shown week is Today's own rule, the present ISO week; it never moves an anchor.
    anchor_week = pick_current_week(labels, as_of)
    current_week = iso_week_of(as_of) if summary_only else anchor_week
    # Today shows its present week only.
    shown = [current_week] if summary_only else sorted(set(requested_weeks))
    weeks_out = _week_views(session, as_of=as_of, stored=stored, shown=shown, roles=roles,
                            anchor_week=anchor_week, summary_only=summary_only)
    if not weeks_out:
        return PlanPayload(today=as_of, current_week=current_week)
    if summary_only:
        future = sorted((s for w in weeks_out for s in w.sessions if s.date > as_of), key=lambda s: s.date)
        return TodayPlan(
            today=as_of, current_week=current_week, available_weeks=labels or [],
            weeks=[w for w in weeks_out if w.iso_week == current_week],
            next_session=future[0] if future else None, upcoming=future[:UPCOMING],
        )
    return PlanPayload(today=as_of, current_week=current_week, weeks=weeks_out)


def build_week_summaries(
    session: Session, *, as_of: dt.date, iso_weeks: list[str], week_items: dict[str, WeekFormat] | None = None,
) -> list[WeekSummaryView]:
    """Every week of ``iso_weeks`` as Today's summary of it, in week order, whether the plan stored it
    or not (the Calendar grid's weeks): a week with no stored row is built as ``build_plan_payload``
    builds one, with its role, its commitments and what was recorded in it, and an athlete with no
    plan at all still gets each week. ``week_items`` as ``build_plan_payload`` takes them."""
    anchor_week = pick_current_week(stored_week_labels(session), as_of)
    return _week_views(
        session, as_of=as_of, stored=load_weeks(session, iso_weeks), shown=sorted(set(iso_weeks)),
        roles=week_roles(session, iso_weeks, week_items=week_items), anchor_week=anchor_week, summary_only=True,
    )


def _week_views(
    session: Session, *, as_of: dt.date, stored: list[WeekFile], shown: list[str],
    roles: dict[str, WeekRoleView], anchor_week: str | None, summary_only: bool,
) -> list[WeekView | WeekSummaryView]:
    """The views of the ``stored`` weeks and of every ``shown`` week, in week order: the loop
    ``build_plan_payload`` and ``build_week_summaries`` share. ``anchor_week`` is the rows' current
    week (``pick_current_week``), which decides the weeks judged on their own-day anchors."""

    def in_window(week) -> bool:
        return in_plan_window(week_monday(week.iso_week), week.iso_week, today=as_of, current_week=anchor_week)

    # A shown week with no stored row: an empty plan week, so the loop below still reads what was
    # recorded in it and the commitments due in it.
    have = {w.iso_week for w in stored}
    weeks = [*stored, *(WeekFile(iso_week=iso) for iso in shown if iso not in have)]
    if not weeks:
        return []
    # Matched-activity deep-link keys: ActivityResult UUID → stable Garmin id.
    # matched_activity_id on the execution report is the UUID; the activity
    # detail endpoint is keyed by the provider id, so map it through here once.
    from sqlalchemy import select as _select

    from traen.analytics.activity_history import activities_on_days
    from traen.db.models import ActivityResult as _AR
    from traen.db.models import RawActivity as _RA

    # Each requested week is independent: a distant next session must not
    # turn the gap between it and today into a history scan.
    activity_ids = [a.id for w in weeks for a in activities_on_days(
        session, week_monday(w.iso_week), week_monday(w.iso_week) + dt.timedelta(days=6),
    )]
    # The mapping needs three light columns per row — never the raw payload.
    # This used to select `raw_data` for EVERY activity to read one key off the
    # few manual swim rows: megabytes of Garmin summary JSON per snapshot, the
    # single heaviest statement of the whole request.
    _activity_rows = session.execute(
        _select(_AR.id, _RA.provider_activity_id, _AR.title)
        .join(_RA, _AR.raw_activity_id == _RA.id)
        .where(_AR.id.in_(activity_ids))
    ).all()
    activity_key_by_uuid = {str(uuid): pid for uuid, pid, _t in _activity_rows}
    title_by_uuid = {str(uuid): title for uuid, _pid, title in _activity_rows}
    # The athlete's swim reports ride the frozen manual payload: a parsed swim's
    # set table is read off it, not recomputed, so the dashboard shows exactly
    # the structure that produced the load. Only manual rows can carry one, and
    # only the one key is projected (`->` on a non-object raw_data yields NULL,
    # matching the old isinstance-dict guard).
    _swim_rows = [] if summary_only else session.execute(
        _select(_AR.id, _RA.raw_data["swim_report"])
        .join(_RA, _AR.raw_activity_id == _RA.id)
        .where(_RA.provider == "manual")
        .where(_AR.id.in_(activity_ids))
    ).all()
    swim_report_by_uuid = {str(uuid): payload for uuid, payload in _swim_rows if payload}
    past = strength_past(session, as_of=as_of) if (
        not summary_only and any(ps.sport == "strength" for week in weeks for ps in week.sessions)
    ) else None
    # Threshold/zone context once for all weeks: the execution assembler needs it
    # for planned-load estimates and zone resolution, and every step resolves its
    # absolute target and profile segment from it (m003 TASK-008) — one read per
    # snapshot, never one per step. Primed first with each window week's own days, so every
    # threshold read this payload makes is one batch.
    prime_target_context(session, as_of=as_of, own_day_weeks=[w.iso_week for w in weeks if in_window(w)])
    metrics, zone_sets = target_context(session)
    # The laps a run or ride still to come reads its distance from: one read for the payload.
    to_come = any(
        ps.sport in ESTIMATED_SPORTS and week_monday(w.iso_week) + dt.timedelta(days=day_of_week(ps.day)) >= as_of
        for w in weeks for ps in w.sessions
    )
    speed_book = load_speed_book(session, as_of=as_of, profile=metrics, zone_sets=zone_sets) if to_come else None
    # Standing commitments (gap 22): a day row for each expected occurrence today and after.
    # Past days are the activity mirror's business: an executed leg arrives below as a
    # commitment-attributed unplanned row, and a leg that never happened renders as nothing,
    # because an occurrence has no completion status and a work-from-home day is not
    # non-compliance. The week's planned time counts every day's (`commitment_minutes`), as
    # Stats does, so one week reads one planned time on every screen (D220).
    weeks_sorted = sorted(weeks, key=lambda w: w.iso_week)
    occurrences_by_iso: dict[str, list] = {}
    commitment_rows = list_commitments(session)
    # What the athlete can do when: a closed sport's commitment does not happen, and a planned day from today on that
    # falls outside their week says so.
    first_day = week_monday(weeks_sorted[0].iso_week)
    last_day = week_monday(weeks_sorted[-1].iso_week) + dt.timedelta(days=6)
    own = own_week(session, first_day, last_day) if commitment_rows or last_day >= as_of else NOTHING_SAID
    for occ in occurrences_for(session, start=first_day, end=last_day, commitments=commitment_rows, closed=own.closed):
        occurrences_by_iso.setdefault(iso_week_of(occ.day), []).append(occ)
    # The expected line reads the prediction on each session's latest revision (W2c): one
    # query for every session shown, handed to every week's execution report too (it read
    # its own week's revisions — one round trip per stored week).
    revisions = {} if summary_only else session_revisions(
        session, (ps.id for w in weeks_sorted for ps in w.sessions if ps.id)
    )
    weeks_out: list[WeekView | WeekSummaryView] = []
    for week_file in weeks_sorted:
        iso = week_file.iso_week
        monday = week_monday(iso)
        executed: set[str] = set()
        try:
            # The payload shows neither hr_vs_expected nor the "anchors changed" note, so it
            # makes neither read: they would cost a stream and a pipeline pass per recorded
            # training day of every week (the session stimulus phase-4 review, P4-01). A
            # window week's sessions are judged on the anchors of their own days, as
            # week_review(detail), session_structure and the activity page judge them (bug
            # hunt BH-24): the window bounds that cost. An older week stays on today's
            # anchors: on every stored week the cost would grow with the athlete's history.
            report = build_week_execution_report(
                session, iso, as_of=as_of, metrics=metrics, zone_sets=zone_sets, analyst_reads=False,
                own_day_anchors=in_window(week_file), revisions=revisions,
                summary_only=summary_only,
            )
        except SQLAlchemyError:
            raise  # a DB failure must surface, not render as an unexecuted week
        except Exception as exc:  # noqa: BLE001 — a bad plan/week must not break the snapshot
            log_swallowed(logger, "dashboard week report failed; its sessions show their status alone", exc,
                          iso_week=iso)
            report = None
            executed = executed_week_sessions(session, iso)
        report_by_id: dict[str, SessionExecutionReport] = (
            {r.session_id: r for r in report.sessions} if report else {}
        )
        sessions_out: list[SessionView] = []
        for ps in week_file.sessions:
            if summary_only:
                view = build_session_summary(
                    monday, ps, report_by_id.get(ps.id), as_of,
                    activity_key_by_uuid=activity_key_by_uuid, metrics=metrics, zone_sets=zone_sets,
                    executed=ps.id in executed, speed_book=speed_book,
                )
            else:
                view = build_session_view(monday, ps, report_by_id.get(ps.id), as_of,
                                         activity_key_by_uuid=activity_key_by_uuid,
                                         swim_report_by_uuid=swim_report_by_uuid,
                                         past=past,
                                         prediction=_latest_record(revisions, ps.id),
                                         metrics=metrics, zone_sets=zone_sets, executed=ps.id in executed,
                                         speed_book=speed_book)
            sessions_out.append(view)
        occurrences = occurrences_by_iso.get(iso, [])
        planned = [Planned(monday + dt.timedelta(days=day_of_week(ps.day)), ps.sport, session_minutes(ps), is_rehab(ps))
                   for ps in week_file.sessions]
        week_view = WeekSummaryView if summary_only else WeekView
        weeks_out.append(week_view(
            iso_week=iso, start_date=monday, end_date=monday + dt.timedelta(days=6),
            notes=week_file.notes, role=roles.get(iso), sessions=sessions_out,
            rollup=_week_rollup(sessions_out, report),
            commitments=_commitment_day_views([o for o in occurrences if o.day >= as_of]),
            commitment_minutes=_commitment_minutes(occurrences),
            outside_own_week=days_outside(own, planned, occurrences, today=as_of),
            unplanned=_unplanned_views(
                report,
                activity_key_by_uuid=activity_key_by_uuid,
                title_by_uuid=title_by_uuid,
            ),
        ))
    return weeks_out


def build_session_summary(
    monday: dt.date, ps: PlannedSession,
    report: SessionExecutionReport | None, today: dt.date, *,
    activity_key_by_uuid: dict[str, str], metrics: dict[str, float | None], zone_sets: dict,
    executed: bool = False, speed_book: SpeedBook | None = None,
) -> SessionSummary:
    """Project the same prescribed targets and completion ladder into Today's card. ``executed``:
    with no report, whether the week's summary saw the session done (``executed_week_sessions``)."""
    dump = ps.prescription.model_dump()
    gi = dump.get("general_info") or {}
    sdate = monday + dt.timedelta(days=day_of_week(ps.day))

    def compact(step: StepView) -> ProfileStepSummary:
        return ProfileStepSummary(
            kind=step.kind, name=step.name, intent=step.intent, measure=step.measure,
            count=step.count, intensity_target=step.intensity_target, profile=step.profile,
            children=[compact(child) for child in step.children],
        )

    steps = normalize_steps(dump.get("session_structure") or [], sport=ps.sport,
                            metrics=metrics, zone_sets=zone_sets) if ps.sport in ("run", "bike", "swim") else []
    execution = None
    if report is not None and report.provenance is not Provenance.NONE:
        execution = CompletionSummary(provenance=report.provenance.value,
                                      no_device_data="no_device_data" in report.flags,
                                      judged_sets=report.strength.judged if report.strength else None)
    status = report.status.value if report else status_on(sdate, executed, today)
    return SessionSummary(
        id=ps.id, date=sdate,
        weekday=weekday_abbr(sdate), part=_part_from_title(ps.title),
        sport=ps.sport, title=ps.title, purpose=ps.purpose,
        description=dump.get("description") or "", workout_type=gi.get("workout_type"),
        difficulty=gi.get("difficulty"),
        status=status,
        key=is_key_session(ps.sport, gi),
        duration_min=gi.get("estimated_duration_minutes") or dump.get("duration_minutes"),
        actual_duration_min=next((d.actual for d in report.deltas if d.metric == "duration_min"), None)
        if report else None,
        distance_label=fmt_distance_label(ps.sport, gi),
        estimated_distance_label=estimated_distance_label(ps, gi, status, speed_book, metrics, zone_sets),
        preview=SessionPreview(
            steps=[compact(s) for s in steps],
            profile_unresolved="strength" if ps.sport == "strength" else None if steps else "no_steps",
        ),
        execution=execution,
        activity_key=activity_key_by_uuid.get(report.matched_activity_id) if report else None,
    )


def build_session_view(
    monday: dt.date, ps: PlannedSession,
    report: SessionExecutionReport | None, today: dt.date,
    activity_key_by_uuid: dict[str, str] | None = None,
    past: StrengthPast | None = None,
    swim_report_by_uuid: dict[str, dict] | None = None,
    prediction: PredictionRecord | None = None,
    *,
    metrics: dict[str, float | None] | None = None,
    zone_sets: dict | None = None,
    executed: bool = False,
    speed_book: SpeedBook | None = None,
) -> SessionView:
    """One session's view. ``prediction`` is the prediction record on the session's latest
    revision, the one the athlete will execute: with it, an upcoming run, bike or swim
    session's work steps carry their expected line, read from the record (session stimulus
    W2b, W2c). Without one (written before records existed, or not predicted) the line
    shows nothing: it is never recomputed under today's anchors and tables. A session
    already done or missed carries none either: ``plan_compare``'s ``hr_vs_expected`` is the
    after-session reading. ``executed``: with no report, whether the week's summary saw the
    session done (``executed_week_sessions``)."""
    dump = ps.prescription.model_dump()
    gi = dump.get("general_info") or {}
    sdate = monday + dt.timedelta(days=day_of_week(ps.day))
    # The execution report's ladder; with no report, its first rung.
    status = report.status.value if report is not None else status_on(sdate, executed, today)
    upcoming = prediction if status in ("today", "planned") else None
    structure = _structure_view(
        ps, report, past, upcoming, day=sdate, metrics=metrics, zone_sets=zone_sets,
    )
    duration_min = gi.get("estimated_duration_minutes") or dump.get("duration_minutes")
    equipment = (
        _collect_equipment(structure.steps)
        if structure.kind == "endurance"
        else [_humanize(e) for e in (gi.get("equipment_needed") or [])]
    )
    activity_key = None
    swim_report = None
    if report is not None and report.matched_activity_id:
        if activity_key_by_uuid:
            activity_key = activity_key_by_uuid.get(report.matched_activity_id)
        if swim_report_by_uuid:
            swim_report = swim_report_by_uuid.get(report.matched_activity_id)
    return SessionView(
        id=ps.id,
        date=sdate,
        weekday=weekday_abbr(sdate),
        part=_part_from_title(ps.title),
        sport=ps.sport,
        title=ps.title,
        purpose=ps.purpose,
        workout_type=gi.get("workout_type"),
        difficulty=gi.get("difficulty"),
        status=status,
        key=is_key_session(ps.sport, gi),
        duration_min=duration_min,
        distance_label=fmt_distance_label(ps.sport, gi),
        estimated_distance_label=estimated_distance_label(ps, gi, status, speed_book, metrics, zone_sets),
        pool_length=gi.get("pool_length"),
        equipment=equipment,
        rpe_overall=_rpe_overall(structure.steps) if structure.kind == "endurance" else None,
        description=dump.get("description") or "",
        structure=structure,
        fuelling=getattr(ps.prescription, "fuelling", None),
        execution=_execution_view(report),
        activity_key=activity_key,
        swim_report=swim_report,
    )
