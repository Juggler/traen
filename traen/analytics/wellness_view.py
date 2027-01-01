"""Wellness timeline with on-read baseline computation.

Synchronous reads over a SQLAlchemy Session, scoped to one athlete by row-level
security (no `athlete_id` filter here: tenancy is implicit); the athlete's today is
`traen.timezone.athlete_today()`. Baselines are computed on read (pure
`compute_one_baseline`): no baseline rows are written or read.

Math: robust stats (median + 1.4826*MAD). HRV uses ln-space stats; median
back-transformed to ms for display, MAD stays in ln-space. Every z divides by that
spread or the metric's floor, whichever is larger (``SPREAD_FLOORS``).

**Each reading is scored against the 28 nights before it** (WORKLOG D234): a night against its
chronic band, the 28 nights to the one before it (D-28..D-1), and a 7-day mean against the 28
nights before its seven (D-34..D-7, :data:`ROLLING_7D_REFERENCE_OFFSET`), as the HRV trend's
always was. Against the chronic band, which holds six of its seven nights, a week's shift read
about three quarters of its size (E-S217). A served median says which reference it is
(``chronic_median``, ``rolling_7d_ref_median``).

**A recorded illness leaves the 28-day references** (WORKLOG D221), when the caller hands its
days in (``ill_days``: each ill day with its illness's id, ``traen.plan.items_read.ill_days``):
the chronic band of every metric, the 7-day mean's reference and the HRV trend's reference skip
the days inside a recorded illness and reach back, at most :data:`ILL_REACH_DAYS`, for 28 days
outside one; the days skipped from the chronic band are counted as an ``ill`` gap
(``gap_counts``, ``reference_ill_nights``). Each night's own reading, the 7-day mean, the acute
band and the HRV trend's 7 nights keep them. A heuristic, named as
one: the wearable studies compare an illness against a pre-illness baseline, and the changes start
before the reported onset and outlast the symptoms (E-S200), so leaving the reported days out keeps
an ill week from shifting and widening the reference a lingering low is read against; it is not a
validated rule. The illness days are an input, never read here: this module stays a reader of the
measured rows (the overview package imports it), and a caller on the read-only role, which cannot
read the plan store, leaves them out.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Collection, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.hrv_noise import noise_95_range_ms
from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
from traen.timezone import athlete_today

# ---------------------------------------------------------------------------
# Metrics exposed by this view
# ---------------------------------------------------------------------------

#: The three overnight readings the athlete's state is read from (WORKLOG D234): the overnight
#: HRV, resting HR and sleep duration, the week flags' metrics (:data:`METRIC_CFG`) and what
#: ``session_context``'s mornings serve. Garmin's composites are not among them: its sleep score
#: folds in HRV-derived recovery and is unvalidated (E-S216), and stress and Body Battery are
#: computed from the same heart-rate and HRV signal as the cardiac readings.
OVERNIGHT_METRICS: tuple[WellnessMetric, ...] = (
    WellnessMetric.OVERNIGHT_HRV,
    WellnessMetric.RESTING_HR,
    WellnessMetric.SLEEP_DURATION,
)

#: The ``wellness`` tool's read when it names no metric: the overnight readings and the weigh-ins.
#: Every other metric the sync stores is served when named (WORKLOG D234): sleep score and
#: efficiency, stress, Body Battery, endurance score, and Garmin's own weekly HRV average
#: (``hrv_7day_avg``), the figure the athlete sees on the watch, context and not the signal (the
#: HRV read is ``hrv_trend``, the 7-day ln-HRV against the athlete's reference), which never flags
#: and has no ``METRIC_CFG`` entry. The default was every metric before, and before that nine
#: without weight, so a default read found no weigh-in on file (bug hunt BH-34). A scale is sparse,
#: a weigh-in or two a week, so weight's band mostly stays ``unavailable`` and a weigh-in is a value.
DEFAULT_METRICS: tuple[WellnessMetric, ...] = (*OVERNIGHT_METRICS, WellnessMetric.WEIGHT)

#: Each metric's name with its unit, wherever a value travels without one: the summary
#: table and its flags, and the ``summary`` block. Sleep is in minutes and its efficiency a
#: 0-1 ratio, where the dashboard shows hours and a percentage (bug hunt BH-92). The scores
#: carry no unit of their own.
COLUMN_NAMES: dict[str, str] = {
    "overnight_hrv": "overnight_hrv_ms",
    "hrv_7day_avg": "hrv_7day_avg_ms",
    "resting_hr": "resting_hr_bpm",
    "sleep_duration": "sleep_duration_min",
    "sleep_efficiency": "sleep_efficiency_ratio",
    "sleep_score": "sleep_score",
    "stress_score": "stress_score",
    "body_battery_high": "body_battery_high",
    "body_battery_low": "body_battery_low",
    "weight": "weight_kg",
    "endurance_score": "endurance_score",
}

#: The decimals a served figure of a metric keeps where the view rounds one: its rolling means
#: (one by default), its medians (two) and its window summary (one). The 0-1 sleep efficiency
#: keeps three everywhere: at one decimal a week between 0.95 and 0.98 read as a 7-day mean of
#: 1.0 and its window as mean 1.0, stddev 0.0. The z-scores keep three for every metric.
_RATIO_DECIMALS: dict[str, int] = {WellnessMetric.SLEEP_EFFICIENCY.value: 3}


def _rounded(metric: str, value: float | None, decimals: int) -> float | None:
    """``value`` to ``decimals`` places, or to the metric's own (``_RATIO_DECIMALS``) when more."""
    if value is None:
        return None
    return round(value, max(decimals, _RATIO_DECIMALS.get(metric, 0)))


#: Garmin's WHOLE-DAY aggregates. Stress and Body Battery low are computed over the
#: athlete's whole calendar day, so a value keyed to a day covers that day's sessions and
#: its evening, and the athlete's today holds only the day so far. The day still running is
#: not scored (:func:`is_partial_day`): today's figure is served as the day so far, with no z
#: and no flag. A morning's stress is mostly sleep, and its Body Battery low the lowest point
#: yet; against complete days they read as an extreme every morning (bug hunt BH-35). Neither
#: is an overnight reading (:data:`OVERNIGHT_METRICS`); both are served when named.
DAY_AGGREGATE_METRICS: frozenset[WellnessMetric] = frozenset({
    WellnessMetric.STRESS_SCORE,
    WellnessMetric.BODY_BATTERY_LOW,
})


def is_partial_day(metric: str, day: date, today: date) -> bool:
    """True for a whole-day aggregate (:data:`DAY_AGGREGATE_METRICS`) keyed to the athlete's
    ``today``: the day so far, which no read scores until the day has ended. The night
    keyed to today is final and is not partial."""
    return day == today and WellnessMetric(metric) in DAY_AGGREGATE_METRICS


# ---------------------------------------------------------------------------
# Baseline math
# ---------------------------------------------------------------------------

MAD_TO_SIGMA = 1.4826  # Scale factor: MAD → comparable to SD for normal distribution.
ROLLING_3D_DAYS = 3
ROLLING_7D_DAYS = 7
# A 7-day mean is scored against its reference only on this many observed days, the
# HRV trend's own floor (HRV_TREND_MIN_SAMPLES): a "persistent" reading needs most of a week.
ROLLING_7D_MIN_SAMPLES = 5
#: The nights between a 7-day mean's night and the end of the reference it is scored against: the
#: mean's other six. The reference is the chronic window's 28 nights before the seven (D-34..D-7,
#: with a recorded illness its reach from D-7), as the HRV trend's always was: scored against
#: D-28..D-1, which holds six of its seven nights, a +1 SD week read z 0.76 instead of 1.03 and MILD
#: on 26 % of draws instead of 52 % (E-S217; WORKLOG D234). The one-night z keeps D-28..D-1.
ROLLING_7D_REFERENCE_OFFSET = ROLLING_7D_DAYS - 1

# Ladder thresholds: the chronic window's observed days each baseline status needs.
LADDER_PROVISIONAL_MIN_N = 14
LADDER_ESTABLISHED_MIN_N = 21
LADDER_STRONG_MIN_N = 26


class BaselineStatus(str):
    """A baseline's status: its rung by the observed days its chronic window holds, or why it
    has none. A band with no spread is no status of its own: it is scored against its floor
    (``SPREAD_FLOORS``)."""

    UNAVAILABLE = "unavailable"
    PROVISIONAL = "provisional"
    ESTABLISHED = "established"
    STRONG = "strong"
    NO_OBSERVATION = "no_observation"
    #: A whole-day aggregate on the athlete's today (:func:`is_partial_day`): its value is
    #: the day so far, served beside the band and never scored against it. Like
    #: ``no_observation`` it wins over the ladder.
    PARTIAL_DAY = "partial_day"


class DeviationLevel(str):
    """Direction-aware deviation labels (matches app DeviationLevel)."""

    NORMAL = "normal"
    LOW_MILD = "low_mild"
    LOW_STRONG = "low_strong"
    LOW_EXTREME = "low_extreme"
    HIGH_MILD = "high_mild"
    HIGH_STRONG = "high_strong"
    HIGH_EXTREME = "high_extreme"


#: The narrowest spread each metric's band may have, in the space the metric is scored in
#: (ln ms for the overnight HRV). Every z in this module divides by ``max(1.4826 x MAD,
#: floor)`` (:func:`_spread`): a day's against its acute and chronic band, the 7-day mean's
#: persistence z, and the HRV trend's delta against its reference. Every band and flag is read
#: off those z, so every reader of them (``wellness``, ``week_review``'s flags,
#: ``session_context``, the headroom gate) takes the floor from here.
#:
#: Why (the toolkit evaluation's item 8, 2026-10-17): a metric that sits on one value most days
#: has a MAD near zero (Body Battery at its 100 cap on a rested athlete's mornings, sleep
#: efficiency near 1.0, a resting HR on the same whole beat), and against it an ordinary dip
#: read as an extreme: Body Battery high 82 at z -23.6, sleep efficiency 0.94 at z -3.2. A MAD
#: of exactly zero was refused (``insufficient_variability``), which left that band blind.
#:
#: Each floor rests on the metric's resolution and its ordinary day-to-day variation, from the
#: m007 research's measurement-noise table, which cites the monitoring literature
#: (``b5ff3d60:wiki/milestones/m007-scenario-simulation/description/research/load-response-signals.md``
#: §3), and for Garmin's own scores, which no study measures, from that research's generic
#: athlete (``GENERIC`` in ``b5ff3d60:scripts/eval/wellness_flag_noise.py``). Two kinds:
#:
#: - **the persistent channels** (the HRV trend and ``PERSISTENT_CHANNELS``, the headroom gate's
#:   veto): a backstop below an ordinary athlete's own spread, met only by a band collapsed to its
#:   resolution, so the gate reads every athlete on their own band;
#: - **context**, never a channel: about the reading's ordinary day-to-day variation, so an
#:   ordinary day reads as ordinary however narrowly the month's bulk sits.
SPREAD_FLOORS: dict[WellnessMetric, float] = {
    # Channel, ln ms. Whole milliseconds: at 20 ms one step is 0.05 ln. Nightly ln rMSSD varies
    # by an SD of 0.15-0.20 (Bellenger 2022's weekly CV of 4-7 % of ln rMSSD; Plews 2014).
    WellnessMetric.OVERNIGHT_HRV: 0.05,
    # Context, ms. Garmin's mean of seven nights: a 7-day rolling mean of rMSSD varies by a CV
    # of about 7 % (the research's §3), 4 ms at 60 ms; whole milliseconds.
    WellnessMetric.HRV_7DAY_AVG: 2.0,
    # Channel, bpm. Whole beats: the spread a one-beat MAD gives, below which the band is the
    # rounding. A whole-beat reading's MAD is 0, half a beat, a beat and so on; the first two
    # are the rounding's (a resting HR on one beat, a median between two beats), and so is
    # such a band's median: against a floor of one beat (1.0), a week within a beat of the
    # athlete's own level still read as a rise (the TK-C review,
    # ``b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md``). Nightly SD
    # 2-3.5 bpm (Buchheit 2014; Bellenger 2022), so a band whose MAD is a beat or more never
    # meets it.
    WellnessMetric.RESTING_HR: MAD_TO_SIGMA * 1.0,
    # Channel, minutes, to the second. Night-to-night SD 45-75 min on actigraphy (the
    # research's §3, after Hausswirth 2014).
    WellnessMetric.SLEEP_DURATION: 20.0,
    # Context, a 0-1 ratio: sleep over the window Garmin detects, near its 1.0 ceiling. 0.03 is
    # about 15 minutes awake in an 8-hour night. Overreaching moved the weekly mean by 1.6 ± 0.7
    # points over three weeks (Hausswirth 2014); one night moves more.
    WellnessMetric.SLEEP_EFFICIENCY: 0.03,
    # Context, whole points (0-100), no channel since WORKLOG D234 (E-S216); its floor stays the
    # backstop it had as one, below the generic athlete's day-to-day SD of 7.
    WellnessMetric.SLEEP_SCORE: 3.0,
    # Context, whole points (0-100). Generic day-to-day SD 5.
    WellnessMetric.STRESS_SCORE: 5.0,
    # Context, whole points (5-100). A rested athlete's morning sits at the 100 cap, so the
    # month's MAD is the cap's; the morning charge's own day-to-day SD before the cap is 9
    # (generic). A tenth of the scale reads an 18-point dip from a full charge as strong, not
    # extreme.
    WellnessMetric.BODY_BATTERY_HIGH: 10.0,
    # Context, whole points (5-100): the day's low. Generic day-to-day SD 7.
    WellnessMetric.BODY_BATTERY_LOW: 7.0,
    # Context, kg. A first-morning weigh-in moves by about half a kilo with water and gut
    # content (0.51 ± 0.20 kg daily variation in active men, E-S85), while a 2 % overnight
    # change, the size of a dehydration, still reads extreme.
    WellnessMetric.WEIGHT: 0.5,
    # Context, whole points in the thousands: Garmin's slow fitness score moves by a few to a
    # few tens of points a day (product judgement; no study in the research).
    WellnessMetric.ENDURANCE_SCORE: 50.0,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class _MetricCfg:
    """One metric's band (its transform, windows and deviation ladder) and the floor its
    spread never goes below (:attr:`min_spread`)."""

    metric: WellnessMetric
    transform: Literal["none", "ln"] = "none"
    acute_window_days: int = 7
    chronic_window_days: int = 28
    acute_min_samples: int = 5
    chronic_min_samples: int = 14
    threshold_mild: float = 1.0
    threshold_strong: float = 1.5
    threshold_extreme: float = 2.0

    def __post_init__(self) -> None:
        floor = SPREAD_FLOORS[self.metric]  # every band names its floor: a metric without one fails at import
        if not (floor > 0 and math.isfinite(floor)):
            raise ValueError(f"{self.metric.value}: a spread floor must be positive and finite, not {floor}")

    @property
    def min_spread(self) -> float:
        """The metric's floor (``SPREAD_FLOORS``), in the space its band is computed in."""
        return SPREAD_FLOORS[self.metric]


#: Every metric's band: the eleven the ``wellness`` tool serves, each with its floor.
BAND_CFG: dict[str, _MetricCfg] = {
    metric.value: _MetricCfg(metric=metric, transform="ln" if metric is WellnessMetric.OVERNIGHT_HRV else "none")
    for metric in WellnessMetric
}

#: The metrics the week summary reads (``week.week_wellness``), on the same bands as
#: every other read: the overnight readings (:data:`OVERNIGHT_METRICS`), the overnight HRV by its
#: trend and the others by their 7-day mean (:data:`PERSISTENT_CHANNELS`). No single night flags:
#: one Garmin night's HRV error is about half the athlete's own night-to-night spread (E-S218).
METRIC_CFG: dict[str, _MetricCfg] = {metric.value: BAND_CFG[metric.value] for metric in OVERNIGHT_METRICS}

#: The wellness channels whose 7-day mean is read against its reference (the week summary's
#: ``7d_mean`` flags and the ``wellness`` summary's flags), each with its channel and the direction
#: that reads as adverse. Besides HRV's own 7-day trend these are resting HR and sleep, by its
#: duration. HRV and resting HR are one overnight recording (r -0.72 on the athlete's nights;
#: E-S183), so they are two channels of one source, and sleep duration a second source. Garmin's
#: sleep score is no channel: it folds in HRV-derived recovery and is unvalidated (E-S216). The
#: watch's stress and Body Battery numbers are computed from the same heart-rate and HRV signal as
#: the cardiac channels, so they are never a channel either. The headroom gate reads each channel's
#: adverse direction from here (``execution_flags.persistent_channel``), and Today's Overnight panel
#: its one-night line's (``traen.pages.dashboard.readiness``).
PERSISTENT_CHANNELS: dict[str, tuple[str, Literal["high", "low"]]] = {
    "resting_hr": ("resting_hr", "high"),
    "sleep_duration": ("sleep", "low"),
}

# HRV trend policy. The 7-day ln-HRV trend and individual reference-band
# approach follows the monitoring literature; the robust MAD substitution and
# persistence gates are deliberately named as product policy, not physiology.
HRV_TREND_DAYS = 7
HRV_TREND_MIN_SAMPLES = 5
HRV_REFERENCE_DAYS = 28
HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES = 14
HRV_REFERENCE_COACHING_MIN_SAMPLES = 21
#: A ±0.5 robust-sigma band, the HRV-guided trials' multiple (E-S252): a 7-day mean against its reference
#: ± 0.5 × the athlete's day-to-day spread, a multiple not derived from outcomes. Noise alone puts an
#: unchanged athlete's 7-day mean outside it on about 0.29 of days at 7 and 28 nights (E-S253).
HRV_REFERENCE_BAND_SIGMA = 0.5
HRV_CONCERN_STREAK_DAYS = 3
HRV_ALARM_STREAK_DAYS = 5
HRV_ALARM_SIGMA = 2.0
#: The ``wellness`` summary's ``hrv_method``: how ``hrv_trend`` is computed and what its ``noise_95_ms`` is
#: (``traen.analytics.hrv_noise``, WORKLOG D281): its centre, its coverage and the direction correlated nights
#: move it, and how often a true 0.5-sigma week shift still lands inside it at 7 and 28 nights (E-S253), and no
#: rule on what it may change. A result states facts, and the rule it once ended with ("HRV alone never changes
#: training") contradicted E-S223 and E-S183.
HRV_METHOD = (
    "7d mean ln(HRV) vs non-overlapping prior 28d robust reference; streaks cap at 5d; "
    "noise_95_ms: range around reference_median_ms holding 95% of unchanged 7d means for independent nights "
    "(fewer if correlated); 83% of true 0.5-sigma week shifts land inside"
)
# Earliest data needed to prove the five-day persistence gate at the start of
# a requested window: 28 reference + 7 trend + 4 prior endpoints - one shared day.
HRV_CONTEXT_DAYS = HRV_REFERENCE_DAYS + HRV_TREND_DAYS + HRV_ALARM_STREAK_DAYS - 2
#: How far back a 28-day reference (a metric's chronic band, the 7-day mean's and the HRV trend's
#: reference) reaches from its last night for 28 days outside a recorded illness: twice its window. A
#: reference whose reach holds fewer keeps what it found, its status read off its observed days as always.
ILL_REACH_DAYS = 56
#: :data:`HRV_CONTEXT_DAYS` when the HRV reference may reach :data:`ILL_REACH_DAYS` back.
HRV_ILL_CONTEXT_DAYS = ILL_REACH_DAYS + HRV_TREND_DAYS + HRV_ALARM_STREAK_DAYS - 2
#: The gap a day inside a recorded illness is counted as in a reference it was left out of.
ILL_GAP = "ill"


def context_days(metrics: list[str], *, ill: bool) -> int:
    """The days before a window's first day its baselines read: the 7-day mean's reference, the
    chronic window (or, with a recorded illness, its reach) before the mean's seven nights
    (:data:`ROLLING_7D_REFERENCE_OFFSET`), and for the overnight HRV the trend's context."""
    chronic = ILL_REACH_DAYS if ill else max(BAND_CFG[m].chronic_window_days for m in metrics)
    chronic += ROLLING_7D_REFERENCE_OFFSET
    if WellnessMetric.OVERNIGHT_HRV.value in metrics:
        return max(chronic, HRV_ILL_CONTEXT_DAYS if ill else HRV_CONTEXT_DAYS)
    return chronic

HrvBand = Literal["low_outside", "typical", "high_outside"]
HrvTrendState = Literal[
    "insufficient_data",
    "provisional",
    "typical",
    "watch_low",
    "watch_high",
    "concern_candidate",
    "alarm_candidate",
]
HrvAction = Literal["not_actionable", "none", "monitor_only", "corroboration_required"]
#: The trend states that score nothing on their day: too few nights for a 7-day trend or a reference
#: (``insufficient_data``), or a reference under ``HRV_REFERENCE_COACHING_MIN_SAMPLES`` nights, which
#: never flags (``provisional``). Today names the channel unscored on them
#: (``traen.pages.dashboard.readiness``), and the headroom gate's coverage counts no day of them
#: (``week.week_wellness``).
HRV_UNSCORED_STATES: frozenset[str] = frozenset({"insufficient_data", "provisional"})


@dataclass(frozen=True, slots=True)
class HistoryPoint:
    """One observation in a baseline window. Covers days D-34 .. D-1, the chronic window and the
    7-day mean's reference before it (with a recorded illness, from D-62: :data:`ILL_REACH_DAYS`
    before D-7)."""

    status: str  # WellnessStatus value
    value: float | None
    #: Inside a recorded illness: left out of the chronic band, kept in the acute band and the
    #: rolling means.
    ill: bool = False


@dataclass(slots=True)
class BaselineComputation:
    status: str  # BaselineStatus value
    observed_value: float | None
    acute_median: float | None
    acute_mad_scaled: float | None  # the window's own robust spread, 1.4826 x MAD
    acute_spread: float | None  # what the acute z divides by: that, never below the floor
    acute_n: int
    chronic_median: float | None
    chronic_mad_scaled: float | None
    chronic_spread: float | None  # the one-night z's (the 7-day mean's is rolling_7d_ref_spread)
    chronic_n: int
    z_acute: float | None
    z_chronic: float | None
    deviation_acute: str | None
    deviation_chronic: str | None
    rolling_3d_mean: float | None
    rolling_3d_n: int
    rolling_7d_mean: float | None
    rolling_7d_n: int
    # The 7-day mean's reference: the chronic window's nights before the mean's seven (D-34..D-7,
    # ill nights out; ROLLING_7D_REFERENCE_OFFSET), its median (back-transformed for HRV), its
    # observed nights and the spread its z divides by. None below chronic_min_samples nights.
    rolling_7d_ref_median: float | None = None
    rolling_7d_ref_n: int = 0
    rolling_7d_ref_spread: float | None = None
    # The days inside a recorded illness that reference skipped, reaching back for its 28 outside one.
    rolling_7d_ref_ill_nights: int = 0
    # The 7-day mean's z on that reference — persistence, where `z_chronic` is one night against
    # D-28..D-1. None below ROLLING_7D_MIN_SAMPLES observed days.
    z_rolling_7d: float | None = None
    deviation_rolling_7d: str | None = None
    gap_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _HrvEndpoint:
    """Internal calculation for one eligible endpoint date."""

    date: date
    latest_ms: float
    trend_ln: float | None
    trend_n: int
    reference_median_ln: float | None
    reference_scale_ln: float | None  # the reference's robust spread, never below HRV's floor
    reference_n: int
    delta_scale: float | None
    band: HrvBand | None
    state: HrvTrendState
    reference_ill_nights: int = 0


def _level(z: float, cfg: _MetricCfg) -> str:
    abs_z = abs(z)
    sign = "low" if z < 0 else "high"
    if abs_z < cfg.threshold_mild:
        return DeviationLevel.NORMAL
    if abs_z < cfg.threshold_strong:
        return DeviationLevel.LOW_MILD if sign == "low" else DeviationLevel.HIGH_MILD
    if abs_z < cfg.threshold_extreme:
        return DeviationLevel.LOW_STRONG if sign == "low" else DeviationLevel.HIGH_STRONG
    return DeviationLevel.LOW_EXTREME if sign == "low" else DeviationLevel.HIGH_EXTREME


def _robust_stats(
    observed_values: list[float],
    min_samples: int,
) -> tuple[float | None, float | None, int]:
    """Median + scaled MAD. Returns (median, mad_scaled, n)."""
    n = len(observed_values)
    if n < min_samples:
        return None, None, n
    med = statistics.median(observed_values)
    deviations = [abs(v - med) for v in observed_values]
    mad = statistics.median(deviations)
    mad_scaled = MAD_TO_SIGMA * mad
    return med, mad_scaled, n


def _spread(robust: float | None, floor: float) -> float | None:
    """The spread a band scores against: its robust spread, never below the metric's floor
    (``SPREAD_FLOORS``), so a band with no spread is scored, not refused. None while the window
    holds too few observations for a band."""
    return None if robust is None else max(robust, floor)


def reference_days(end: date, window: int, ill_days: Collection[date]) -> tuple[list[date], int]:
    """The ``window`` days a reference ending on ``end`` holds, oldest first, and how many days
    inside a recorded illness it skipped to find them: without one, the ``window`` days to ``end``;
    with one, the latest ``window`` days outside it within :data:`ILL_REACH_DAYS` (fewer when the
    reach holds fewer). The HRV trend's reference and the resting-HR measure's
    (``plan_measures.print_resting_hr``) are taken here."""
    if not ill_days:
        return [end - timedelta(days=offset) for offset in range(window - 1, -1, -1)], 0
    picked: list[date] = []
    skipped = 0
    for offset in range(ILL_REACH_DAYS):
        if len(picked) == window:
            break
        day = end - timedelta(days=offset)
        if day in ill_days:
            skipped += 1
        else:
            picked.append(day)
    return picked[::-1], skipped


def reference_reach(first: date, metrics: Collection[str], ill_days: Collection[date]) -> date:
    """The oldest day a 28-day reference of a window from ``first`` may read: the oldest day the walk
    (:func:`reference_days`) of its oldest references visits, the 7-day mean's reference of ``first``
    (the 28 nights before its seven, older than its chronic band) and, with the overnight HRV, the
    trend reference of the oldest endpoint its persistence may read (``first`` less
    ``HRV_ALARM_STREAK_DAYS - 1``). A later reference reaches no further back, so an ill day
    from here up to the window is one a reference may have left out: what a tool lists an illness
    by beside those inside the window (``wellness``, ``week_review``)."""
    # The 7-day mean's reference of `first` ends ROLLING_7D_DAYS before it, behind its chronic band.
    walks = [(first - timedelta(days=ROLLING_7D_DAYS), max(BAND_CFG[m].chronic_window_days for m in metrics))]
    if WellnessMetric.OVERNIGHT_HRV.value in metrics:
        walks.append((first - timedelta(days=HRV_ALARM_STREAK_DAYS - 1 + HRV_TREND_DAYS), HRV_REFERENCE_DAYS))
    oldest: list[date] = []
    for end, window in walks:
        picked, _ = reference_days(end, window, ill_days)
        oldest.append(picked[0] if len(picked) == window else end - timedelta(days=ILL_REACH_DAYS - 1))
    return min(oldest)


def _compute_hrv_endpoint(
    values_by_date: Mapping[date, float], endpoint: date, ill_days: Collection[date] = frozenset()
) -> _HrvEndpoint:
    """Compute one 7-day ln-HRV trend against its prior, non-overlapping reference. The trend's
    seven nights keep a recorded illness's nights; the reference leaves them out and reaches back
    for 28 days outside it (:func:`reference_days`, the module docstring)."""
    trend_values = [
        values_by_date[d]
        for offset in range(HRV_TREND_DAYS - 1, -1, -1)
        if (d := endpoint - timedelta(days=offset)) in values_by_date
        and values_by_date[d] > 0
    ]
    reference_end = endpoint - timedelta(days=HRV_TREND_DAYS)
    reference_window, ill_nights = reference_days(reference_end, HRV_REFERENCE_DAYS, ill_days)
    reference_values = [
        values_by_date[d] for d in reference_window if d in values_by_date and values_by_date[d] > 0
    ]
    trend_ln_values = [math.log(value) for value in trend_values]
    reference_ln_values = [math.log(value) for value in reference_values]
    trend_n = len(trend_ln_values)
    reference_n = len(reference_ln_values)
    trend_ln = (
        statistics.fmean(trend_ln_values)
        if trend_n >= HRV_TREND_MIN_SAMPLES
        else None
    )
    reference_median_ln, reference_robust_ln, _ = _robust_stats(
        reference_ln_values,
        HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES,
    )
    reference_scale_ln = _spread(reference_robust_ln, SPREAD_FLOORS[WellnessMetric.OVERNIGHT_HRV])

    if trend_ln is None or reference_median_ln is None or reference_scale_ln is None:
        state: HrvTrendState = "insufficient_data"
        delta_scale = None
        band = None
    else:
        delta_scale = (trend_ln - reference_median_ln) / reference_scale_ln
        if reference_n < HRV_REFERENCE_COACHING_MIN_SAMPLES:
            state = "provisional"
            band = None
        elif delta_scale < -HRV_REFERENCE_BAND_SIGMA:
            state = "watch_low"
            band = "low_outside"
        elif delta_scale > HRV_REFERENCE_BAND_SIGMA:
            state = "watch_high"
            band = "high_outside"
        else:
            state = "typical"
            band = "typical"

    return _HrvEndpoint(
        date=endpoint,
        latest_ms=values_by_date[endpoint],
        trend_ln=trend_ln,
        trend_n=trend_n,
        reference_median_ln=reference_median_ln,
        reference_scale_ln=reference_scale_ln,
        reference_n=reference_n,
        delta_scale=delta_scale,
        band=band,
        state=state,
        reference_ill_nights=ill_nights,
    )


def _rolling_mean(
    history: list[HistoryPoint],
    observed_value: float | None,
    window_days: int,
    *,
    transform: Literal["none", "ln"] = "none",
) -> tuple[float | None, int]:
    """Rolling location over the last calendar window, including today.

    history is chronological, ending at D-1.
    Window = [D - (window_days-1) .. D], i.e. last (window_days-1) history entries
    plus today (observed_value). Non-observed days are skipped.

    Log-transformed metrics are averaged in log space and back-transformed for
    display. For HRV this is the geometric mean of the nightly values, matching
    the ln-HRV space used for longitudinal interpretation.
    """
    tail = history[-(window_days - 1) :] if window_days > 1 else []
    values: list[float] = []
    for p in tail:
        if p.status == WellnessStatus.OBSERVED and p.value is not None:
            values.append(p.value)
    if observed_value is not None:
        values.append(observed_value)
    if transform == "ln":
        values = [math.log(v) for v in values if v > 0]
    if not values:
        return None, 0
    mean = statistics.fmean(values)
    return (math.exp(mean) if transform == "ln" else mean), len(values)


def ladder_status(chronic_n: int) -> str:
    """A reference's rung by the observed nights it holds: the day's status by its chronic band's,
    and the word the dose's ``latest`` adds by the 7-day mean's reference's (``latest_readings``)."""
    if chronic_n >= LADDER_STRONG_MIN_N:
        return BaselineStatus.STRONG
    if chronic_n >= LADDER_ESTABLISHED_MIN_N:
        return BaselineStatus.ESTABLISHED
    if chronic_n >= LADDER_PROVISIONAL_MIN_N:
        return BaselineStatus.PROVISIONAL
    return BaselineStatus.UNAVAILABLE


def _chronic_points(history: list[HistoryPoint], window: int) -> tuple[list[HistoryPoint], int]:
    """The chronic band's points, oldest first, and how many points inside a recorded illness were
    skipped to find them: the latest ``window`` points outside one, within the last
    :data:`ILL_REACH_DAYS` (no illness: the last ``window`` points, as always)."""
    if not any(p.ill for p in history):
        return history[-window:], 0
    picked: list[HistoryPoint] = []
    skipped = 0
    for p in reversed(history[-ILL_REACH_DAYS:]):
        if len(picked) == window:
            break
        if p.ill:
            skipped += 1
        else:
            picked.append(p)
    return picked[::-1], skipped


def compute_one_baseline(
    observed_value: float | None,
    history: list[HistoryPoint],
    cfg: _MetricCfg,
) -> BaselineComputation:
    """Compute one baseline row (pure function, no DB access).

    `history` covers days [D - chronic_window_days - 6, D - 1] chronologically, or with a
    recorded illness [D - ILL_REACH_DAYS - 6, D - 1]: the chronic band, which the night's own z
    reads, is the latest `chronic_window_days` points to D-1 outside the illness
    (:func:`_chronic_points`), its skipped points counted as the ``ill`` gap; the 7-day mean's
    reference is the same walk from D-7, the night before the mean's seven
    (:data:`ROLLING_7D_REFERENCE_OFFSET`), so the mean is never scored against its own nights; the
    acute band and the rolling means read the last days whatever they hold. `observed_value`
    carries day D. A shorter history gives each window what it holds.

    For metrics with cfg.transform == "ln", stats are computed in ln-space and
    the median is back-transformed via exp for display. MAD stays in ln-space.
    Rolling values use the same analysis space and are back-transformed for display.

    Every z (acute, chronic, and the 7-day mean's) divides by its window's robust spread,
    never below ``cfg.min_spread`` (:func:`_spread`): a band with no spread is scored
    against the floor.
    """
    chronic_slice, ill_skipped = _chronic_points(history, cfg.chronic_window_days)
    reference_slice, reference_ill = _chronic_points(history[:-ROLLING_7D_REFERENCE_OFFSET], cfg.chronic_window_days)
    acute_slice = history[-cfg.acute_window_days :]

    # Gap counts over the chronic window, and the days a recorded illness took out of it.
    gap_counts: dict[str, int] = {}
    for p in chronic_slice:
        if p.status == WellnessStatus.OBSERVED:
            continue
        gap_counts[p.status] = gap_counts.get(p.status, 0) + 1
    if ill_skipped:
        gap_counts[ILL_GAP] = ill_skipped

    def stats_input(points: list[HistoryPoint]) -> list[float]:
        """A window's observed values in the space its stats are computed in (ln for HRV)."""
        raw = [p.value for p in points if p.status == WellnessStatus.OBSERVED and p.value is not None]
        return [math.log(v) for v in raw if v > 0] if cfg.transform == "ln" else raw

    def stored(median: float | None) -> float | None:
        """A median as served: back-transformed for HRV (its MAD stays in ln space)."""
        return math.exp(median) if cfg.transform == "ln" and median is not None else median

    chronic_median_stats, chronic_mad, chronic_n = _robust_stats(stats_input(chronic_slice), cfg.chronic_min_samples)
    acute_median_stats, acute_mad, acute_n = _robust_stats(stats_input(acute_slice), cfg.acute_min_samples)
    reference_median_stats, reference_mad, reference_n = _robust_stats(
        stats_input(reference_slice), cfg.chronic_min_samples
    )
    chronic_spread = _spread(chronic_mad, cfg.min_spread)
    acute_spread = _spread(acute_mad, cfg.min_spread)
    reference_spread = _spread(reference_mad, cfg.min_spread)

    # z-scores in the SAME space the stats were computed in.
    if cfg.transform == "ln":
        value_for_stats = math.log(observed_value) if (observed_value is not None and observed_value > 0) else None
    else:
        value_for_stats = observed_value

    def _z_and_level(
        value_in_stats_space: float | None,
        median_in_stats_space: float | None,
        spread: float | None,
    ) -> tuple[float | None, str | None]:
        if value_in_stats_space is None or median_in_stats_space is None or spread is None:
            return None, None
        z = (value_in_stats_space - median_in_stats_space) / spread
        return z, _level(z, cfg)

    z_acute, dev_acute = _z_and_level(value_for_stats, acute_median_stats, acute_spread)
    z_chronic, dev_chronic = _z_and_level(value_for_stats, chronic_median_stats, chronic_spread)

    # Rolling display values use the same analysis space as the baseline.
    r3_mean, r3_n = _rolling_mean(
        history, observed_value, ROLLING_3D_DAYS, transform=cfg.transform
    )
    r7_mean, r7_n = _rolling_mean(
        history, observed_value, ROLLING_7D_DAYS, transform=cfg.transform
    )
    # The 7-day mean is scored against the reference before its seven nights, in the space the
    # reference was computed in.
    z_r7: float | None = None
    dev_r7: str | None = None
    if r7_mean is not None and r7_n >= ROLLING_7D_MIN_SAMPLES:
        r7_for_stats = math.log(r7_mean) if cfg.transform == "ln" else r7_mean
        z_r7, dev_r7 = _z_and_level(r7_for_stats, reference_median_stats, reference_spread)

    # Status: no_observation wins over the ladder.
    status = BaselineStatus.NO_OBSERVATION if observed_value is None else ladder_status(chronic_n)

    return BaselineComputation(
        status=status,
        observed_value=observed_value,
        acute_median=stored(acute_median_stats),
        acute_mad_scaled=acute_mad,
        acute_spread=acute_spread,
        acute_n=acute_n,
        chronic_median=stored(chronic_median_stats),
        chronic_mad_scaled=chronic_mad,
        chronic_spread=chronic_spread,
        chronic_n=chronic_n,
        z_acute=z_acute,
        z_chronic=z_chronic,
        deviation_acute=dev_acute,
        deviation_chronic=dev_chronic,
        rolling_3d_mean=r3_mean,
        rolling_3d_n=r3_n,
        rolling_7d_mean=r7_mean,
        rolling_7d_n=r7_n,
        rolling_7d_ref_median=stored(reference_median_stats),
        rolling_7d_ref_n=reference_n,
        rolling_7d_ref_spread=reference_spread,
        rolling_7d_ref_ill_nights=reference_ill,
        z_rolling_7d=z_r7,
        deviation_rolling_7d=dev_r7,
        gap_counts=gap_counts,
    )


def baseline_day_value(
    readings: Mapping[tuple[date, str], WellnessReading], metric: str, day: date, today: date
) -> float | None:
    """The value a day's baseline judges: its observed reading, None for a hole and for the
    day so far (:func:`is_partial_day`)."""
    reading = readings.get((day, metric))
    if reading is None or reading.status != WellnessStatus.OBSERVED or is_partial_day(metric, day, today):
        return None
    return reading.value


def daily_baselines(
    readings: Mapping[tuple[date, str], WellnessReading],
    metric: str,
    days: list[date],
    *,
    today: date,
    cfg: _MetricCfg,
    ill_days: Collection[date] | None = None,
) -> list[BaselineComputation]:
    """Each of ``days``' on-read baseline of ``metric`` (sorted days), from ``readings`` keyed
    ``(day, metric)``: the day's value (:func:`baseline_day_value`) against the
    ``cfg.chronic_window_days`` before it, and its 7-day mean against the
    ``cfg.chronic_window_days`` before its seven nights (:func:`compute_one_baseline`), a day with
    no row a gap and the day so far its status with no value (neither a gap nor a reading). The
    one place the window is built: the wellness view, the week's flags and coverage
    (``week.week_wellness``), Today's Overnight panel (``traen.pages.dashboard.readiness``) and the
    dose's ``latest`` (``latest_readings``) read it.

    ``ill_days`` are the days inside a recorded illness: both references leave them out and reach
    back for 28 days outside one (the module docstring); ``readings`` then reach
    :data:`ILL_REACH_DAYS` before ``days[0]`` less the 7-day mean's six (:func:`context_days`). None
    or empty: every day counts, as always.

    Each historical day is one point, built once and shared by the overlapping windows."""
    if not days:
        return []
    ill = frozenset(ill_days or ())
    window = (ILL_REACH_DAYS if ill else cfg.chronic_window_days) + ROLLING_7D_REFERENCE_OFFSET
    first = days[0] - timedelta(days=window)
    points: list[HistoryPoint] = []
    for offset in range((days[-1] - first).days):
        day = first + timedelta(days=offset)
        reading = readings.get((day, metric))
        if reading is None:
            points.append(HistoryPoint(status=WellnessStatus.UNKNOWN_MISSING_REASON.value, value=None, ill=day in ill))
        else:
            so_far = is_partial_day(metric, day, today)
            points.append(HistoryPoint(
                status=reading.status.value, value=None if so_far else reading.value, ill=day in ill,
            ))
    out: list[BaselineComputation] = []
    for day in days:
        stop = (day - first).days
        out.append(compute_one_baseline(
            observed_value=baseline_day_value(readings, metric, day, today),
            history=points[stop - window:stop], cfg=cfg,
        ))
    return out


# ---------------------------------------------------------------------------
# DB fetch helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WellnessReading:
    """One stored wellness row as every read takes it (:func:`fetch_wellness_observations`):
    its day on the athlete's calendar, its metric, the status the sync recorded, its value."""

    date: date
    metric: WellnessMetric
    status: WellnessStatus
    value: float | None


def wellness_reading(
    day: date, metric: WellnessMetric, status: WellnessStatus, value: float | None
) -> WellnessReading:
    """A stored row as a reading. A value below zero is no reading, whatever status it was
    stored under: no wellness metric can be negative.

    The one shape that reaches this is the legacy stress row stored as observed at Garmin's
    -1/-2 "not measured" sentinel: 52 rows across two athletes, 2019-2026. The extractor has
    refused the sentinel since (``traen.sync.wellness``), but stored rows keep it until the
    wellness re-fetch (repair R4) rewrites them, and until then every read served -1 as a
    stress reading and counted it in the stress band (bug hunt BH-36). Such a row reads as
    ``missing_worn_no_signal`` with no value: what the extractor records for the sentinel
    now, and so what the re-fetch writes.
    """
    if status == WellnessStatus.OBSERVED and value is not None and value < 0:
        return WellnessReading(day, metric, WellnessStatus.MISSING_WORN_NO_SIGNAL, None)
    return WellnessReading(day, metric, status, value)


#: The four columns a reading needs, in :class:`WellnessReading`'s order.
_READING_COLUMNS = (
    WellnessObservation.date,
    WellnessObservation.metric,
    WellnessObservation.status,
    WellnessObservation.value,
)


def _readings(db: Session, stmt) -> list[WellnessReading]:
    return [wellness_reading(*row) for row in db.execute(stmt)]


def fetch_wellness_observations(
    db: Session,
    start: date,
    end: date,
    metrics: list[WellnessMetric] | None = None,
) -> list[WellnessReading]:
    """Return the stored wellness rows in ``[start, end]`` ordered by (metric, date asc),
    each as a :class:`WellnessReading` (:func:`wellness_reading`).

    The one fetch every windowed wellness read goes through: the wellness view, the week
    review's flags and coverage (``week.week_wellness``) and the dashboard's charts. So the rules a
    reading follows hold on each of them alike, and a read never holds an ORM row it could change.
    Two reads go to the table itself: :func:`observed_resting_hr` (the latest resting HR on or before
    a day, however far back) and :func:`sleep_windows` (the nights' observation times, which a reading
    does not carry).

    Batch-aware: the week summaries ask for a window per week (~20 near-identical
    queries per dashboard request), so under an active request memo the table
    is loaded once and every window is an in-memory filter of it — the (metric,
    date) ordering of the one load survives filtering. Outside a memo the
    windowed SELECT runs as before.

    The one load is bounded below by the earliest date asked for, not by the
    table: every caller passes a ``start`` that already includes the chronic
    and HRV context its baselines need, and nothing computes from rows before
    it. Loading the whole table meant 37 070 rows per athlete per request, of
    which 9 050 predate the athlete's first wellness wearable (all-missing rows
    from a 2016-deep backfill; pipeline audit §2.15). A later caller asking for
    an earlier ``start`` extends the load from its own date — correct in any
    call order, and in the dashboard the deepest window (the body cards'
    two years) is asked first, so the reload never happens there.
    """
    from traen.memo import bulk_memo_reads, memoized, tenant_key

    if bulk_memo_reads():
        cache: dict = memoized(("wellness_history", tenant_key()), lambda: {"floor": None, "rows": []})
        if cache["floor"] is None or start < cache["floor"]:
            cache["rows"] = _readings(
                db,
                select(*_READING_COLUMNS)
                .where(WellnessObservation.date >= start)
                .order_by(WellnessObservation.metric, WellnessObservation.date.asc()),
            )
            cache["floor"] = start
        rows = cache["rows"]
        wanted = set(metrics) if metrics is not None else None
        return [
            r for r in rows
            if start <= r.date <= end and (wanted is None or r.metric in wanted)
        ]

    stmt = (
        select(*_READING_COLUMNS)
        .where(
            WellnessObservation.date >= start,
            WellnessObservation.date <= end,
        )
        .order_by(WellnessObservation.metric, WellnessObservation.date.asc())
    )
    if metrics is not None:
        stmt = stmt.where(WellnessObservation.metric.in_(metrics))
    return memoized(("wellness_window", tenant_key(), start, end,
                     None if metrics is None else tuple(sorted(metrics))), lambda: _readings(db, stmt))


class RestingHrReading(BaseModel):
    """The resting HR a load reading uses, with its provenance: the wellness day it was
    observed on (session stimulus W3c)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: float
    observed_on: date


def observed_resting_hr(db: Session, as_of: date) -> RestingHrReading | None:
    """The athlete's resting HR on ``as_of``: the most recent OBSERVED wellness value on
    or before that day — their resting HR then, not now — falling back to the earliest
    observation when the day predates every wellness row (a later value beats the HR load
    model's LTHR-ratio default). None when there is no observation at all.

    The ONE reader of resting HR for load (session stimulus W3c): the sync transform
    (``SyncService._get_athlete_metrics``) scores an executed session's HR load with it,
    and ``zones_view.resolver_inputs`` hands the same value to the forecast of a planned
    one, as of the athlete's today, so the two sides cannot diverge. It is a wellness
    observation, not a threshold, so it is never part of ``build_threshold_dict``, which
    the exporters read.

    ``value`` is the whole bpm the transform has always scored with (a stored 52.4 reads
    52), so the forecast, the prediction record and the transform read one number; before
    the phase-4 review (P4-03) the transform truncated and the forecast did not.
    """
    observed = select(WellnessObservation.value, WellnessObservation.date).where(
        WellnessObservation.metric == WellnessMetric.RESTING_HR,
        WellnessObservation.status == WellnessStatus.OBSERVED,
    )
    row = db.execute(
        observed.where(WellnessObservation.date <= as_of).order_by(WellnessObservation.date.desc()).limit(1)
    ).first()
    if row is None or row[0] is None:
        row = db.execute(observed.order_by(WellnessObservation.date.asc()).limit(1)).first()
    if row is None or row[0] is None:
        return None
    return RestingHrReading(value=float(int(row[0])), observed_on=row[1])


@dataclass(frozen=True, slots=True)
class SleepWindow:
    """One night's sleep window as Garmin detected it, both instants naive UTC as stored."""

    start: datetime
    end: datetime


#: The longest time in bed a derived window may hold: a longer one comes from a sleep efficiency near zero,
#: never a night, and is no window.
_LONGEST_WINDOW = timedelta(hours=18)


def sleep_windows(db: Session, start: date, end: date) -> dict[date, SleepWindow]:
    """Each night of the mornings ``start`` … ``end`` whose sleep window the store holds, by its morning.

    The sync keeps no sleep start of its own (``traen.sync.wellness``): the sleep duration's row keeps
    Garmin's ``sleepEndTimestampGMT`` as its ``observed_at``, and the sleep efficiency's value is that
    night's sleep time over its time in bed, Garmin's sleep end less its ``sleepStartTimestampGMT``,
    unrounded. So the window's start is its end less the sleep time over the efficiency: Garmin's own
    start, to the second, for every night the sync stored (only where the efficiency was capped at 1, a
    sleep time at or above its window, the start reads the sleep time back from the end). A night without
    an observed duration, an observed efficiency above 0 or an end has no window, and none longer than
    :data:`_LONGEST_WINDOW` stands. The one reader of the window: ``evening_finish`` takes each night's
    sleep start from it, and the query snapshot both ends. Read from the table itself, as
    :func:`observed_resting_hr` is: a :class:`WellnessReading` keeps no observation time.
    """
    rows = db.execute(
        select(WellnessObservation.date, WellnessObservation.metric, WellnessObservation.value,
               WellnessObservation.observed_at)
        .where(WellnessObservation.metric.in_((WellnessMetric.SLEEP_DURATION, WellnessMetric.SLEEP_EFFICIENCY)),
               WellnessObservation.status == WellnessStatus.OBSERVED,
               WellnessObservation.date >= start, WellnessObservation.date <= end)
    ).all()
    durations: dict[date, tuple[float, datetime]] = {}
    efficiencies: dict[date, float] = {}
    for day, metric, value, observed_at in rows:
        if value is None:
            continue
        if metric == WellnessMetric.SLEEP_EFFICIENCY:
            efficiencies[day] = float(value)
        elif observed_at is not None:
            durations[day] = (float(value), observed_at)
    windows: dict[date, SleepWindow] = {}
    for day, (minutes, ended) in sorted(durations.items()):
        efficiency = efficiencies.get(day)
        if efficiency is None or efficiency <= 0 or minutes <= 0:
            continue
        in_bed = timedelta(minutes=minutes / efficiency)
        if in_bed <= _LONGEST_WINDOW:
            windows[day] = SleepWindow(start=ended - in_bed, end=ended)
    return windows


# ---------------------------------------------------------------------------
# Pydantic result model
# ---------------------------------------------------------------------------


class MetricBaseline(BaseModel):
    """Baseline stats for one metric on one day."""

    model_config = ConfigDict(extra="forbid")

    status: str  # BaselineStatus value
    observed_value: float | None = None
    chronic_median: float | None = None
    chronic_n: int = 0
    acute_median: float | None = None
    acute_n: int = 0
    z_chronic: float | None = None
    z_acute: float | None = None
    deviation_chronic: str | None = None
    deviation_acute: str | None = None
    rolling_3d_mean: float | None = None
    rolling_3d_n: int = 0
    rolling_7d_mean: float | None = None
    rolling_7d_n: int = 0
    #: The 7-day mean's reference, the 28 nights before its seven (``ROLLING_7D_REFERENCE_OFFSET``):
    #: its median and observed nights, where ``chronic_median`` is the night's own, the 28 nights to
    #: the one before it. The 7-day mean's z and level are read against it.
    rolling_7d_ref_median: float | None = None
    rolling_7d_ref_n: int = 0
    #: The days inside a recorded illness that reference left out, reaching back for 28 outside it;
    #: None when it left none out, and then the detail does not carry it (:meth:`WellnessResult.agent_view`).
    rolling_7d_ref_ill_nights: int | None = None
    z_rolling_7d: float | None = None
    deviation_rolling_7d: str | None = None
    gap_counts: dict[str, int] = Field(default_factory=dict)

    def detail_view(self) -> dict:
        """The baseline as the ``detail=true`` day carries it: every field, the reference's ill nights
        only when it left some out (as ``hrv_trend``'s ``reference_ill_nights``)."""
        left_out = self.rolling_7d_ref_ill_nights is not None
        return self.model_dump(exclude=None if left_out else {"rolling_7d_ref_ill_nights"})


def _final(bl: MetricBaseline) -> bool:
    """An observed value that is its day's whole: not the day so far."""
    return bl.observed_value is not None and bl.status != BaselineStatus.PARTIAL_DAY


class HrvTrendSignal(BaseModel):
    """Individual longitudinal HRV context; never a standalone readiness verdict."""

    model_config = ConfigDict(extra="forbid")

    as_of: date = Field(description="Most recent valid overnight HRV endpoint in the requested window.")
    latest_ms: float = Field(description="Raw overnight HRV at the endpoint, in milliseconds.")
    trend_7d_geomean_ms: float | None = Field(
        description="Back-transformed mean ln-HRV over the endpoint's seven-day window."
    )
    trend_7d_ln: float | None = Field(description="Mean ln-HRV over the seven-day trend window.")
    trend_7d_n: int = Field(description="Valid nights in the seven-day trend window.")
    reference_median_ms: float | None = Field(
        description="Back-transformed median of the non-overlapping prior 28-day reference."
    )
    reference_median_ln: float | None = Field(
        description="Median ln-HRV in the non-overlapping prior 28-day reference."
    )
    reference_robust_sigma_ln: float | None = Field(
        description=(
            "1.4826 times reference MAD in log space, never below the HRV spread floor "
            "(SPREAD_FLOORS): the robust dispersion the band is measured in."
        )
    )
    reference_n: int = Field(description="Valid nights in the prior 28-day reference.")
    reference_ill_nights: int | None = Field(
        default=None,
        description=(
            "Days inside a recorded illness the reference left out, reaching back for 28 days "
            "outside it; absent when none."
        ),
    )
    delta_robust_sigma: float | None = Field(
        description="Trend minus reference center, divided by reference_robust_sigma_ln."
    )
    noise_95_ms: tuple[float, float] | None = Field(
        description=(
            "Range in milliseconds around reference_median_ms that holds an unchanged athlete's 7-day mean at least "
            "95 % of the time if nights are independent (more where the spread floor binds, less if nights "
            "correlate): the reference median -/+ a multiplier simulated for these night counts times "
            "reference_robust_sigma_ln (traen.analytics.hrv_noise, E-S253); None without a trend and a reference."
        )
    )
    band: HrvBand | None = Field(
        description="Position relative to a plus/minus 0.5 robust-sigma band, the HRV-guided trials' multiple (E-S252)."
    )
    low_streak_days: int = Field(
        description="Consecutive low-band endpoints, counted up to the five-day policy gate."
    )
    severe_low_streak_days: int = Field(
        description="Consecutive endpoints at or below minus two robust sigma, capped at five."
    )
    state: HrvTrendState = Field(
        description="Evidence state; concern/alarm are policy candidates, not diagnoses."
    )
    action: HrvAction = Field(
        description="Permitted interpretation; HRV candidates require independent corroboration."
    )
    reason: str | None = Field(description="Why the signal is not coaching-grade, when applicable.")

    def compact_view(self) -> dict:
        """MCP form: retain decision inputs while omitting redundant log-space internals."""
        return self.model_dump(
            mode="json",
            exclude={"trend_7d_ln", "reference_median_ln", "reference_robust_sigma_ln"},
            exclude_none=True,
        )


def compute_hrv_trend_signal(
    values_by_date: Mapping[date, float],
    *,
    window_start: date,
    window_end: date,
    ill_days: Collection[date] | None = None,
) -> HrvTrendSignal | None:
    """Return the newest trend endpoint and persistence state for overnight HRV.

    A current endpoint must itself be observed, so an unsynced day does not
    fabricate another persistence day. Missing/unscorable intermediate dates
    break the streak. Persistence counts are capped at the five-day alarm gate:
    beyond that point the policy decision no longer changes.

    ``ill_days`` are the days inside a recorded illness: each endpoint's reference leaves them
    out and reaches back for 28 days outside one (the module docstring), and
    ``values_by_date`` then reach :data:`HRV_ILL_CONTEXT_DAYS` before ``window_start``.
    """
    ill = frozenset(ill_days or ())
    context = HRV_ILL_CONTEXT_DAYS if ill else HRV_CONTEXT_DAYS
    valid_values = {
        d: float(value)
        for d, value in values_by_date.items()
        if window_start - timedelta(days=context) <= d <= window_end
        and value > 0
        and math.isfinite(value)
    }
    endpoint_dates = [d for d in valid_values if window_start <= d <= window_end]
    if not endpoint_dates:
        return None

    as_of = max(endpoint_dates)
    current = _compute_hrv_endpoint(valid_values, as_of, ill)

    low_streak = 0
    severe_low_streak = 0
    for offset in range(HRV_ALARM_STREAK_DAYS):
        endpoint_date = as_of - timedelta(days=offset)
        if endpoint_date not in valid_values:
            break
        endpoint = _compute_hrv_endpoint(valid_values, endpoint_date, ill)
        if endpoint.band != "low_outside":
            break
        low_streak += 1

    for offset in range(HRV_ALARM_STREAK_DAYS):
        endpoint_date = as_of - timedelta(days=offset)
        if endpoint_date not in valid_values:
            break
        endpoint = _compute_hrv_endpoint(valid_values, endpoint_date, ill)
        if endpoint.delta_scale is None or endpoint.delta_scale > -HRV_ALARM_SIGMA:
            break
        # Provisional references and invalid bands never contribute to persistence.
        if endpoint.band != "low_outside":
            break
        severe_low_streak += 1

    state = current.state
    if severe_low_streak >= HRV_ALARM_STREAK_DAYS:
        state = "alarm_candidate"
    elif low_streak >= HRV_CONCERN_STREAK_DAYS:
        state = "concern_candidate"

    if state in {"alarm_candidate", "concern_candidate"}:
        action: HrvAction = "corroboration_required"
    elif state in {"watch_low", "watch_high"}:
        action = "monitor_only"
    elif state == "typical":
        action = "none"
    else:
        action = "not_actionable"

    reason: str | None = None
    if state == "insufficient_data":
        reason = (
            f"needs >={HRV_TREND_MIN_SAMPLES} trend nights and "
            f">={HRV_REFERENCE_PROVISIONAL_MIN_SAMPLES} reference nights; "
            f"has {current.trend_n} and {current.reference_n}"
        )
    elif state == "provisional":
        reason = (
            f"reference has {current.reference_n} nights; display only until "
            f">={HRV_REFERENCE_COACHING_MIN_SAMPLES}"
        )

    # A delta stands for the week's mean, the reference's median and its spread: the range's inputs.
    noise_95 = (
        noise_95_range_ms(current.reference_median_ln, current.reference_scale_ln, current.trend_n, current.reference_n)
        if current.delta_scale is not None
        else None
    )

    return HrvTrendSignal(
        as_of=as_of,
        latest_ms=round(current.latest_ms, 1),
        trend_7d_geomean_ms=(
            round(math.exp(current.trend_ln), 1) if current.trend_ln is not None else None
        ),
        trend_7d_ln=round(current.trend_ln, 5) if current.trend_ln is not None else None,
        trend_7d_n=current.trend_n,
        reference_median_ms=(
            round(math.exp(current.reference_median_ln), 1)
            if current.reference_median_ln is not None
            else None
        ),
        reference_median_ln=(
            round(current.reference_median_ln, 5)
            if current.reference_median_ln is not None
            else None
        ),
        reference_robust_sigma_ln=(
            round(current.reference_scale_ln, 5)
            if current.reference_scale_ln is not None
            else None
        ),
        reference_n=current.reference_n,
        reference_ill_nights=current.reference_ill_nights or None,
        delta_robust_sigma=(
            round(current.delta_scale, 2) if current.delta_scale is not None else None
        ),
        noise_95_ms=noise_95,
        band=current.band,
        low_streak_days=low_streak,
        severe_low_streak_days=severe_low_streak,
        state=state,
        action=action,
        reason=reason,
    )


class DayWellness(BaseModel):
    """Wellness snapshot for a single calendar day."""

    model_config = ConfigDict(extra="forbid")

    date: date
    # Recorded observation status per requested metric (a WellnessStatus value);
    # `unknown_missing_reason` when the sync wrote no row for it.
    observation_status: dict[str, str] = Field(default_factory=dict)
    # Baseline computation per requested metric.
    baselines: dict[str, MetricBaseline] = Field(default_factory=dict)
    # The requested metrics with a stored row that day. `observation_status` cannot say:
    # `unknown_missing_reason` is also a status the sync records. A day with none is a day
    # the sync never wrote, which `session_context` tells apart from a day whose rows
    # observed nothing (bug hunt BH-91).
    stored_metrics: list[str] = Field(default_factory=list)
    #: The recorded illness the day lies inside (its episode id), when the caller handed the
    #: illness days in; None otherwise.
    illness_id: str | None = None


class UnobservedSpan(BaseModel):
    """One contiguous run of window days where NO requested metric was observed."""

    model_config = ConfigDict(extra="forbid")

    start: date
    end: date
    days: int
    #: WellnessStatus value -> count of (day, metric) rows recorded with that
    #: status inside the span. A day-metric with no row at all counts under
    #: ``unknown_missing_reason`` — the sync wrote no reason, which is itself
    #: an answer and must not disappear into the other buckets.
    statuses: dict[str, int]


class UnobservedReport(BaseModel):
    """WHY the window's holes are holes — the stored `WellnessStatus` vocabulary, read.

    The sync layer has recorded a per-(day, metric) reason for every wellness
    hole since it existed — `missing_device_not_worn` / `missing_worn_no_signal`
    / `not_available_in_source` are exercised on thousands of production rows —
    and until this report NOTHING read the vocabulary back. The measured cost:
    one athlete's worst recovery cluster sat on the edge of a
    six-day hole that every served surface could describe only as "missing",
    when the store knew all along whether the device had been worn (gap 8's
    seam for gap 11).

    This is a REPORT of recorded statuses, never a judgement: it says what the
    sync wrote about each hole and draws no conclusion about the athlete. It is
    non-optional on `WellnessResult` and served even when there are no holes,
    because a field that vanishes exactly when the window is clean would leave
    "no holes" and "nobody looked" indistinguishable — the defect
    `test_null_is_served_not_omitted` exists to prevent, one payload over.
    """

    model_config = ConfigDict(extra="forbid")

    days_unobserved: int
    spans: list[UnobservedSpan]
    statement: str


#: Spans named inline in the statement before it truncates to a count. The
#: full span list always travels on the report itself; this only bounds the
#: one-line rendering, so a 365-day window over a dead feed cannot turn the
#: compact view into a page.
_STATEMENT_SPAN_LIMIT = 6


def _unobserved_report(
    missing_dates: list[date],
    obs_lookup: Mapping[tuple[date, str], WellnessReading],
    requested_names: list[str],
    window_days: int,
) -> UnobservedReport:
    """Build the report from the SAME missing-day list the coverage line uses.

    Derived from coverage's own output rather than recomputed, so the two
    surfaces cannot disagree about which days are holes.
    """
    spans: list[dict] = []
    for d in missing_dates:
        statuses: dict[str, int] = {}
        for m in requested_names:
            row = obs_lookup.get((d, m))
            status = row.status.value if row is not None else WellnessStatus.UNKNOWN_MISSING_REASON.value
            statuses[status] = statuses.get(status, 0) + 1
        if spans and spans[-1]["end"] == d - timedelta(days=1):
            spans[-1]["end"] = d
            spans[-1]["days"] += 1
            for status, n in statuses.items():
                spans[-1]["statuses"][status] = spans[-1]["statuses"].get(status, 0) + n
        else:
            spans.append({"start": d, "end": d, "days": 1, "statuses": statuses})

    if not spans:
        statement = (
            f"every day in the {window_days}-day window has at least one observed metric"
        )
        return UnobservedReport(days_unobserved=0, spans=[], statement=statement)

    def _span_text(span: dict) -> str:
        window = (
            str(span["start"])
            if span["days"] == 1
            else f"{span['start']}..{span['end']}"
        )
        counts = ", ".join(
            f"{status} {n}"
            for status, n in sorted(span["statuses"].items(), key=lambda kv: (-kv[1], kv[0]))
        )
        return f"{window} [{counts}]"

    named = "; ".join(_span_text(s) for s in spans[:_STATEMENT_SPAN_LIMIT])
    more = len(spans) - _STATEMENT_SPAN_LIMIT
    verb = "has" if len(missing_dates) == 1 else "have"
    statement = (
        f"{len(missing_dates)} of {window_days} days {verb} no observed metric: {named}"
        + (f"; +{more} more span(s)" if more > 0 else "")
        + " — recorded sync statuses, counted per metric per day"
    )
    return UnobservedReport(
        days_unobserved=len(missing_dates),
        spans=[UnobservedSpan(**s) for s in spans],
        statement=statement,
    )


class WellnessResult(BaseModel):
    """Result returned by get_wellness_view."""

    model_config = ConfigDict(extra="forbid")

    days: list[DayWellness]
    coverage: str  # e.g. "24/28 days"
    summary: dict[str, dict]  # metric display name → {mean, median, min, max, stddev, n}
    #: NON-OPTIONAL, and served by both views: which recorded reason each hole
    #: carries. See `UnobservedReport` — an optional field here would vanish
    #: exactly when the window is clean.
    unobserved: UnobservedReport
    hrv_trend: HrvTrendSignal | None = None
    notes: list[str] = Field(default_factory=list)

    def agent_view(self) -> dict:
        """The full per-day envelope (the ``detail=true`` MCP form), newest first."""
        payload: dict = {
            "days": [
                {
                    "date": str(day.date),
                    **({"illness_id": day.illness_id} if day.illness_id is not None else {}),
                    "observation_status": day.observation_status,
                    "baselines": {m: bl.detail_view() for m, bl in day.baselines.items()},
                }
                for day in reversed(self.days)
            ],
            "coverage": self.coverage,
            "unobserved": self.unobserved.model_dump(mode="json"),
            "summary": self.summary,
        }
        if self.hrv_trend is not None:
            payload["hrv_trend"] = self.hrv_trend.model_dump(mode="json", exclude_none=True)
        if self.notes:
            payload["notes"] = self.notes
        return payload

    def summary_view(self) -> dict:
        """Compact MCP envelope: the HRV trend, one row per metric, and the flags.

        The flags are multi-night readings alone (WORKLOG D234): HRV enters once, as
        ``hrv_trend``, its streak computed from eligible seven-day ln-HRV trend endpoints, and
        each persistent channel (:data:`PERSISTENT_CHANNELS`) by its 7-day mean on its row's
        night, when that mean is beyond MILD on either side against the 28 nights before its
        seven, whose median the flag names, and says when that reference left a recorded illness's
        nights out (:data:`ILL_NOTE` says how far it then reaches). One night never flags (E-S218):
        it is the row's ``daily_z`` and ``daily_band`` against ``chronic_med``, the 28 nights to the
        one before it, and every night is in ``detail=true``. The row's ``roll7`` is read by its own
        level, ``roll7_band``, against the 28 nights before its seven, never against ``chronic_med``,
        which holds six of its nights (E-S217). Each metric is named with its unit
        (:data:`COLUMN_NAMES`), in the table and in the flags.
        """
        from traen.output import tsv_table

        columns = [
            "metric",
            "latest",
            "date",
            "chronic_med",
            "acute_med",
            "daily_z",
            "daily_band",
            "roll7",
            "roll7_band",
            "n",
        ]
        rows: list[dict] = []
        flags: list[str] = []
        metric_names = list(self.days[-1].baselines) if self.days else []
        for m in metric_names:
            name = COLUMN_NAMES.get(m, m)
            # The whole row reads from the newest day with a FINAL observation, so
            # latest / z / deviation / medians are self-consistent (the window always
            # includes today, which may simply not have synced yet, and whose
            # whole-day aggregates are only the day so far).
            latest_val: float | None = None
            latest_date: str = ""
            latest_bl: MetricBaseline | None = None
            for day in reversed(self.days):
                bl = day.baselines.get(m)
                if bl is not None and _final(bl):
                    latest_val, latest_date, latest_bl = bl.observed_value, str(day.date), bl
                    break
            if latest_bl is None:
                # Never observed in the window, or only today so far: one lean placeholder row.
                so_far = any(
                    (bl := day.baselines.get(m)) is not None and bl.status == BaselineStatus.PARTIAL_DAY
                    for day in self.days
                )
                rows.append({"metric": name, "latest": "", "date": "", "chronic_med": "",
                             "acute_med": "", "daily_z": "",
                             "daily_band": BaselineStatus.PARTIAL_DAY if so_far else BaselineStatus.NO_OBSERVATION,
                             "roll7": "", "roll7_band": "", "n": 0})
                continue
            n_observed = sum(1 for day in self.days if (bl := day.baselines.get(m)) and _final(bl))
            seven = latest_bl.deviation_rolling_7d
            if m in PERSISTENT_CHANNELS and seven not in (None, DeviationLevel.NORMAL):
                flags.append(
                    f"{latest_date} {name} 7d mean {latest_bl.rolling_7d_mean} ({latest_bl.rolling_7d_n}) {seven} "
                    f"(z {latest_bl.z_rolling_7d}) vs median {latest_bl.rolling_7d_ref_median} "
                    f"({latest_bl.rolling_7d_ref_n}) of the 28 nights before the seven"
                    + (", ill nights left out" if latest_bl.rolling_7d_ref_ill_nights else "")
                )
            rows.append(
                {
                    "metric": name,
                    "latest": latest_val,
                    "date": latest_date,
                    "chronic_med": latest_bl.chronic_median,
                    "acute_med": latest_bl.acute_median,
                    "daily_z": latest_bl.z_chronic,
                    "daily_band": latest_bl.deviation_chronic,
                    "roll7": latest_bl.rolling_7d_mean,
                    "roll7_band": latest_bl.deviation_rolling_7d,
                    "n": n_observed,
                }
            )
        payload: dict = {}
        if self.hrv_trend is not None:
            payload["hrv_trend"] = self.hrv_trend.compact_view()
            payload["hrv_method"] = HRV_METHOD
        payload.update({
            "metrics": tsv_table(rows, columns=columns),
            "flags": flags,
            "coverage": self.coverage,
            # The compact form carries the STATEMENT (always — see
            # `UnobservedReport`); the span-level counts ride on detail=true.
            "unobserved": self.unobserved.statement,
            "note": "per-day baselines available via detail=true",
        })
        if self.notes:
            payload["notes"] = self.notes
        return payload


#: What the view says when a recorded illness falls in its window or the reach before it.
ILL_NOTE = (
    "days inside a recorded illness are left out of the 28-day references (chronic band, 7-day mean's and HRV "
    "references), "
    f"which reach back up to {ILL_REACH_DAYS} days for 28 days outside it (gap: {ILL_GAP}); each day's own "
    "reading keeps them"
)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def get_wellness_view(
    db: Session,
    *,
    days: int = 28,
    metrics: list[str] | None = None,
    end_date: date | None = None,
    today: date | None = None,
    ill_days: Mapping[date, str] | None = None,
) -> WellnessResult | None:
    """Compute wellness timeline with on-read baselines.

    Args:
        db: SQLAlchemy sync Session.
        days: Lookback window in days (inclusive of end_date).
        metrics: Optional list of metric names to filter (values of WellnessMetric).
                 Defaults to :data:`DEFAULT_METRICS`.
        end_date: Last day inclusive, on the ATHLETE'S calendar. Defaults to
                  ``today``.
        today: The athlete's today (default `athlete_today`, never the host's):
               the day still running, whose whole-day aggregates are only the day
               so far (:func:`is_partial_day`). A read pinned to a day passes it,
               as ``session_context`` passes its ``as_of``, and reads no clock.
        ill_days: Each day inside a recorded illness with that illness's id
               (``traen.plan.items_read.ill_days``), over the window and the reach
               before it. The 28-day references leave those days out (the module
               docstring), and each day row inside one carries its ``illness_id``.
               None: no illness is read here (the read-only role cannot read it).

    Returns:
        WellnessResult, or None when the window holds no stored row at all: the
        sync never wrote those days, so there is no recorded reason to report. A
        window whose rows observed nothing is a result like any other, its holes
        named by ``unobserved``; it returned None, and the reasons the sync had
        recorded went with it (bug hunt BH-91).

    Every row is read through :func:`fetch_wellness_observations`, so a stored
    value below zero is no reading (:func:`wellness_reading`, BH-36). A whole-day
    aggregate on ``today`` is served as the day so far (``partial_day``): never a
    value in the window's stats, a ``latest``, a z, a flag or a point of a band
    (BH-35).
    """
    # `WellnessObservation.date` is a DATE column — a day on the athlete's
    # calendar — so this window needs no instant bounds, only the right day
    # to end on. A host-local one hid the athlete's own most recent night
    # for as long as the two calendars disagreed (#282).
    today = today or athlete_today()
    end = end_date or today
    start = end - timedelta(days=days - 1)

    # Determine requested metrics: each once, in the order first named.
    if metrics:
        requested_metrics = list(dict.fromkeys(WellnessMetric(m) for m in metrics))
    else:
        requested_metrics = list(DEFAULT_METRICS)
    requested_names = [m.value for m in requested_metrics]

    # Daily baselines need 28 prior days (with a recorded illness, the reach). HRV trend
    # persistence additionally needs enough context to prove its five-day gate at the window
    # boundary.
    ill = frozenset(ill_days or ())
    history_start = start - timedelta(days=context_days(requested_names, ill=bool(ill)))

    # Fetch all observations (window + history for baselines).
    all_rows = fetch_wellness_observations(db, history_start, end, metrics=requested_metrics)
    if not any(start <= row.date <= end for row in all_rows):
        return None

    # Build lookup: (date, metric_name) → the stored row, as read.
    obs_lookup: dict[tuple[date, str], WellnessReading] = {}
    for row in all_rows:
        obs_lookup[(row.date, row.metric.value)] = row

    # Collect observed values in the requested window for summary stats.
    all_values: dict[str, list[float]] = {m: [] for m in requested_names}
    all_dates = [start + timedelta(days=i) for i in range(days)]
    for d in all_dates:
        for m in requested_names:
            value = baseline_day_value(obs_lookup, m, d, today)
            if value is not None:
                all_values[m].append(value)

    computed = {
        m: daily_baselines(obs_lookup, m, all_dates, today=today, cfg=BAND_CFG[m], ill_days=ill)
        for m in requested_names
    }

    # Per-day result with on-read baselines.
    day_results: list[DayWellness] = []
    for day_index, d in enumerate(all_dates):
        obs_status: dict[str, str] = {}
        baselines: dict[str, MetricBaseline] = {}
        stored: list[str] = []

        for m in requested_names:
            obs = obs_lookup.get((d, m))
            if obs is not None:
                obs_status[m] = obs.status.value
                stored.append(m)
            else:
                obs_status[m] = WellnessStatus.UNKNOWN_MISSING_REASON.value

            comp = computed[m][day_index]
            # The day so far is served as itself, beside the band, and scored against nothing.
            so_far = (
                obs is not None and obs.status == WellnessStatus.OBSERVED and obs.value is not None
                and is_partial_day(m, d, today)
            )

            baselines[m] = MetricBaseline(
                status=BaselineStatus.PARTIAL_DAY if so_far else comp.status,
                observed_value=obs.value if so_far else comp.observed_value,
                chronic_median=_rounded(m, comp.chronic_median, 2),
                chronic_n=comp.chronic_n,
                acute_median=_rounded(m, comp.acute_median, 2),
                acute_n=comp.acute_n,
                z_chronic=round(comp.z_chronic, 3) if comp.z_chronic is not None else None,
                z_acute=round(comp.z_acute, 3) if comp.z_acute is not None else None,
                deviation_chronic=comp.deviation_chronic,
                deviation_acute=comp.deviation_acute,
                rolling_3d_mean=_rounded(m, comp.rolling_3d_mean, 1),
                rolling_3d_n=comp.rolling_3d_n,
                rolling_7d_mean=_rounded(m, comp.rolling_7d_mean, 1),
                rolling_7d_n=comp.rolling_7d_n,
                rolling_7d_ref_median=_rounded(m, comp.rolling_7d_ref_median, 2),
                rolling_7d_ref_n=comp.rolling_7d_ref_n,
                rolling_7d_ref_ill_nights=comp.rolling_7d_ref_ill_nights or None,
                z_rolling_7d=round(comp.z_rolling_7d, 3) if comp.z_rolling_7d is not None else None,
                deviation_rolling_7d=comp.deviation_rolling_7d,
                gap_counts=comp.gap_counts,
            )

        day_results.append(DayWellness(
            date=d, observation_status=obs_status, baselines=baselines, stored_metrics=stored,
            illness_id=(ill_days or {}).get(d),
        ))

    hrv_trend: HrvTrendSignal | None = None
    if WellnessMetric.OVERNIGHT_HRV.value in requested_names:
        hrv_values = {
            row.date: row.value
            for row in all_rows
            if row.metric == WellnessMetric.OVERNIGHT_HRV
            and row.status == WellnessStatus.OBSERVED
            and row.value is not None
        }
        hrv_trend = compute_hrv_trend_signal(hrv_values, window_start=start, window_end=end, ill_days=ill)

    # Summary stats (per-metric, over requested window).
    summary: dict[str, dict] = {}
    for m in requested_names:
        display = COLUMN_NAMES.get(m, m)
        vals = all_values[m]
        if vals:
            summary[display] = {
                "mean": _rounded(m, statistics.mean(vals), 1),
                "median": _rounded(m, statistics.median(vals), 1),
                "min": _rounded(m, min(vals), 1),
                "max": _rounded(m, max(vals), 1),
                "stddev": _rounded(m, statistics.pstdev(vals), 1) if len(vals) >= 2 else 0.0,
                "n": len(vals),
            }
        else:
            summary[display] = {"n": 0, "note": "no observations in period"}

    # Coverage: a day with any observation, the day so far included (the watch was
    # worn, which is what coverage counts).
    days_with_data = 0
    missing_dates: list[date] = []
    for d in all_dates:
        if any(obs_lookup.get((d, m)) is not None and obs_lookup[(d, m)].status == WellnessStatus.OBSERVED
               for m in requested_names):
            days_with_data += 1
        else:
            missing_dates.append(d)

    if not missing_dates:
        coverage = f"{days_with_data}/{days} days"
    elif len(missing_dates) <= 5:
        names = ", ".join(f"{d.strftime('%b')} {d.day}" for d in missing_dates)
        coverage = f"{days_with_data}/{days} days (missing: {names})"
    else:
        names = ", ".join(f"{d.strftime('%b')} {d.day}" for d in missing_dates[:5]) + ", ..."
        coverage = f"{days_with_data}/{days} days (missing: {names})"

    notes: list[str] = []
    if days_with_data < days // 2:
        notes.append(
            f"sparse data: only {days_with_data}/{days} days observed — "
            "baselines may be provisional or unavailable"
        )
    if any(history_start <= d <= end for d in ill):
        notes.append(ILL_NOTE)

    return WellnessResult(
        days=day_results,
        coverage=coverage,
        summary=summary,
        # Built from coverage's own missing-day list, so the two cannot disagree.
        unobserved=_unobserved_report(missing_dates, obs_lookup, requested_names, days),
        hrv_trend=hrv_trend,
        notes=notes,
    )
