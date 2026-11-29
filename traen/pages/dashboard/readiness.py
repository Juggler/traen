"""Today's Overnight panel: the latest HRV, resting HR and sleep, read by the week review's rule.

Each row is a channel's latest observed night within :data:`SHOWN_DAYS`: the HRV trend with a line
for its state (:data:`HRV_STATE_COPY`), resting HR, and sleep duration. A night more than
:data:`STALE_DAYS` old is greyed and dated, and the screen shows no chip on it.

What the panel marks is the week review's reading of one day, through the week review's own
functions, so the athlete and their Claude never read two answers. The day read is the latest one
on or before ``as_of`` with an observed night, at most :data:`STALE_DAYS` back: the sync runs every
8 hours, so last night may not be in yet, and the summary dates the day when it is not ``as_of``.
Its flags are the week summary's (``week.wellness_flags_for_days``), and

- the day is ADVERSE when ``execution_flags.adverse_wellness_days`` returns it (two channels or
  more persistently off); then each of those channels' rows carries the "Off range" chip;
- one persistent channel alone (``execution_flags.persistent_channel``) is a factual line under
  its row's label and no chip. The sleep row's line names the sleep score when the score is what
  is off, since the row's value is the duration;
- one night beyond the band (its chronic deviation strong or extreme in the channel's adverse
  direction, ``wellness_view.PERSISTENT_CHANNELS``) is a dated, factual line and no chip.

The summary says what was read, never what to do: the channels outside the range, a night outside
it, each channel it could not score on the day (too little history, or no reading), and the
all-clear only when all three were scored and nothing is outside the range.

The two-channel count is a heuristic, not a validated threshold (E-S183): no single marker
detects overreaching (E-S184), and the count's 1-3 % of days is a noise-only simulated rate
(E-S180). How often one persistent channel alone shows on a real athlete's days is unmeasured.

Modeled load balance (TSB) stays in Load & Fitness: presenting it, or this composite of HRV,
resting HR and sleep, as readiness or "form" would imply a universal physiological
interpretation neither has.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Mapping

from sqlalchemy.orm import Session

from traen.analytics.execution_flags import (
    CHANNEL_OF_METRIC,
    HRV_CHANNEL,
    adverse_wellness_days,
    persistent_channel,
)
from traen.analytics.week import wellness_flags_for_days
from traen.analytics.wellness_view import (
    HRV_ALARM_STREAK_DAYS,
    HRV_CONCERN_STREAK_DAYS,
    HRV_CONTEXT_DAYS,
    METRIC_CFG,
    PERSISTENT_CHANNELS,
    BaselineComputation,
    DeviationLevel,
    HrvTrendSignal,
    HrvTrendState,
    WellnessReading,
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
#: average's, not independent nights (E-S183).
HRV_STATE_COPY: dict[HrvTrendState, str] = {
    "insufficient_data": "not enough history",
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
#: The trend states whose 7-day average is outside the range: off an adverse day, the summary
#: names HRV with its row's line.
_HRV_OFF_RANGE: frozenset[str] = frozenset({"watch_low", "watch_high", "concern_candidate", "alarm_candidate"})

#: One night beyond the band, in a channel's adverse direction (``PERSISTENT_CHANNELS``).
_ONE_NIGHT_BEYOND: dict[str, frozenset[str]] = {
    "high": frozenset({DeviationLevel.HIGH_STRONG, DeviationLevel.HIGH_EXTREME}),
    "low": frozenset({DeviationLevel.LOW_STRONG, DeviationLevel.LOW_EXTREME}),
}
_SIDE = {"high": "above", "low": "below"}

#: The rows after HRV's: each channel's key (``execution_flags.CHANNEL_OF_METRIC``), its label and
#: the metric the row's value is.
_ROWS: tuple[tuple[str, str, WellnessMetric], ...] = (
    ("resting_hr", "Resting HR", WellnessMetric.RESTING_HR),
    ("sleep", "Sleep", WellnessMetric.SLEEP_DURATION),
)
#: Each channel as the summary names it, in the panel's order.
_NAMES: dict[str, str] = {HRV_CHANNEL: "HRV", "resting_hr": "resting HR", "sleep": "sleep"}


def _fmt_sleep(minutes: float) -> str:
    """Hours and minutes with the unit, as every duration on Today reads (m003 UX-002)."""
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}:{m:02d} h"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _joined(names: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _latest_night(readings: Mapping[tuple[dt.date, str], WellnessReading], metric: WellnessMetric,
                  as_of: dt.date) -> dt.date | None:
    """The latest day within :data:`SHOWN_DAYS` that ``metric`` was observed on, or None."""
    for back in range(SHOWN_DAYS):
        day = as_of - dt.timedelta(days=back)
        if baseline_day_value(readings, metric.value, day, as_of) is not None:
            return day
    return None


def _seven_day_line(channel: str, metrics: set[str]) -> str:
    """The line a persistently-off resting HR or sleep row carries: its 7-day mean's side of the
    range, naming the sleep score when the score is what is off (the sleep row's value is the
    duration)."""
    if channel == "sleep" and metrics == {WellnessMetric.SLEEP_SCORE.value}:
        return "7-day sleep score below your usual range"
    if channel == "sleep" and len(metrics) > 1:
        return "7-day duration and score below your usual range"
    (metric,) = metrics
    return f"7-day average {_SIDE[PERSISTENT_CHANNELS[metric][1]]} your usual range"


def _unscored(
    channel: str,
    *,
    read_day: dt.date,
    hrv: HrvTrendSignal | None,
    nights: dict[WellnessMetric, dt.date | None],
    bands: dict[WellnessMetric, BaselineComputation],
) -> str | None:
    """Why ``channel`` could not be scored on the day read, or None when it was: the HRV trend in
    a state with too little history, or no 7-day mean of the channel's metrics the band could
    score (``BaselineComputation.deviation_rolling_7d``)."""
    no_reading = f"no reading on {day_label(read_day)}"
    if channel == HRV_CHANNEL:
        if hrv is None or hrv.as_of != read_day:
            return no_reading
        return "not enough history" if hrv.state in _HRV_UNSCORED else None
    on_day = [m for m, ch in CHANNEL_OF_METRIC.items() if ch == channel and nights.get(m) == read_day]
    if not on_day:
        return no_reading
    return None if any(bands[m].deviation_rolling_7d is not None for m in on_day) else "not enough history"


def _summary(*, as_of: dt.date, read_day: dt.date, adverse: set[str], facts: dict[str, list[str]]) -> str:
    """The panel's sentence: the day read (when it is not ``as_of``), the adverse day's channels,
    then each other channel's facts, and the all-clear only when there is nothing else to say."""
    said: list[str] = []
    if adverse:
        names = [name for channel, name in _NAMES.items() if channel in adverse]
        every = "both" if len(names) == 2 else "all"
        said.append(f"{_capital(_joined(names))} 7-day averages are {every} outside your usual range.")
    said += [f"{_capital(name)}: {'; '.join(facts[channel])}." for channel, name in _NAMES.items() if facts[channel]]
    dated = [] if read_day == as_of else [f"{latest_caption(read_day, as_of)}."]
    return " ".join(dated + (said or ["No overnight signal is outside your usual range."]))


def build_readiness(session: Session, *, as_of: dt.date) -> ReadinessView | None:
    """The Overnight panel on ``as_of``, or None when no channel was observed in
    :data:`SHOWN_DAYS`."""
    first_shown = as_of - dt.timedelta(days=SHOWN_DAYS - 1)
    rows = fetch_wellness_observations(
        session, first_shown - dt.timedelta(days=HRV_CONTEXT_DAYS), as_of, metrics=list(CHANNEL_OF_METRIC),
    )
    readings = {(row.date, row.metric.value): row for row in rows}
    hrv = compute_hrv_trend_signal(
        {
            row.date: row.value
            for row in rows
            if row.metric == WellnessMetric.OVERNIGHT_HRV
            and row.status == WellnessStatus.OBSERVED
            and row.value is not None
        },
        window_start=first_shown,
        window_end=as_of,
    )
    nights: dict[WellnessMetric, dt.date | None] = {
        metric: (hrv.as_of if hrv is not None else None) if metric == WellnessMetric.OVERNIGHT_HRV
        else _latest_night(readings, metric, as_of)
        for metric in CHANNEL_OF_METRIC
    }
    observed = [day for day in nights.values() if day is not None]
    if not observed:
        return None
    newest = max(observed)
    bands = {
        metric: daily_baselines(readings, metric.value, [day], today=as_of, cfg=METRIC_CFG[metric.value])[0]
        for metric, day in nights.items()
        if metric != WellnessMetric.OVERNIGHT_HRV and day is not None
    }

    def stale(day: dt.date) -> bool:
        return (as_of - day).days > STALE_DAYS

    read_day = None if stale(newest) else newest
    persistent: dict[str, set[str]] = {}
    adverse: set[str] = set()
    if read_day is not None:
        flags = wellness_flags_for_days(session, read_day, read_day, today=as_of)
        for flag in flags:
            if (channel := persistent_channel(flag)) is not None:
                persistent.setdefault(channel, set()).add(flag.metric)
        adverse = {persistent_channel(flag) for flag in adverse_wellness_days(flags).get(read_day, [])}

    metrics: list[ReadinessMetric] = []
    facts: dict[str, list[str]] = {channel: [] for channel in _NAMES}
    if hrv is not None:
        metrics.append(ReadinessMetric(
            key="hrv", label="HRV trend", value=f"{hrv.latest_ms:.0f} ms", sub=HRV_STATE_COPY[hrv.state],
            as_of=hrv.as_of, stale=stale(hrv.as_of), flag="off_range" if HRV_CHANNEL in adverse else None,
        ))
        if hrv.as_of == read_day and hrv.state in _HRV_OFF_RANGE and HRV_CHANNEL not in adverse:
            facts[HRV_CHANNEL].append(HRV_STATE_COPY[hrv.state])
    for channel, label, metric in _ROWS:
        day = nights[metric]
        if day is None:
            continue
        side = PERSISTENT_CHANNELS[metric.value][1]
        sub = None
        if channel in persistent:
            sub = _seven_day_line(channel, persistent[channel])
            if channel not in adverse:
                facts[channel].append(sub)
        elif not stale(day) and bands[metric].deviation_chronic in _ONE_NIGHT_BEYOND[side]:
            sub = f"{day_label(day)}: {_SIDE[side]} your usual range"
            facts[channel].append(f"one night {_SIDE[side]} your usual range")
        night = bands[metric].observed_value
        metrics.append(ReadinessMetric(
            key=channel, label=label, sub=sub, as_of=day, stale=stale(day),
            value=f"{night:.0f} bpm" if metric == WellnessMetric.RESTING_HR else _fmt_sleep(night),
            flag="off_range" if channel in adverse else None,
        ))
    if not metrics:
        return None
    if read_day is None:
        return ReadinessView(metrics=metrics, summary=f"No reading since {day_label(newest)}.", as_of=as_of)
    for channel in _NAMES:
        reason = _unscored(channel, read_day=read_day, hrv=hrv, nights=nights, bands=bands)
        if reason is not None:
            facts[channel].append(reason)
    return ReadinessView(
        metrics=metrics, summary=_summary(as_of=as_of, read_day=read_day, adverse=adverse, facts=facts),
        as_of=as_of,
    )
