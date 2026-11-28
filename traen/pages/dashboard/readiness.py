"""Readiness panel for Today — latest observed HRV, resting HR, and sleep.

These wellness signals are shown with data-driven deviation flags. Modeled load
balance (TSB) deliberately stays in Load & Fitness: presenting it as readiness
or "form" would imply a universal physiological interpretation it does not have.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.analytics.wellness_view import DeviationLevel, HrvTrendState, get_wellness_view
from traen.schemas.dashboard import ReadinessMetric, ReadinessView

_CAUTION_LOW = {DeviationLevel.LOW_STRONG, DeviationLevel.LOW_EXTREME}
_CAUTION_HIGH = {DeviationLevel.HIGH_STRONG, DeviationLevel.HIGH_EXTREME}

#: The HRV trend card's line under the value, one per state the trend can be in
#: (``wellness_view.HrvTrendState``), no more: a reference with no spread is scored
#: against the HRV spread floor, so "unscorable" is no state (toolkit evaluation item 8).
HRV_STATE_COPY: dict[HrvTrendState, str] = {
    "insufficient_data": "not enough history",
    "provisional": "baseline building",
    "typical": "within usual range",
    "watch_low": "watching a low trend",
    "watch_high": "watching a high trend",
    "concern_candidate": "low trend · check context",
    "alarm_candidate": "sustained low · check context",
}


def _fmt_sleep(minutes: float) -> str:
    """Hours and minutes with the unit, as every duration on Today reads (m003 UX-002)."""
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}:{m:02d} h"


def _latest(wv, metric: str):
    """(value, date, deviation_chronic) for the latest observed day, or None."""
    if wv is None:
        return None
    for day in reversed(wv.days):
        mb = day.baselines.get(metric)
        if mb is not None and mb.observed_value is not None:
            return mb.observed_value, day.date, mb.deviation_chronic
    return None


def _summary(metrics: list[ReadinessMetric]) -> str:
    # A stale reading shows with its date and no chip (ReadinessPanel), so it is not counted here.
    cautions = [m for m in metrics if m.flag == "caution" and not m.stale]
    if not cautions:
        return "No recovery signal needs attention."
    hrv_low = any(m.key == "hrv" for m in cautions)
    other_labels = [m.label for m in cautions if m.key != "hrv"]
    if hrv_low and not other_labels:
        return "HRV is trending low; check sleep, symptoms, and session feel."
    if hrv_low:
        return f"HRV and {' and '.join(other_labels)} align; recovery deserves attention."
    return f"{' and '.join(other_labels)} flagged."


def build_readiness(session: Session, *, as_of: dt.date) -> ReadinessView | None:
    wv = get_wellness_view(
        session, days=30, end_date=as_of,
        metrics=["overnight_hrv", "resting_hr", "sleep_duration"],
    )
    metrics: list[ReadinessMetric] = []

    def is_stale(d: dt.date) -> bool:
        return (as_of - d).days > 2

    hrv_signal = wv.hrv_trend if wv is not None else None
    if hrv_signal is not None:
        metrics.append(ReadinessMetric(
            key="hrv",
            label="HRV trend",
            value=f"{hrv_signal.latest_ms:.0f} ms",
            sub=HRV_STATE_COPY[hrv_signal.state],
            as_of=hrv_signal.as_of,
            stale=is_stale(hrv_signal.as_of),
            flag=(
                "caution"
                if hrv_signal.state in {"concern_candidate", "alarm_candidate"}
                else "normal"
            ),
        ))
    rhr = _latest(wv, "resting_hr")
    if rhr:
        v, d, dev = rhr
        metrics.append(ReadinessMetric(
            key="resting_hr", label="Resting HR", value=f"{v:.0f} bpm", as_of=d, stale=is_stale(d),
            flag="caution" if dev in _CAUTION_HIGH else "normal"))
    sleep = _latest(wv, "sleep_duration")
    if sleep:
        v, d, dev = sleep
        metrics.append(ReadinessMetric(
            key="sleep", label="Sleep", value=_fmt_sleep(v), as_of=d, stale=is_stale(d),
            flag="caution" if dev in _CAUTION_LOW else "normal"))

    if not metrics:
        return None
    return ReadinessView(metrics=metrics, summary=_summary(metrics), as_of=as_of)
