"""Today's Overnight panel: the latest HRV, resting HR and sleep, read by the week review's rule.

The panel reads one day, the DAY READ: the newest day at most :data:`STALE_DAYS` before ``as_of``
on which all three channels (HRV, resting HR, and sleep by its duration or its score) were
observed; when no day in that window holds all three, the newest one holding any, the others
named as unread. The sync runs every 8 hours, so a night arrives in parts, and one metric in early
must not move the day forward and leave the others unread. The summary dates the day read when it
is not ``as_of``.

Each row is its channel's night on the day read or, when it has none there, its latest within
:data:`SHOWN_DAYS`, which the screen dates (``ReadinessView.read_day``) and greys past
:data:`STALE_DAYS`. The sleep row's value is the duration, or the sleep score on a night with no
duration.

What the panel marks is the week review's reading of the day read, through the week review's own
functions (``week.wellness_flags_for_days``, given the rows the panel already holds, and
``execution_flags``), so the athlete and their Claude never read two answers:

- the day is ADVERSE when ``execution_flags.adverse_wellness_days`` returns it (two channels or
  more persistently off); then each of those channels' rows carries the "Off range" chip;
- any other 7-day reading outside the range is a factual line under its row's label and no chip:
  the HRV trend's state (:data:`HRV_STATE_COPY`), or a resting HR or sleep 7-day mean beyond MILD
  on either side (a week summary ``7d_mean`` flag), naming the sleep score when the score is off;
- one night beyond the band on the day read (its chronic deviation strong or extreme in the
  channel's adverse direction, ``wellness_view.PERSISTENT_CHANNELS``) is a dated, factual line
  and no chip.

The summary (:func:`_summary`) says what was read, never what to do: the adverse day's channels,
each other channel's lines, each channel it could not score on the day and why (:func:`_unscored`),
and, only when all three were scored and none has a 7-day line, that the three 7-day averages are
within the range; the HRV row then carries no line, since the sentence says it of all three.

The two-channel count is a heuristic, not a validated threshold (E-S183): no single marker
detects overreaching (E-S184), and the count's 1-3 % of days is a noise-only simulated rate
(E-S180). How often one persistent channel alone shows on a real athlete's days is unmeasured.

Modeled load balance (TSB) stays in Load & Fitness: presenting it, or this composite of HRV,
resting HR and sleep, as readiness or "form" would imply a universal physiological
interpretation neither has.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.execution_flags import (
    CHANNEL_OF_METRIC,
    HRV_CHANNEL,
    adverse_wellness_days,
    persistent_channel,
)
from traen.analytics.week import WellnessFlag, wellness_flags_for_days
from traen.analytics.wellness_view import (
    HRV_ALARM_STREAK_DAYS,
    HRV_CONCERN_STREAK_DAYS,
    HRV_CONTEXT_DAYS,
    HRV_REFERENCE_COACHING_MIN_SAMPLES,
    METRIC_CFG,
    PERSISTENT_CHANNELS,
    BaselineComputation,
    DeviationLevel,
    HrvTrendSignal,
    HrvTrendState,
    baseline_day_value,
    compute_hrv_trend_signal,
    daily_baselines,
    fetch_wellness_observations,
)
from traen.db.models import WellnessMetric, WellnessStatus
from traen.pages.dashboard._text import day_label, latest_caption
from traen.schemas.dashboard import ReadinessMetric, ReadinessView

#: A night more than this many days before ``as_of`` is greyed and dated, and is never the day read.
STALE_DAYS = 2
#: How far back a row looks for its channel's latest night.
SHOWN_DAYS = 30

#: The HRV row's line, one per state the trend can be in (``wellness_view.HrvTrendState``), no
#: more: a reference with no spread is scored against the HRV spread floor, so "unscorable" is no
#: state (toolkit evaluation item 8). Each says where the 7-day average stands, never what to do.
#: Concern and alarm count endpoints of overlapping 7-day windows, so their days are the
#: average's, not independent nights (E-S183). Too few nights is either a short week or a short
#: reference, and the summary says which (:func:`_unscored`).
HRV_STATE_COPY: dict[HrvTrendState, str] = {
    "insufficient_data": "too few nights to score",
    "provisional": "baseline building",
    "typical": "7-day average within your usual range",
    "watch_low": "7-day average below your usual range",
    "watch_high": "7-day average above your usual range",
    "concern_candidate": f"7-day average below your usual range for {HRV_CONCERN_STREAK_DAYS} or more days",
    "alarm_candidate": f"7-day average well below your usual range for {HRV_ALARM_STREAK_DAYS} or more days",
}
#: The trend states that leave the HRV channel unscored on a day: too few nights for a trend or a
#: reference (``wellness_view.compute_hrv_trend_signal``).
_HRV_UNSCORED: frozenset[str] = frozenset({"insufficient_data", "provisional"})
#: The trend states whose 7-day average is outside the range: the HRV row's 7-day line.
_HRV_OFF_RANGE: frozenset[str] = frozenset({"watch_low", "watch_high", "concern_candidate", "alarm_candidate"})

#: One night beyond the band, in a channel's adverse direction (``PERSISTENT_CHANNELS``).
_ONE_NIGHT_BEYOND: dict[str, frozenset[str]] = {
    "high": frozenset({DeviationLevel.HIGH_STRONG, DeviationLevel.HIGH_EXTREME}),
    "low": frozenset({DeviationLevel.LOW_STRONG, DeviationLevel.LOW_EXTREME}),
}
#: A level's or a direction's side of the range, by its first word ("high_mild" is above).
_SIDE = {"high": "above", "low": "below"}

#: The rows after HRV's: each channel's key (``execution_flags.CHANNEL_OF_METRIC``), its label and
#: the metrics its value is read from, the first one a night holds.
_ROWS: tuple[tuple[str, str, tuple[WellnessMetric, ...]], ...] = (
    ("resting_hr", "Resting HR", (WellnessMetric.RESTING_HR,)),
    ("sleep", "Sleep", (WellnessMetric.SLEEP_DURATION, WellnessMetric.SLEEP_SCORE)),
)
#: Each channel as the summary names it, in the panel's order.
_NAMES: dict[str, str] = {HRV_CHANNEL: "HRV", "resting_hr": "resting HR", "sleep": "sleep"}
#: Why a channel is unscored on the day read (:func:`_unscored`): a reference too short for a band,
#: or fewer than five nights in the last seven.
_NO_HISTORY = "too few nights in the last 4 weeks"
_SHORT_WEEK = "too few nights in the last 7 days"
#: The one statement the panel makes when nothing is outside the range: what it checked.
ALL_CLEAR = "HRV, resting HR and sleep 7-day averages are within your usual range."


def _fmt_sleep(minutes: float) -> str:
    """Hours and minutes with the unit, as every duration on Today reads (m003 UX-002)."""
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}:{m:02d} h"


def _value(metric: WellnessMetric, value: float) -> str:
    """A row's value with its unit: beats a minute, a duration, or a 0-100 sleep score."""
    if metric == WellnessMetric.RESTING_HR:
        return f"{value:.0f} bpm"
    if metric == WellnessMetric.SLEEP_DURATION:
        return _fmt_sleep(value)
    return f"{value:.0f}/100"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _joined(names: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _seven_day_line(flags: list[WellnessFlag]) -> str:
    """A resting HR or sleep row's line from its channel's ``7d_mean`` flags on the day read: each
    metric on its own side of the range, as its level reads, naming the sleep score when the score
    is off (the sleep row's value is the duration)."""
    order = list(PERSISTENT_CHANNELS)
    sides: dict[str, list[str]] = {}
    for flag in sorted(flags, key=lambda f: order.index(f.metric)):
        sides.setdefault(_SIDE[flag.level.split("_")[0]], []).append(flag.metric)
    clauses = []
    for side, metrics in sides.items():
        if metrics == [WellnessMetric.SLEEP_SCORE.value]:
            what = "7-day sleep score"
        else:
            what = "7-day duration and sleep score" if len(metrics) > 1 else "7-day average"
        clauses.append(f"{what} {side} your usual range")
    return "; ".join(clauses)


def _unscored(
    channel: str,
    *,
    read_day: dt.date,
    hrv: HrvTrendSignal | None,
    bands: dict[WellnessMetric, BaselineComputation],
) -> str | None:
    """Why ``channel`` could not be scored on the day read, or None when it was. ``hrv`` is the
    trend on the day read (None: no HRV that night); ``bands`` holds each other channel metric's
    band on the day read, for the metrics observed on it.

    A short reference is "too few nights in the last 4 weeks": under 21 reference nights for the HRV
    trend, under the chronic window's 14 nights for a 7-day mean (both windows are 28 days). Any
    other unscored reading has fewer than five nights in the last seven (``HRV_TREND_MIN_SAMPLES``,
    ``ROLLING_7D_MIN_SAMPLES``)."""
    if channel == HRV_CHANNEL:
        if hrv is None:
            return f"no reading on {day_label(read_day)}"
        if hrv.state not in _HRV_UNSCORED:
            return None
        return _NO_HISTORY if hrv.reference_n < HRV_REFERENCE_COACHING_MIN_SAMPLES else _SHORT_WEEK
    on_day = [band for metric, band in bands.items() if CHANNEL_OF_METRIC[metric] == channel]
    if not on_day:
        return f"no reading on {day_label(read_day)}"
    if any(band.deviation_rolling_7d is not None for band in on_day):
        return None
    return _SHORT_WEEK if any(band.chronic_median is not None for band in on_day) else _NO_HISTORY


def _summary(
    *, as_of: dt.date, read_day: dt.date, adverse: set[str], facts: dict[str, list[str]], all_clear: bool,
) -> str:
    """The panel's sentence: the day read (when it is not ``as_of``), the adverse day's channels,
    each other channel's facts, and :data:`ALL_CLEAR` when ``all_clear``."""
    said: list[str] = [] if read_day == as_of else [f"{latest_caption(read_day, as_of)}."]
    if adverse:
        names = [name for channel, name in _NAMES.items() if channel in adverse]
        every = "both" if len(names) == 2 else "all"
        said.append(f"{_capital(_joined(names))} 7-day averages are {every} outside your usual range.")
    said += [f"{_capital(name)}: {'; '.join(facts[channel])}." for channel, name in _NAMES.items() if facts[channel]]
    if all_clear:
        said.append(ALL_CLEAR)
    return " ".join(said)


def build_readiness(session: Session, *, as_of: dt.date) -> ReadinessView | None:
    """The Overnight panel on ``as_of``, or None when no channel was observed in
    :data:`SHOWN_DAYS`."""
    first_shown = as_of - dt.timedelta(days=SHOWN_DAYS - 1)
    # One fetch: the week summary's flags take these rows rather than reading them again.
    rows = fetch_wellness_observations(
        session, first_shown - dt.timedelta(days=HRV_CONTEXT_DAYS), as_of,
        metrics=[WellnessMetric(metric) for metric in METRIC_CFG],
    )
    readings = {(row.date, row.metric.value): row for row in rows}
    hrv_values = {
        row.date: row.value
        for row in rows
        if row.metric == WellnessMetric.OVERNIGHT_HRV and row.status == WellnessStatus.OBSERVED
        and row.value is not None
    }

    def hrv_on(day: dt.date) -> HrvTrendSignal | None:
        """The HRV trend on ``day``; None when that night has no HRV."""
        return compute_hrv_trend_signal(hrv_values, window_start=day, window_end=day)

    def seen(metric: WellnessMetric, day: dt.date) -> bool:
        if metric == WellnessMetric.OVERNIGHT_HRV:
            return hrv_on(day) is not None
        return baseline_day_value(readings, metric.value, day, as_of) is not None

    bands: dict[tuple[WellnessMetric, dt.date], BaselineComputation] = {}

    def band(metric: WellnessMetric, day: dt.date) -> BaselineComputation:
        if (metric, day) not in bands:
            (bands[metric, day],) = daily_baselines(
                readings, metric.value, [day], today=as_of, cfg=METRIC_CFG[metric.value],
            )
        return bands[metric, day]

    def stale(day: dt.date) -> bool:
        return (as_of - day).days > STALE_DAYS

    window = [as_of - dt.timedelta(days=back) for back in range(STALE_DAYS + 1)]
    channels_on = {day: {CHANNEL_OF_METRIC[m] for m in CHANNEL_OF_METRIC if seen(m, day)} for day in window}
    read_day = next((day for day in window if len(channels_on[day]) == len(_NAMES)), None) or next(
        (day for day in window if channels_on[day]), None,
    )

    def night(metrics: tuple[WellnessMetric, ...]) -> dt.date | None:
        """A row's night: the day read when one of its metrics was observed on it, else its latest
        within SHOWN_DAYS (never after the day read: no day in the window is newer and has one)."""
        if read_day is not None and any(seen(m, read_day) for m in metrics):
            return read_day
        if metrics == (WellnessMetric.OVERNIGHT_HRV,):
            latest = compute_hrv_trend_signal(hrv_values, window_start=first_shown, window_end=as_of)
            return latest.as_of if latest is not None else None
        for back in range(SHOWN_DAYS):
            day = as_of - dt.timedelta(days=back)
            if any(seen(m, day) for m in metrics):
                return day
        return None

    adverse: set[str] = set()
    seven_day: dict[str, list[WellnessFlag]] = {}
    if read_day is not None:
        flags = wellness_flags_for_days(session, read_day, read_day, today=as_of, readings=rows)
        adverse = {persistent_channel(flag) for flag in adverse_wellness_days(flags).get(read_day, [])}
        for flag in flags:
            if flag.basis == "7d_mean":
                seven_day.setdefault(PERSISTENT_CHANNELS[flag.metric][0], []).append(flag)

    metrics: list[ReadinessMetric] = []
    facts: dict[str, list[str]] = {channel: [] for channel in _NAMES}
    off_range: set[str] = set()  # the channels with a 7-day line on the day read
    hrv_night = night((WellnessMetric.OVERNIGHT_HRV,))
    hrv = hrv_on(hrv_night) if hrv_night is not None else None
    if hrv is not None:
        # The figure is the night's HRV, so the row is named "HRV"; its line says where the trend stands.
        metrics.append(ReadinessMetric(
            key="hrv", label="HRV", value=f"{hrv.latest_ms:.0f} ms", sub=HRV_STATE_COPY[hrv.state],
            as_of=hrv.as_of, stale=stale(hrv.as_of), flag="off_range" if HRV_CHANNEL in adverse else None,
        ))
        if hrv.as_of == read_day and hrv.state in _HRV_OFF_RANGE:
            off_range.add(HRV_CHANNEL)
            if HRV_CHANNEL not in adverse:
                facts[HRV_CHANNEL].append(HRV_STATE_COPY[hrv.state])
    for channel, label, row_metrics in _ROWS:
        day = night(row_metrics)
        if day is None:
            continue
        metric = next(m for m in row_metrics if seen(m, day))
        sub = None
        if channel in seven_day:
            sub = _seven_day_line(seven_day[channel])
            off_range.add(channel)
            if channel not in adverse:
                facts[channel].append(sub)
        elif day == read_day:
            adverse_side = PERSISTENT_CHANNELS[metric.value][1]
            if band(metric, day).deviation_chronic in _ONE_NIGHT_BEYOND[adverse_side]:
                sub = f"{day_label(day)}: {_SIDE[adverse_side]} your usual range"
                facts[channel].append(f"one night {_SIDE[adverse_side]} your usual range")
        metrics.append(ReadinessMetric(
            key=channel, label=label, value=_value(metric, band(metric, day).observed_value), sub=sub,
            as_of=day, stale=stale(day), flag="off_range" if channel in adverse else None,
        ))
    if not metrics:
        return None
    if read_day is None:
        newest = max(m.as_of for m in metrics)
        return ReadinessView(metrics=metrics, summary=f"No reading since {day_label(newest)}.", as_of=as_of)

    read_bands = {
        m: band(m, read_day) for m in CHANNEL_OF_METRIC if m != WellnessMetric.OVERNIGHT_HRV and seen(m, read_day)
    }
    unscored = False
    for channel in _NAMES:
        reason = _unscored(channel, read_day=read_day, hrv=hrv if hrv_night == read_day else None, bands=read_bands)
        if reason is not None:
            facts[channel].append(reason)
            unscored = True
    all_clear = not unscored and not off_range
    if all_clear:
        # The all-clear says it of every row, so the HRV row's "within your usual range" line, the
        # only row to carry it, is not said twice (the redesign of 2026-12-02).
        metrics = [m.model_copy(update={"sub": None}) if m.key == "hrv" else m for m in metrics]
    return ReadinessView(
        metrics=metrics, read_day=read_day, as_of=as_of,
        summary=_summary(as_of=as_of, read_day=read_day, adverse=adverse, facts=facts, all_clear=all_clear),
    )
