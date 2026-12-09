"""Today's Overnight panel: the latest HRV, resting HR and sleep, read by the week review's rule.

The panel reads one day, the DAY READ: the newest day at most :data:`STALE_DAYS` before ``as_of``
on which all three channels (HRV, resting HR, and sleep by its duration or its score) were
observed; when no day in that window holds all three, the newest one holding any, the others
named as unread. The sync runs every 8 hours, so a night arrives in parts, and one metric in early
must not move the day forward and leave the others unread. The summary dates the day read when it
is not ``as_of``.

Each row is its channel's night on the day read or, when it has none there, its latest within
:data:`SHOWN_DAYS`, which the screen dates (``ReadinessView.read_day``) and greys past
:data:`STALE_DAYS`. The sleep row's value is the duration, or, on a night with no duration, the
sleep score, labelled "Sleep score".

What the panel marks is the week review's reading of the day read, through the week review's own
functions (``week.wellness_flags_for_days``, given the rows the panel already holds, and
``execution_flags``), so the athlete and their Claude never read two answers:

- the day is ADVERSE when ``execution_flags.adverse_wellness_days`` returns it (two channels or
  more persistently off); then each of those channels' rows is marked "Off range";
- every 7-day reading outside the range is a factual line: the HRV trend's state
  (:data:`HRV_STATE_COPY`), or a resting HR or sleep 7-day mean beyond MILD on either side (a week
  summary ``7d_mean`` flag), naming the sleep score when the score is off;
- one night of resting HR or sleep beyond the band on the day read (its chronic deviation strong
  or extreme in the channel's adverse direction, ``wellness_view.PERSISTENT_CHANNELS``) is a
  factual line too, when that channel has no 7-day line; HRV's single nights count only through
  its trend.

The rows carry their figures alone, which the screen sets in one row, so every line is the
summary's (:func:`_summary`, the redesign of 2026-12-02; the lines' wording is unchanged). It says
what was read, never what to do: each channel's lines, each channel it could not score on the day
and why (:func:`_unscored`), and, only when all three were scored and none has a 7-day line, that
the three 7-day averages are within the range. On an adverse day its lines say which way each
channel is off, and for HRV how many days its 7-day average has been out; the marks say which
channels the week review counts.

Every band and the HRV trend's reference leave a recorded illness's days out, as every read of
the baselines does (``wellness_view``'s module docstring, WORKLOG D221): the panel reads the
illness days (``traen.plan.items_read.illness_window``) and hands them in. From the same read it
dates one illness beside the readings (:func:`_illness_line`): an open one ("Ill since Tue 8 Dec"),
or one closed whose nights the 7-day readings still hold ("Ill 8–11 Dec"), also when no night could
be read. A line of what was recorded, never a chip, a mark or advice; the "Off range" rule is
untouched. A role that cannot read the plan store has no line, and nothing fails.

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
    HRV_ILL_CONTEXT_DAYS,
    HRV_REFERENCE_COACHING_MIN_SAMPLES,
    METRIC_CFG,
    PERSISTENT_CHANNELS,
    ROLLING_7D_DAYS,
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
from traen.pages.dashboard._text import day_label, day_span, latest_caption
from traen.plan.items_read import IllnessSpan, illness_window
from traen.schemas.dashboard import ReadinessMetric, ReadinessView

#: A night more than this many days before ``as_of`` is greyed and dated, and is never the day read.
STALE_DAYS = 2
#: How far back a row looks for its channel's latest night.
SHOWN_DAYS = 30

#: The HRV channel's line, one per trend state whose 7-day average is outside the range
#: (``wellness_view.HrvTrendState``). Each says where the 7-day average stands, never what to do.
#: Concern and alarm count endpoints of overlapping 7-day windows, so their days are the
#: average's, not independent nights (E-S183). A reference with no spread is scored against the
#: HRV spread floor, so "unscorable" is no state (toolkit evaluation item 8); a typical trend is
#: the all-clear's (:data:`ALL_CLEAR`), and too few nights is either a short week or a short
#: reference, which the summary says (:func:`_unscored`).
HRV_STATE_COPY: dict[HrvTrendState, str] = {
    "watch_low": "7-day average below your usual range",
    "watch_high": "7-day average above your usual range",
    "concern_candidate": f"7-day average below your usual range for {HRV_CONCERN_STREAK_DAYS} or more days",
    "alarm_candidate": f"7-day average well below your usual range for {HRV_ALARM_STREAK_DAYS} or more days",
}
#: The trend states that leave the HRV channel unscored on a day: too few nights for a trend or a
#: reference (``wellness_view.compute_hrv_trend_signal``).
_HRV_UNSCORED: frozenset[str] = frozenset({"insufficient_data", "provisional"})

#: One night beyond the band, in a channel's adverse direction (``PERSISTENT_CHANNELS``).
_ONE_NIGHT_BEYOND: dict[str, frozenset[str]] = {
    "high": frozenset({DeviationLevel.HIGH_STRONG, DeviationLevel.HIGH_EXTREME}),
    "low": frozenset({DeviationLevel.LOW_STRONG, DeviationLevel.LOW_EXTREME}),
}
#: A level's or a direction's side of the range, by its first word ("high_mild" is above).
_SIDE = {"high": "above", "low": "below"}

#: The rows after HRV's: each channel's key (``execution_flags.CHANNEL_OF_METRIC``), its label and
#: the metrics its value is read from, the first one a night holds (:data:`_LABEL_OF` names a
#: value that is not the channel's first metric).
_ROWS: tuple[tuple[str, str, tuple[WellnessMetric, ...]], ...] = (
    ("resting_hr", "Resting HR", (WellnessMetric.RESTING_HR,)),
    ("sleep", "Sleep", (WellnessMetric.SLEEP_DURATION, WellnessMetric.SLEEP_SCORE)),
)
#: A figure read from a fallback metric is named for it: a sleep score is a score, not a duration.
_LABEL_OF: dict[WellnessMetric, str] = {WellnessMetric.SLEEP_SCORE: "Sleep score"}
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


def _summary(*, as_of: dt.date, read_day: dt.date, facts: dict[str, list[str]], all_clear: bool) -> str:
    """The panel's sentence: the day read (when it is not ``as_of``), each channel's facts, and
    :data:`ALL_CLEAR` when ``all_clear``."""
    said: list[str] = [] if read_day == as_of else [f"{latest_caption(read_day, as_of)}."]
    said += [f"{_capital(name)}: {'; '.join(facts[channel])}." for channel, name in _NAMES.items() if facts[channel]]
    if all_clear:
        said.append(ALL_CLEAR)
    return " ".join(said)


def _illness_line(spans: tuple[IllnessSpan, ...], *, as_of: dt.date, read_day: dt.date | None) -> str | None:
    """The panel's one line on a recorded illness, or None. An open illness is "Ill since <its first
    day>". A closed one is "Ill <first>–<last>" while its last day still sits in the 7-day readings
    the panel reads: the last day is one of the ROLLING_7D_DAYS days that end on the day read (on
    ``as_of`` when no night could be read), so the line goes the day the last ill night leaves the
    7-day means, the readings it could explain. With two, the newest by first day (then id) speaks:
    one dated line, never a list. An onset in words counts no day and has no line; a closing with no
    day counts its onset day alone (``IllnessSpan.counted``)."""
    shown: list[tuple[dt.date, str, str]] = []
    window_start = (read_day or as_of) - dt.timedelta(days=ROLLING_7D_DAYS - 1)
    for span in spans:
        counted = span.counted(as_of)
        if counted is None:
            continue
        first, last = counted
        if span.is_open:
            shown.append((first, span.id, f"Ill since {day_label(first)}"))
        elif last >= window_start:
            said = day_span(first, last, today=as_of)
            shown.append((first, span.id, f"Ill on {said}" if first == last else f"Ill {said}"))
    return max(shown)[2] if shown else None


def build_readiness(session: Session, *, as_of: dt.date) -> ReadinessView | None:
    """The Overnight panel on ``as_of``, or None when no channel was observed in
    :data:`SHOWN_DAYS`."""
    first_shown = as_of - dt.timedelta(days=SHOWN_DAYS - 1)
    # The recorded illnesses' days, which every reference leaves out (the module docstring).
    illness = illness_window(session, first_shown - dt.timedelta(days=HRV_ILL_CONTEXT_DAYS), as_of, today=as_of)
    ill = frozenset(illness.days) if illness is not None else frozenset()
    # One fetch: the week summary's flags take these rows rather than reading them again.
    rows = fetch_wellness_observations(
        session, first_shown - dt.timedelta(days=HRV_ILL_CONTEXT_DAYS if ill else HRV_CONTEXT_DAYS), as_of,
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
        return compute_hrv_trend_signal(hrv_values, window_start=day, window_end=day, ill_days=ill)

    def seen(metric: WellnessMetric, day: dt.date) -> bool:
        if metric == WellnessMetric.OVERNIGHT_HRV:
            return hrv_on(day) is not None
        return baseline_day_value(readings, metric.value, day, as_of) is not None

    bands: dict[tuple[WellnessMetric, dt.date], BaselineComputation] = {}

    def band(metric: WellnessMetric, day: dt.date) -> BaselineComputation:
        if (metric, day) not in bands:
            (bands[metric, day],) = daily_baselines(
                readings, metric.value, [day], today=as_of, cfg=METRIC_CFG[metric.value], ill_days=ill,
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
            latest = compute_hrv_trend_signal(hrv_values, window_start=first_shown, window_end=as_of, ill_days=ill)
            return latest.as_of if latest is not None else None
        for back in range(SHOWN_DAYS):
            day = as_of - dt.timedelta(days=back)
            if any(seen(m, day) for m in metrics):
                return day
        return None

    adverse: set[str] = set()
    seven_day: dict[str, list[WellnessFlag]] = {}
    if read_day is not None:
        flags = wellness_flags_for_days(session, read_day, read_day, today=as_of, readings=rows, ill_days=ill)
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
        # The figure is the night's HRV, so the row is named "HRV"; the sentence says where the trend stands.
        metrics.append(ReadinessMetric(
            key="hrv", label="HRV", value=f"{hrv.latest_ms:.0f} ms",
            as_of=hrv.as_of, stale=stale(hrv.as_of), flag="off_range" if HRV_CHANNEL in adverse else None,
        ))
        if hrv.as_of == read_day and hrv.state in HRV_STATE_COPY:
            off_range.add(HRV_CHANNEL)
            facts[HRV_CHANNEL].append(HRV_STATE_COPY[hrv.state])
    for channel, label, row_metrics in _ROWS:
        day = night(row_metrics)
        if day is None:
            continue
        metric = next(m for m in row_metrics if seen(m, day))
        if channel in seven_day:
            off_range.add(channel)
            facts[channel].append(_seven_day_line(seven_day[channel]))
        elif day == read_day:
            adverse_side = PERSISTENT_CHANNELS[metric.value][1]
            if band(metric, day).deviation_chronic in _ONE_NIGHT_BEYOND[adverse_side]:
                facts[channel].append(f"one night {_SIDE[adverse_side]} your usual range")
        metrics.append(ReadinessMetric(
            key=channel, label=_LABEL_OF.get(metric, label), value=_value(metric, band(metric, day).observed_value),
            as_of=day, stale=stale(day), flag="off_range" if channel in adverse else None,
        ))
    if not metrics:
        return None
    ill_line = _illness_line(illness.spans, as_of=as_of, read_day=read_day) if illness is not None else None
    if read_day is None:
        newest = max(m.as_of for m in metrics)
        return ReadinessView(metrics=metrics, summary=f"No reading since {day_label(newest)}.", as_of=as_of,
                             illness=ill_line)

    read_bands = {
        m: band(m, read_day) for m in CHANNEL_OF_METRIC if m != WellnessMetric.OVERNIGHT_HRV and seen(m, read_day)
    }
    unscored = False
    for channel in _NAMES:
        reason = _unscored(channel, read_day=read_day, hrv=hrv if hrv_night == read_day else None, bands=read_bands)
        if reason is not None:
            facts[channel].append(reason)
            unscored = True
    return ReadinessView(
        metrics=metrics, read_day=read_day, as_of=as_of, illness=ill_line,
        summary=_summary(as_of=as_of, read_day=read_day, facts=facts, all_clear=not unscored and not off_range),
    )
