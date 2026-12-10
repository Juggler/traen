"""Easy runs' heart rate at pace: the newest three weeks' runs against a line fitted over the eight before them
(WORKLOG D235, E-S219).

A speed/HR ratio rises with speed (about 12 % across 0.70-0.88 of threshold speed on the linear HR-speed model,
E-S219), so a median ratio over runs of different paces reads the pace mix as much as fitness. This reading takes
the slope from the athlete's own runs instead, in the spirit of Vesterinen 2014 and Nuuttila 2021: a straight line
of average HR on average speed, fitted by least squares over the reference runs, then the median of each current
run's HR minus the line's HR at that run's speed, in whole bpm. A value, with no word and no band.

- **Easy runs** (:func:`easy_ratio`): a run a device recorded outdoors (``resolve_activity_conditions``:
  no treadmill, indoor or virtual run, no self-report), :data:`MIN_MINUTES` minutes or longer, with an average HR
  and a speed (``efficiency.run_speed``, the run EF's raw speed), its recording not flagged as a glitch
  (``athlete_flagged``) and its HR not the watch's wrist sensor's (``hr_source``: in activity its error is about
  10 bpm and leans high, and it can lock onto cadence, E-S62; a run of unknown sensor stays), at :data:`SPEED_BAND`
  of the threshold speed, both ends in. The threshold speed is the one
  the transform's set holds on the reading's last day (``zones_view.transform_anchors``, the pipeline's: never a
  candidate read, ``threshold-pipeline``), one yardstick for both sides, so their speed ratios compare in absolute
  speed; with none, no reading.
- **The windows**: the :data:`CURRENT_DAYS` days to the reading's day against the :data:`REFERENCE_DAYS` before
  them, which share none; a heuristic (E-S219).
- **No figure** with fewer than :data:`MIN_RUNS` runs on a side, or a fitted slope that is not positive (no spread
  of speeds among the reference runs counts as none): such a line says nothing about HR at a pace.
- **Beside it**, each side's runs, median RPE and feel (``efficiency.resolve_effort``, the reports loaded first),
  median speed ratio and median minutes: what else moves HR at a pace (effort, the pace mix, and duration, since
  drift starts at 10-20 min, E-S65). Higher HR at a pace can be fatigue, heat, illness or a break; lower can be
  fitness, or overload in trained athletes (E-S219); the reading says which runs it compares, not which.

:func:`hr_at_pace_text` prints it, one line, for the dose's ``latest`` and ``week_review`` alike;
``week_review`` says what it is in :data:`DEFINITION`.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from traen.analytics.efficiency import resolve_effort, run_speed
from traen.analytics.environment import resolve_activity_conditions
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import HrSource, SportType

#: The current side: the days to the reading's day, that day included.
CURRENT_DAYS = 21
#: The reference side: the days before the current side.
REFERENCE_DAYS = 56
#: Average speed over the threshold speed, both ends in: Friel's run-pace Z2 (0.78-0.88, ``RUN_PACE_DEFAULTS``)
#: and the easy running below it to 0.70, a floor of traen's own (heuristic, not Friel's), which the overview's
#: run EF reads too (``overview.prepare._EF_RUN_BAND``). A speed/HR ratio rises about 12 % across it (E-S219),
#: which the line takes out.
SPEED_BAND = (0.70, 0.88)
#: A run's shortest timer, as the EF trend's steady floor (``efficiency._EF_MIN_STEADY_MINUTES``).
MIN_MINUTES = 30
#: The fewest runs on a side for a figure.
MIN_RUNS = 3


#: What the line is, said once beside it in ``week_review``'s efficiency definitions.
DEFINITION = (
    f"easy runs: outdoor, >= {MIN_MINUTES} min, {SPEED_BAND[0]:.2f}-{SPEED_BAND[1]:.2f} of threshold speed (today's "
    "threshold_pace for both sides), HR not from the wrist sensor. A straight line of average HR on average speed "
    f"is fitted over the {REFERENCE_DAYS} days before the {CURRENT_DAYS} to the week's end (today while it runs); "
    "the figure is the median of the newer runs' HR minus the line's HR at their speeds, beside each side's runs, "
    "median RPE/feel (feel 1 very weak to 5 very strong), speed ratio (pace) and minutes. No figure with fewer than "
    f"{MIN_RUNS} runs a side or a slope not positive. Higher can be fatigue, heat, illness or a break; lower can be "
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
    #: The line's slope over the reference runs, bpm per m/s; None below :data:`MIN_RUNS` reference runs or with
    #: no spread of their speeds.
    slope: float | None
    #: The median of the current runs' HR minus the line's HR at their speeds; None when no figure stands.
    bpm: float | None


def easy_ratio(a: ActivityResult, threshold_speed: float, provenance: tuple | None) -> float | None:
    """The run's speed over ``threshold_speed`` when it is an easy run (the module docstring), else None.
    ``provenance`` is ``(provider, activity_type_key, has_position)``, ``activity_history.provenance_by_raw_id``'s;
    a run without one is not known to be outdoors."""
    if a.sport_type != SportType.RUN or provenance is None or athlete_flagged(a.anomalies):
        return None
    if a.hr_source == HrSource.WRIST_OPTICAL:
        return None
    if not a.avg_hr or (a.duration_minutes or 0) < MIN_MINUTES:
        return None
    provider, type_key, has_position = provenance
    conditions = resolve_activity_conditions(type_key=type_key, provider=provider, weather=None,
                                             has_gps=has_position)
    speed = run_speed(a)
    if not conditions.outdoor_expected or speed is None:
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


def _line(points: Sequence[tuple[float, float]]) -> tuple[float, float] | None:
    """``(intercept, slope)`` of HR on speed by least squares over ``(speed, HR)`` points; None with no spread of
    speeds (equal ones compared as equal: their float mean can differ from each by a rounding, which would fit a
    slope to noise)."""
    speeds = [v for v, _ in points]
    if max(speeds) - min(speeds) < 1e-9:
        return None
    mean_v, mean_hr = statistics.fmean(speeds), statistics.fmean(hr for _, hr in points)
    spread = sum((v - mean_v) ** 2 for v in speeds)
    slope = sum((v - mean_v) * (hr - mean_hr) for v, hr in points) / spread
    return mean_hr - slope * mean_v, slope


def hr_at_pace_from_rows(
    current: Sequence[ActivityResult], reference: Sequence[ActivityResult], *, as_of: dt.date,
    threshold_speed: float, provenance: Mapping, reports: Mapping[object, SessionReport],
) -> HrAtPace:
    """The reading from each side's activities (any sport; the easy runs are picked here, :func:`easy_ratio`),
    session-free. ``provenance`` and ``reports`` are keyed on ``raw_activity_id``; an absent report reads as
    "no record" (``resolve_effort``)."""

    def easy(rows: Sequence[ActivityResult]) -> list[tuple[ActivityResult, float]]:
        picked = ((a, easy_ratio(a, threshold_speed, provenance.get(a.raw_activity_id))) for a in rows)
        return [(a, ratio) for a, ratio in picked if ratio is not None]

    now, before = easy(current), easy(reference)
    line = _line([(ratio * threshold_speed, float(a.avg_hr)) for a, ratio in before]) if len(before) >= MIN_RUNS \
        else None
    slope = line[1] if line is not None else None
    bpm = None
    if line is not None and line[1] > 0 and len(now) >= MIN_RUNS:
        intercept, slope = line
        bpm = statistics.median(a.avg_hr - (intercept + slope * ratio * threshold_speed) for a, ratio in now)
    return HrAtPace(as_of=as_of, current=_side(now, reports), reference=_side(before, reports), slope=slope, bpm=bpm)


def read_hr_at_pace(session: Session, *, as_of: dt.date) -> HrAtPace | None:
    """The reading as of ``as_of``, in the caller's athlete scope; None when the transform's set holds no
    threshold speed that day."""
    from traen.analytics.activity_history import activities_on_days, provenance_by_raw_id
    from traen.analytics.zones_view import transform_anchors
    from traen.interactions.session_report import reports_by_raw_id
    from traen.timezone import athlete_day

    anchor = transform_anchors(session, as_of=as_of).get("threshold_speed")
    if anchor is None or anchor.value <= 0:
        return None
    first = as_of - dt.timedelta(days=CURRENT_DAYS + REFERENCE_DAYS - 1)
    split = as_of - dt.timedelta(days=CURRENT_DAYS - 1)
    runs = [a for a in activities_on_days(session, first, as_of) if a.sport_type == SportType.RUN]
    raw_ids = [a.raw_activity_id for a in runs]
    current = [a for a in runs if athlete_day(a.started_at) >= split]
    reference = [a for a in runs if athlete_day(a.started_at) < split]
    return hr_at_pace_from_rows(current, reference, as_of=as_of, threshold_speed=anchor.value,
                                provenance=provenance_by_raw_id(session, raw_ids),
                                reports=reports_by_raw_id(session, raw_ids))


# ── the line ─────────────────────────────────────────────────────────────────


def _figure(value: float | None) -> str:
    """A median RPE or feel: a tenth only where it is not whole (``2.5``, ``3``); ``-`` for none."""
    return "-" if value is None else f"{value:.1f}".removesuffix(".0")


def hr_at_pace_text(reading: HrAtPace | None) -> str:
    """``easy runs HR at pace +2 bpm, 21d (5) vs 56d before (14); RPE/feel 2/3 vs 2/3; pace 0.79 vs 0.80; 36 vs 41
    min``: the figure, then each side's runs and medians, current first; with no figure, the runs alone and, with
    enough of them, that the slope is not positive; with no threshold speed, that."""
    head = "easy runs HR at pace"
    if reading is None:
        return f"{head} none: no threshold pace"
    now, before = reading.current, reading.reference
    sides = f"{CURRENT_DAYS}d ({now.runs}) vs {REFERENCE_DAYS}d before ({before.runs})"
    if reading.bpm is None:
        flat = now.runs >= MIN_RUNS and before.runs >= MIN_RUNS
        return f"{head} none{' (slope not positive)' if flat else ''}, {sides}"
    bpm = round(reading.bpm)
    return (f"{head} {f'{bpm:+d}' if bpm else '0'} bpm, {sides}; "
            f"RPE/feel {_figure(now.rpe)}/{_figure(now.feel)} vs {_figure(before.rpe)}/{_figure(before.feel)}; "
            f"pace {now.ratio:.2f} vs {before.ratio:.2f}; {now.minutes:.0f} vs {before.minutes:.0f} min")
