"""Derived series the overview's tables share, computed once from the collected rows.

The load curve is the product's own (``compute_load_curve``: all sports, PMC
42/7-day EMAs, the curve ``training_load`` and the ``fitness`` table draw), run once
over the athlete's whole history: every ``load``, ``ctl``, ``atl`` and ``tsb`` column
reads it, and every ``fx_`` column the fixed yardstick's (``fixed_load``; WORKLOG
D228). Period roll-ups (week, month, year) sum the same per-activity fields, so a
week row and the month that contains it agree.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict

from traen.analytics.duration_curve import RUN_MAX_CREDIBLE_SPEED_MS
from traen.analytics.efficiency import _AEROBIC_IR_WINDOW, speed_beside_hr
from traen.analytics.load import DailyLoadPoint, compute_load_curve
from traen.analytics.monotony import monotony_strain
from traen.analytics.overview.collect import OverviewData
from traen.analytics.overview.fixed_load import FixedLoad, fixed_load, moving_seconds
from traen.analytics.period_volume import SportVolume, add_activity
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES, athlete_flagged
from traen.schemas.conditions import INDOOR_RIDE_TYPE_KEYS, INDOOR_RUN_TYPE_KEYS
from traen.schemas.strap_hr import strap_hr_of
from traen.timezone import athlete_day, athlete_zone
from traen.transformers.domain_classifier import RATIO_BASIS_SPEED


class PeriodTotals(BaseModel):
    """Volume, load and markers for one calendar period (week, month or year)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    label: str
    start: dt.date
    end: dt.date
    minutes: dict[str, float]
    indoor_minutes: dict[str, float]
    km: dict[str, float]
    count: dict[str, int]
    sport_load: dict[str, float]
    load: float
    #: The same sessions on the fixed yardstick (``fixed_load``), by sport and in total,
    #: and how much of that total is on the yardstick (re-scored, or a swim's flat rate).
    fixed_sport_load: dict[str, float]
    fixed_load: float
    on_yardstick_load: float
    fixed_end: DailyLoadPoint | None
    fixed_peak: float | None
    elevation_m: float
    active_days: int
    end_point: DailyLoadPoint | None
    ctl_peak: float | None
    #: Monotony and strain of the stored daily loads, the ones ``training_load`` gives (E-S136).
    monotony: float | None
    strain: float | None
    best_20min_w: int | None
    best_5min_w: int | None
    #: The fastest 3 km inside any outdoor run (no treadmill, no artefact), in seconds.
    best_run_3k_s: float | None
    vo2max: dict[str, float]
    #: Aerobic-band efficiency (``aerobic_ef``): key = "bike_out", "bike_in" or "run",
    #: value = (median, number of sessions).
    ef: dict[str, tuple[float, int]]
    longest_min: dict[str, float]

    @property
    def total_minutes(self) -> float:
        return sum(self.minutes.values())

    @property
    def total_count(self) -> int:
        return sum(self.count.values())


class Prepared(BaseModel):
    """The derived series, keyed the way the composers read them."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    day_of: dict[Any, dt.date]
    by_day: dict[dt.date, list[Any]]
    curve: dict[dt.date, DailyLoadPoint]
    fixed: FixedLoad
    first_day: dt.date | None
    last_day: dt.date | None
    #: Each day's wellness, metric -> value (``OverviewData.wellness``): final values only,
    #: so every mean and table reads it.
    wellness_by_day: dict[dt.date, dict[str, float]]


def sport_of(activity: Any) -> str:
    return activity.sport_type.value


#: The source's activity types, shortened for the session tables.
_KIND = {
    "virtual_ride": "virtual", "indoor_cycling": "indoor", "road_biking": "road", "cycling": "outdoor",
    "gravel_cycling": "gravel", "mountain_biking": "mtb",
    "running": "outdoor", "treadmill_running": "treadmill", "track_running": "track", "trail_running": "trail",
    "lap_swimming": "pool", "open_water_swimming": "open water", "swimming": "swim",
}

#: Indoor kinds: no wind, no terrain — what a ride's or run's numbers are compared on. The
#: one indoor table the transform's ``conditions`` reads too (``traen.schemas.conditions``).
INDOOR_TYPES = INDOOR_RIDE_TYPE_KEYS | INDOOR_RUN_TYPE_KEYS


def indoor_run(data: OverviewData, activity: Any) -> bool:
    """A run indoors — treadmill, indoor or virtual — whose speed the watch or a foot pod
    estimates. Only ``treadmill_running`` used to count, so an ``indoor_running`` run's
    estimated speed entered the run EF and the best 3 km as outdoor (BH-39)."""
    return data.source_types.get(activity.raw_activity_id) in INDOOR_RUN_TYPE_KEYS


def kind_of(data: OverviewData, activity: Any) -> str | None:
    """Where a session's numbers came from, in one word: the source's activity type
    (virtual, road, treadmill, pool, open water …), ``typed-in`` for an entry the
    athlete typed into the source app (a duration and a distance, no recording),
    ``hand-logged`` for one logged on the dashboard, or ``imported`` for one imported
    from the athlete's own pre-device log (a duration, and a distance where one was logged)."""
    raw_id = activity.raw_activity_id
    if raw_id in data.imported_raw_ids:
        return "imported"
    if raw_id in data.manual_raw_ids:
        return "hand-logged"
    if raw_id in data.source_manual_ids:
        return "typed-in"
    type_key = data.source_types.get(raw_id)
    if type_key is None:
        return None
    return _KIND.get(type_key, type_key)


def imported_note(data: OverviewData, prep: Prepared) -> str | None:
    """The sessions imported from the athlete's own log, as a reader must weigh them —
    None when there are none."""
    imported = [a for a in data.activities if a.raw_activity_id in data.imported_raw_ids]
    days = sorted(prep.day_of[a.id] for a in imported)
    if not days:
        return None
    years = str(days[0].year) if days[0].year == days[-1].year else f"{days[0].year}-{days[-1].year}"
    count = f"{len(days)} sessions" if len(days) != 1 else "1 session"
    # An imported row's distance is optional (``ManualActivityLog.distance_km``): say how many have one.
    with_distance = sum(1 for a in imported if a.distance_km)
    if with_distance == len(imported):
        typed, source = "a duration and a distance each", "a typed duration and distance"
    else:
        typed, source = f"a duration each, a distance for {with_distance} of them", "what was typed"
    return (f"{count} from {years} {'are' if len(days) != 1 else 'is'} imported from the athlete's own pre-device "
            f"log: {typed}, no HR, power or streams — their load, and the CTL built on it, is an estimate from "
            f"{source}.")


#: A session the athlete titled as a test ("FTP Test", "Cooper test", "CSS test") —
#: not a workout that merely names its target ("8 x 4 min @FTP").
TEST_TITLE = re.compile(r"\btest\b|\bcooper\b", re.IGNORECASE)


def quarter_of(day: dt.date) -> str:
    return f"{day.year}-Q{(day.month - 1) // 3 + 1}"


def prepare(data: OverviewData) -> Prepared:
    zone = athlete_zone()
    day_of = {a.id: athlete_day(a.started_at, zone) for a in data.activities}
    by_day: dict[dt.date, list[Any]] = defaultdict(list)
    for a in data.activities:
        by_day[day_of[a.id]].append(a)
    first_day = min(day_of.values()) if day_of else None
    last_day = max(day_of.values()) if day_of else None

    curve: dict[dt.date, DailyLoadPoint] = {}
    if first_day is not None:
        span = (data.today - first_day).days + 1
        if span > 0:
            for point in compute_load_curve(data.activities, data.today, lookback_days=span):
                curve[point.date] = point

    wellness_by_day: dict[dt.date, dict[str, float]] = defaultdict(dict)
    for day, metric, value in data.wellness:
        wellness_by_day[day][metric] = value

    return Prepared(
        day_of=day_of,
        by_day=dict(by_day),
        curve=curve,
        fixed=fixed_load(data, first_day),
        first_day=first_day,
        last_day=last_day,
        wellness_by_day=dict(wellness_by_day),
    )


#: The aerobic band the efficiency markers read: a ride at 55-75 % of today's FTP
#: (Coggan's endurance zone) and a run at 78-88 % of today's threshold speed (Friel's run-pace
#: Z2, the EF trend's run window ``efficiency._AEROBIC_IR_WINDOW``): a speed/HR ratio rises with
#: speed, about 6 % across Z2 against 12 % down to the easy runs' 0.70 (E-S219), so the narrow
#: band keeps a month's pace mix from moving the median (WORKLOG D235) — every such session, not
#: only the ones the sync classified.
_EF_BIKE_BAND = (0.55, 0.75)
_EF_RUN_BAND = _AEROBIC_IR_WINDOW[RATIO_BASIS_SPEED]
_EF_MIN_MINUTES = {"bike": 30, "run": 20}

#: An average HR below this share of the sport's LTHR during aerobic work is a
#: dropping strap or wrist sensor, not a heart: it would read as a huge EF.
_EF_MIN_HR_OF_LTHR = 0.55
_EF_LTHR_FIELD = {"bike": "lthr_bike", "run": "lthr_run"}


def has_hr(a: Any) -> bool:
    """Whether a session holds a heart rate: an average, or the minutes of a run its chest strap measured in part."""
    strap = strap_hr_of(a.strap_hr)
    return bool(a.avg_hr) or (strap is not None and strap.measured_s > 0)


def aerobic_ef(data: OverviewData, prep: Prepared, a: Any) -> tuple[str, float] | None:
    """EF of a session in the fixed aerobic band: NP (or avg power) / avg HR for a ride,
    speed in m/min / avg HR for an outdoor run; None outside the band, without HR, or
    with an average HR too low to be a heart rate."""
    sport = sport_of(a)
    if athlete_flagged(a.anomalies):  # a recording flagged as a glitch measures no efficiency (WP34)
        return None
    if not a.avg_hr or (a.duration_minutes or 0) < _EF_MIN_MINUTES.get(sport, 10_000):
        return None
    lthr = data.load_anchors.get(_EF_LTHR_FIELD.get(sport, ""))
    if lthr is not None and a.avg_hr < _EF_MIN_HR_OF_LTHR * lthr.value:
        return None
    yard = prep.fixed.yardstick
    if sport == "bike" and yard.ftp_w:
        power = a.weighted_power or a.avg_power
        if power and _EF_BIKE_BAND[0] <= power / yard.ftp_w <= _EF_BIKE_BAND[1]:
            return "bike", power / a.avg_hr
    if sport == "run" and yard.threshold_speed and a.distance_km:
        if indoor_run(data, a):
            return None
        seconds = moving_seconds(a)
        if seconds:
            speed = a.distance_km * 1000.0 / seconds
            if _EF_RUN_BAND[0] <= speed / yard.threshold_speed <= _EF_RUN_BAND[1]:
                return "run", speed_beside_hr(a, speed) * 60.0 / a.avg_hr
    return None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def period_totals(
    data: OverviewData,
    prep: Prepared,
    *,
    label: str,
    start: dt.date,
    end: dt.date,
    with_monotony: bool = False,
) -> PeriodTotals:
    """Roll up every activity whose athlete-local day falls in ``start``..``end``."""
    observed_end = min(end, data.today)
    # Minutes, distance, sessions and stored load by sport: the sums the Stats Years cards share
    # (``period_volume``).
    volume: dict[str, SportVolume] = {}
    indoor_minutes: dict[str, float] = defaultdict(float)
    fixed_sport_load: dict[str, float] = defaultdict(float)
    longest: dict[str, float] = defaultdict(float)
    load = 0.0
    on_yardstick = 0.0
    elevation = 0.0
    active_days = 0
    best20: int | None = None
    best5: int | None = None
    best3k: float | None = None
    vo2: dict[str, tuple[dt.datetime, float]] = {}
    ef_values: dict[str, list[float]] = defaultdict(list)
    daily_loads: list[float] = []
    for day in days_between(start, observed_end):
        day_load = 0.0
        acts = prep.by_day.get(day, [])
        if acts:
            active_days += 1
        for a in acts:
            sport = sport_of(a)
            indoor = data.source_types.get(a.raw_activity_id) in INDOOR_TYPES
            add_activity(volume, sport, a)
            if indoor:
                indoor_minutes[sport] += a.duration_minutes or 0
            fixed = prep.fixed.load_of.get(a.id, 0.0)
            fixed_sport_load[sport] += fixed
            if a.id in prep.fixed.on_yardstick:
                on_yardstick += fixed
            longest[sport] = max(longest[sport], float(a.duration_minutes or 0))
            load += a.load_score or 0.0
            day_load += a.load_score or 0.0
            elevation += a.elevation_gain_m or 0.0
            # A recording flagged as a glitch sets no best and no VO2max reading (WP34); its volume and
            # load above still count.
            flagged = athlete_flagged(a.anomalies)
            if sport == "bike" and not flagged:
                if a.peak_power_20min and (best20 is None or a.peak_power_20min > best20):
                    best20 = a.peak_power_20min
                if a.peak_power_5min and (best5 is None or a.peak_power_5min > best5):
                    best5 = a.peak_power_5min
            if sport == "run" and credible_run(data, a):
                three = (data.run_peaks.get(a.id) or {}).get(3000.0)
                if three and (best3k is None or three < best3k):
                    best3k = three
            if a.vo2max and sport in ("run", "bike") and not flagged:
                if sport not in vo2 or a.started_at >= vo2[sport][0]:
                    vo2[sport] = (a.started_at, float(a.vo2max))
            ef = aerobic_ef(data, prep, a)
            if ef is not None:
                key = ef[0] if ef[0] == "run" else ("bike_in" if indoor else "bike_out")
                ef_values[key].append(ef[1])
        daily_loads.append(day_load)

    days = list(days_between(start, observed_end))
    points = [prep.curve[d] for d in days if d in prep.curve]
    fixed_points = [prep.fixed.curve[d] for d in days if d in prep.fixed.curve]
    ctl_values = [p.ctl for p in points if p.ctl is not None]
    fixed_ctl = [p.ctl for p in fixed_points if p.ctl is not None]
    monotony, strain = monotony_strain(daily_loads) if with_monotony else (None, None)

    return PeriodTotals(
        label=label,
        start=start,
        end=end,
        minutes={sport: v.minutes for sport, v in volume.items()},
        indoor_minutes=dict(indoor_minutes),
        km={sport: v.km for sport, v in volume.items()},
        count={sport: v.count for sport, v in volume.items()},
        sport_load={sport: v.load for sport, v in volume.items()},
        load=load,
        fixed_sport_load=dict(fixed_sport_load),
        fixed_load=sum(fixed_sport_load.values()),
        on_yardstick_load=on_yardstick,
        fixed_end=fixed_points[-1] if fixed_points else None,
        fixed_peak=max(fixed_ctl) if fixed_ctl else None,
        elevation_m=elevation,
        active_days=active_days,
        end_point=points[-1] if points else None,
        ctl_peak=max(ctl_values) if ctl_values else None,
        monotony=monotony,
        strain=strain,
        best_20min_w=best20,
        best_5min_w=best5,
        best_run_3k_s=best3k,
        vo2max={sport: value for sport, (_, value) in vo2.items()},
        ef={key: (_median(values) or 0.0, len(values)) for key, values in ef_values.items()},
        longest_min=dict(longest),
    )


def flagged_keys(data: OverviewData, prep: Prepared, *, since: dt.date | None = None,
                 sports: tuple[str, ...] | None = None) -> list[str]:
    """The ``activity_key`` of every recording flagged as a glitch (``athlete_flagged``, WP34) on or after
    ``since``, of ``sports`` when given, oldest first: what a section names when it says it left them out."""
    return [
        data.activity_keys.get(a.raw_activity_id, str(a.id)) for a in data.activities
        if athlete_flagged(a.anomalies) and (since is None or prep.day_of[a.id] >= since)
        and (sports is None or sport_of(a) in sports)
    ]


def speed_artefact(a: Any) -> bool:
    """A run whose speed stream sets no best, as the duration curve rules (``duration_curve._efforts``):
    a GPS spike past ``RUN_MAX_CREDIBLE_SPEED_MS``, or a blocking anomaly, a glitch flag among them."""
    if (a.max_speed_ms or 0.0) > RUN_MAX_CREDIBLE_SPEED_MS:
        return True
    anomalies = a.anomalies if isinstance(a.anomalies, list) else []
    return any(str(item) in BLOCKING_ANOMALIES for item in anomalies)


def credible_run(data: OverviewData, a: Any) -> bool:
    """An outdoor run whose speed stream the duration curve would trust: not an indoor
    run (the watch or a foot pod estimates that speed), no GPS spike, no flagged artefact."""
    return not indoor_run(data, a) and not speed_artefact(a)


def days_between(start: dt.date, end: dt.date) -> Iterable[dt.date]:
    day = start
    while day <= end:
        yield day
        day += dt.timedelta(days=1)


def month_start(day: dt.date) -> dt.date:
    return day.replace(day=1)


def next_month(day: dt.date) -> dt.date:
    return (day.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def recent_months(today: dt.date, n: int) -> list[tuple[dt.date, dt.date]]:
    """The last ``n`` calendar months, oldest first, the current one included."""
    starts = [month_start(today)]
    while len(starts) < n:
        starts.append(month_start(starts[-1] - dt.timedelta(days=1)))
    return [(s, next_month(s) - dt.timedelta(days=1)) for s in reversed(starts)]


def recent_weeks(today: dt.date, n: int) -> list[tuple[dt.date, dt.date]]:
    """The last ``n`` ISO weeks (Mon..Sun), oldest first, the current one included."""
    monday = today - dt.timedelta(days=today.weekday())
    return [
        (monday - dt.timedelta(weeks=i), monday - dt.timedelta(weeks=i) + dt.timedelta(days=6))
        for i in reversed(range(n))
    ]
