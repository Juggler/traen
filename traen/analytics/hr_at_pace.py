"""Easy runs' heart rate at pace: the newest three weeks' runs against the eight before them, on one HR-speed slope
from the athlete's anchors (WORKLOG D235, E-S219).

A speed/HR ratio rises with speed (about 12 % across 0.70-0.88 of threshold speed on the linear HR-speed model,
E-S219), so a median ratio over runs of different paces reads the pace mix as much as fitness. This reading takes the
pace out as Vesterinen 2014's index does (Nuuttila 2021 gives its formula): each run's average HR less ``k`` times its
average speed, ``k`` the athlete's own HR per m/s, there ``(HRmax − HR_standing) / peak speed`` with ``HR_standing``
the nocturnal resting HR plus :data:`STANDING_ABOVE_RESTING`. traen holds neither an HRmax nor a peak speed, so it
puts the pipeline's LTHR and threshold speed in their place: the line from standing to threshold, not to maximum, a
heuristic and not the sources' k (E-S219). The figure is the median of the current runs' ``HR − k·v`` less the
reference runs' median of it, in whole bpm: on the index's terms, ``−k`` times its change. A value, with no word and
no band. ``k`` is not fitted to the athlete's runs: a line through a few easy runs takes up whatever else moves with
their speed (a long run's drift, terrain, the day's heat), and on the athlete's snapshot it predicted a held-out run
worse than k did (E-S219).

- **k** = (LTHR − (resting HR + :data:`STANDING_ABOVE_RESTING`)) / threshold speed, bpm per m/s, every term on the
  reading's last day: the LTHR (``lthr_run``) and threshold speed the transform's set holds that day
  (``zones_view.transform_anchors``, the pipeline's: never a candidate read, ``threshold-pipeline``), one k and one
  yardstick for both sides; the resting HR the median of the 28 nights before that day as the wellness view's band
  takes it (``wellness_view.daily_baselines``' ``chronic_median``: none below its 14 nights, a recorded illness's
  nights left out, reaching back for 28 outside it). Garmin's resting HR is a day's lowest 30 minutes, below the
  nocturnal mean the sources add 26 to, which raises k a little (E-S219).
- **Easy runs** (:func:`easy_ratio`): a run a device recorded outdoors with a position fix (:data:`LOCATED`,
  ``resolve_activity_conditions``' located states: no treadmill, indoor or virtual run, no self-report, and no run
  with GPS off, a treadmill run under the generic type among them, whose speed the watch's accelerometer estimates
  as an indoor run's is, ``INDOOR_RUN_TYPE_KEYS``) and not on a trail (Garmin's ``trail_running``,
  ``TRAIL_RUN_TYPE_KEYS``: the ground, not the effort, sets its speed; Nuuttila 2021 left trail runs out),
  :data:`MIN_MINUTES` minutes or longer, with an average HR and a speed (``efficiency.run_speed``, the run EF's raw
  speed), its recording not flagged as a glitch (``athlete_flagged``) and its HR not the watch's wrist sensor's
  (``hr_source``: in activity its error is about 10 bpm and leans high, and it can lock onto cadence, E-S62; a run of
  unknown sensor stays; a run the strap measured too little of has no average HR, and one it measured most of is read
  at its speed over those seconds, ``efficiency.speed_beside_hr``), at :data:`SPEED_BAND` of the threshold speed
  above, both ends in; with no threshold speed, no reading.
- **One method**: where any of these runs' recordings says what the strap measured (``ActivityResult.strap_hr``), only
  such runs are read, on both sides. Their HR leaves out what a dry strap or the wrist read, which moves an average by
  as much as the figure says (E-S287), with no change in the athlete.
- **The windows**: the :data:`CURRENT_DAYS` days to the reading's day against the :data:`REFERENCE_DAYS` before
  them, which share none; a heuristic (E-S219). A reference run on a day inside a recorded illness is left out
  (``traen.plan.items_read.illness_window``, the days every wellness reference leaves out, E-S200; Nuuttila 2021 left
  ill weeks out), so an ill week does not set what the newer runs are read against; the current side keeps its runs,
  being what is read. A role that cannot read the plan store (``items_readable``: the read-only role) reads no
  illness: every reference run stays and the resting-HR median counts every night, as the wellness view does when
  handed no ill days.
- **No figure** with fewer than :data:`MIN_RUNS` runs on a side, or with no k: no LTHR, no resting HR, or an LTHR
  at or below the HR standing (a k of 0 or below, :data:`NO_SLOPE`: a low provisional LTHR beside a high resting HR,
  on which the line would read HR falling with speed).
- **Beside it**, each side's runs, median RPE and feel (``efficiency.resolve_effort``, the reports loaded first),
  median speed ratio and median minutes: what else moves HR at a pace (effort, the pace mix, and duration, since
  drift starts at 10-20 min, E-S65). Higher HR at a pace can be heat, illness, a break or a block not absorbed; lower
  can be fitness, or overload in trained athletes (E-S219); the reading says which runs it compares, not which.

:func:`hr_at_pace_text` prints it, one line, for the brief's ``latest`` (``traen.coach.dose``: a write cannot move
it, so a write's answer does not read it) and ``week_review`` alike; ``week_review`` says what it is in
:data:`DEFINITION`. Where its read raises, each prints :data:`UNREADABLE` and the rest stands.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from traen.analytics.efficiency import resolve_effort, run_speed, speed_beside_hr
from traen.analytics.environment import resolve_activity_conditions
from traen.analytics.response.personal import STANDING_ABOVE_RESTING, slope_k
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import HrSource, SportType
from traen.schemas.conditions import ConditionsState
from traen.transformers.garmin import TRAIL_RUN_TYPE_KEYS

#: The current side: the days to the reading's day, that day included.
CURRENT_DAYS = 21
#: The reference side: the days before the current side.
REFERENCE_DAYS = 56
#: Average speed over the threshold speed, both ends in: Friel's run-pace Z2 (0.78-0.88, ``RUN_PACE_DEFAULTS``)
#: and the easy running below it to 0.70, a floor of traen's own (heuristic, not Friel's). A speed/HR ratio rises
#: about 12 % across it (E-S219), which ``k`` takes out.
SPEED_BAND = (0.70, 0.88)
#: A run's shortest timer, as the EF trend's steady floor (``efficiency._EF_MIN_STEADY_MINUTES``).
MIN_MINUTES = 30
#: The fewest runs on a side for a figure.
MIN_RUNS = 3
#: The resolver fields ``k`` reads (``zones_view.transform_anchors``).
LTHR_FIELD = "lthr_run"
THRESHOLD_FIELD = "threshold_speed"
#: Why no k stands, as the line says it.
NO_LTHR = "no LTHR"
NO_RESTING_HR = "no resting HR"
NO_SLOPE = f"LTHR <= resting HR + {STANDING_ABOVE_RESTING}"
#: What the brief's ``latest`` and ``week_review`` print where the read raised: the rest of each stands.
UNREADABLE = "easy runs HR at pace could not be read"
#: The conditions of a run recorded outdoors: ``resolve_activity_conditions``' two located states, outdoor by type
#: and with a position fix. The type decides first, since a position alone is not evidence of being outdoors
#: (Zwift supplies coordinates, ``db.scoped.activity_provenance_by_raw_id``); the fix then says GPS measured the
#: speed. A run of an outdoor type with none (``UNLOCATED``: GPS off, a treadmill run under the generic
#: ``running``) has the accelerometer's estimate for its speed, as an indoor run does.
LOCATED = frozenset({ConditionsState.OBSERVED, ConditionsState.NOT_RETURNED})


#: What the line is, said once beside it in ``week_review``'s efficiency definitions.
DEFINITION = (
    f"easy runs: outdoor with GPS, not trail, >= {MIN_MINUTES} min, {SPEED_BAND[0]:.2f}-{SPEED_BAND[1]:.2f} of "
    "threshold speed (the threshold_pace in force on the reading's last day, for both sides), HR not from the wrist "
    "sensor; reference runs on recorded ill days left out; once a run's recording says what its chest strap measured "
    "well, only such runs, on both sides. Each run's HR less k x its speed (m/s), k = (LTHR - "
    f"(28-night median resting HR + {STANDING_ABOVE_RESTING})) / threshold speed, on the reading's last day; the "
    f"figure is the newer runs' median of it minus the older runs', the {CURRENT_DAYS} days to the week's end (today "
    f"while it runs) against the {REFERENCE_DAYS} before, beside each side's runs, median RPE/feel (feel 1 very weak "
    f"to 5 very strong), speed ratio (pace) and minutes. No figure with fewer than {MIN_RUNS} runs a side, no LTHR, "
    f"no resting HR or {NO_SLOPE}. Higher can be heat, illness, a break or a block not absorbed; lower can be "
    "fitness, or overload in trained athletes"
)


@dataclass(frozen=True, slots=True)
class EasyRunSide:
    """One side's easy runs: how many, and the medians of their RPE, feel, speed ratio and minutes (each None
    when no run of the side holds one)."""

    runs: int
    rpe: float | None
    feel: float | None
    ratio: float | None
    minutes: float | None


@dataclass(frozen=True, slots=True)
class HrAtPace:
    """The reading as of ``as_of`` (the module docstring)."""

    as_of: dt.date
    current: EasyRunSide
    reference: EasyRunSide
    #: bpm per m/s (:func:`slope_k`), above 0; None with no LTHR or no resting HR, or at 0 or below.
    k: float | None
    #: Why no k stands (:data:`NO_LTHR`, :data:`NO_RESTING_HR`, :data:`NO_SLOPE`); None when one does.
    missing: str | None
    #: The current runs' median ``HR − k·v`` less the reference runs'; None when no figure stands.
    bpm: float | None


def easy_ratio(a: ActivityResult, threshold_speed: float, provenance: tuple | None) -> float | None:
    """The run's speed over ``threshold_speed`` when it is an easy run (the module docstring), else None.
    ``provenance`` is ``(provider, activity_type_key, has_position)``, ``activity_history.provenance_by_raw_id``'s;
    a run without one is not known to be outdoors, and one without a position not known to be (:data:`LOCATED`)."""
    if a.sport_type != SportType.RUN or provenance is None or athlete_flagged(a.anomalies):
        return None
    if a.hr_source == HrSource.WRIST_OPTICAL:
        return None
    if not a.avg_hr or (a.duration_minutes or 0) < MIN_MINUTES:
        return None
    provider, type_key, has_position = provenance
    if type_key in TRAIL_RUN_TYPE_KEYS:
        return None
    conditions = resolve_activity_conditions(type_key=type_key, provider=provider, weather=None,
                                             has_gps=has_position)
    speed = run_speed(a)
    if conditions.state not in LOCATED or speed is None:
        return None
    ratio = speed / threshold_speed
    return ratio if SPEED_BAND[0] <= ratio <= SPEED_BAND[1] else None


def _median(values: Sequence[float]) -> float | None:
    return statistics.median(values) if values else None


def _side(runs: Sequence[tuple[ActivityResult, float]], reports: Mapping) -> EasyRunSide:
    efforts = [resolve_effort(a, reports.get(a.raw_activity_id)) for a, _ in runs]
    return EasyRunSide(
        runs=len(runs),
        rpe=_median([e.rpe for e in efforts if e.rpe is not None]),
        feel=_median([e.feel for e in efforts if e.feel is not None]),
        ratio=_median([ratio for _, ratio in runs]),
        minutes=_median([a.duration_minutes for a, _ in runs]),
    )


def hr_at_pace_from_rows(
    current: Sequence[ActivityResult], reference: Sequence[ActivityResult], *, as_of: dt.date,
    threshold_speed: float, lthr: float | None, resting_hr: float | None, provenance: Mapping,
    reports: Mapping[object, SessionReport],
) -> HrAtPace:
    """The reading from each side's activities (any sport; the easy runs are picked here, :func:`easy_ratio`),
    session-free; the reference already without its ill days' runs (:func:`read_hr_at_pace`). ``lthr`` and
    ``resting_hr`` (the 28-night median) give ``k``; either None, or a k of 0 or below, no k and no figure.
    ``provenance`` and ``reports`` are keyed on ``raw_activity_id``; an absent report reads as "no record"
    (``resolve_effort``)."""

    def easy(rows: Sequence[ActivityResult]) -> list[tuple[ActivityResult, float]]:
        picked = ((a, easy_ratio(a, threshold_speed, provenance.get(a.raw_activity_id))) for a in rows)
        return [(a, ratio) for a, ratio in picked if ratio is not None]

    now, before = easy(current), easy(reference)
    if any(a.strap_hr is not None for a, _ in (*now, *before)):
        now, before = ([(a, ratio) for a, ratio in runs if a.strap_hr is not None] for runs in (now, before))
    missing = NO_LTHR if lthr is None else NO_RESTING_HR if resting_hr is None else None
    k = slope_k(lthr, resting_hr, threshold_speed) if missing is None else None
    if k is not None and k <= 0:
        k, missing = None, NO_SLOPE
    bpm = None
    if k is not None and len(now) >= MIN_RUNS and len(before) >= MIN_RUNS:

        def level(runs: list[tuple[ActivityResult, float]]) -> float:
            return statistics.median(
                a.avg_hr - k * speed_beside_hr(a, ratio * threshold_speed) for a, ratio in runs)

        bpm = level(now) - level(before)
    return HrAtPace(as_of=as_of, current=_side(now, reports), reference=_side(before, reports), k=k,
                    missing=missing, bpm=bpm)


def resting_hr_median(session: Session, as_of: dt.date, ill: Collection[dt.date]) -> float | None:
    """The median resting HR of the 28 nights before ``as_of``, as the wellness view's band takes it
    (``daily_baselines``' ``chronic_median``, ``ill`` left out); None below its nights."""
    from traen.analytics.wellness_view import METRIC_CFG, context_days, daily_baselines, fetch_wellness_observations
    from traen.db.models import WellnessMetric

    metric = WellnessMetric.RESTING_HR
    first = as_of - dt.timedelta(days=context_days([metric.value], ill=bool(ill)))
    readings = {(row.date, row.metric.value): row
                for row in fetch_wellness_observations(session, first, as_of, metrics=[metric])}
    (band,) = daily_baselines(readings, metric.value, [as_of], today=as_of, cfg=METRIC_CFG[metric.value],
                              ill_days=ill)
    return band.chronic_median


def read_hr_at_pace(session: Session, *, as_of: dt.date) -> HrAtPace | None:
    """The reading as of ``as_of``, in the caller's athlete scope; None when the transform's set holds no
    threshold speed that day. The recorded illnesses are read here (none on a role that cannot read the plan
    store: the module docstring)."""
    from traen.analytics.activity_history import activities_on_days, provenance_by_raw_id
    from traen.analytics.wellness_view import ILL_REACH_DAYS, ROLLING_7D_REFERENCE_OFFSET
    from traen.analytics.zones_view import transform_anchors
    from traen.interactions.session_report import reports_by_raw_id
    from traen.plan.items_read import illness_window
    from traen.timezone import athlete_day

    anchors = transform_anchors(session, as_of=as_of)
    threshold = anchors.get(THRESHOLD_FIELD)
    if threshold is None or threshold.value <= 0:
        return None
    lthr = anchors.get(LTHR_FIELD)
    first = as_of - dt.timedelta(days=CURRENT_DAYS + REFERENCE_DAYS - 1)
    split = as_of - dt.timedelta(days=CURRENT_DAYS - 1)
    reach = min(first, as_of - dt.timedelta(days=ILL_REACH_DAYS + ROLLING_7D_REFERENCE_OFFSET))
    illness = illness_window(session, reach, as_of, today=as_of)
    ill = frozenset(illness.days) if illness is not None else frozenset()
    runs = [(athlete_day(a.started_at), a) for a in activities_on_days(session, first, as_of)
            if a.sport_type == SportType.RUN]
    raw_ids = [a.raw_activity_id for _, a in runs]
    current = [a for day, a in runs if day >= split]
    reference = [a for day, a in runs if day < split and day not in ill]
    return hr_at_pace_from_rows(current, reference, as_of=as_of, threshold_speed=threshold.value,
                                lthr=lthr.value if lthr is not None else None,
                                resting_hr=resting_hr_median(session, as_of, ill),
                                provenance=provenance_by_raw_id(session, raw_ids),
                                reports=reports_by_raw_id(session, raw_ids))


# ── the line ─────────────────────────────────────────────────────────────────


def _figure(value: float | None) -> str:
    """A median RPE or feel: a tenth only where it is not whole (``2.5``, ``3``); ``-`` for none."""
    return "-" if value is None else f"{value:.1f}".removesuffix(".0")


def hr_at_pace_text(reading: HrAtPace | None) -> str:
    """``easy runs HR at pace +2 bpm, 21d (5) vs 56d before (14); RPE/feel 2/3 vs 2/3; pace 0.79 vs 0.80; 36 vs 41
    min``: the figure, then each side's runs and medians, current first; with no figure, the runs alone, after why
    when no k stands (``none: no LTHR, 21d (5) ...``, ``none: LTHR <= resting HR + 26, ...``); with no threshold
    speed, that."""
    head = "easy runs HR at pace"
    if reading is None:
        return f"{head} none: no threshold pace"
    now, before = reading.current, reading.reference
    sides = f"{CURRENT_DAYS}d ({now.runs}) vs {REFERENCE_DAYS}d before ({before.runs})"
    if reading.bpm is None:
        return f"{head} none{f': {reading.missing}' if reading.missing else ''}, {sides}"
    bpm = round(reading.bpm)
    return (f"{head} {f'{bpm:+d}' if bpm else '0'} bpm, {sides}; "
            f"RPE/feel {_figure(now.rpe)}/{_figure(now.feel)} vs {_figure(before.rpe)}/{_figure(before.feel)}; "
            f"pace {now.ratio:.2f} vs {before.ratio:.2f}; {now.minutes:.0f} vs {before.minutes:.0f} min")
