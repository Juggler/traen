"""The threshold, body-weight and W/kg measure printers, and the value models every printer shares.

Below ``traen.analytics.plan_measures`` (which re-uses them in its dispatcher and stamp) so that a
page may print a W/kg the way the stamp does without importing the whole set of printers: the
Profile (``traen.pages.dashboard.profile``) imports this module, and the stored pages may not
reach the check-in tables the answers printer reads (``page-cache-reads``). The definitions are the
science reviewer's (``science/evidence.md``); each printer's docstring names its entries.
"""

from __future__ import annotations

import datetime as dt
import statistics
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.schemas.plan_items import BodyWeightMeasure, ThresholdMeasure, WPerKgMeasure

_CFG = ConfigDict(extra="forbid", frozen=True)


class MeasureValue(BaseModel):
    """One printed measure. ``available`` is false when the number cannot be printed, and
    ``missing`` then says why in words; a value never stands in for a missing one."""

    model_config = _CFG

    available: bool
    missing: str | None = None


class ThresholdValue(MeasureValue):
    measure: Literal["threshold"] = "threshold"
    anchor: str
    #: The anchor's one status word (``current``, ``provisional``, ``stale``, ``unsupported``).
    standing: str
    value: float | None = None
    unit: str | None = None
    display_value: str | None = None
    display_unit: str | None = None
    source_date: dt.date | None = None
    source_type: str | None = None
    protocol_id: str | None = None
    staleness_band: str | None = None


class DatedReading(BaseModel):
    model_config = _CFG

    value: float
    day: dt.date


BODY_WEIGHT_SOURCE = "Garmin body composition (scale or manual entry)"


class WeightWindow(BaseModel):
    model_config = _CFG

    mean_kg: float | None = None
    n: int = 0
    first_reading: dt.date | None = None
    last_reading: dt.date | None = None
    starts_on: dt.date
    ends_on: dt.date
    source: str = BODY_WEIGHT_SOURCE


class BodyWeightValue(MeasureValue):
    measure: Literal["body_weight"] = "body_weight"
    window: WeightWindow
    latest: DatedReading | None = None


class DeclaredWeight(BaseModel):
    """The athlete's declared weight (a standing fact's ``declares``), never a measured one, with the
    day it was said: ``label`` is "declared <day>" or "declared, date not stated" (E-S126, E-S127)."""

    model_config = _CFG

    kg: float
    declared_on: dt.date | None = None
    label: str


class WPerKgValue(MeasureValue):
    measure: Literal["w_per_kg"] = "w_per_kg"
    anchor: str
    w_per_kg: float | None = None
    threshold: ThresholdValue
    weight: WeightWindow | None = None
    #: With no reading in the week to the test: the nearest measured one, and the declared weight.
    nearest_reading: DatedReading | None = None
    declared: DeclaredWeight | None = None


def wellness_readings(session: Session, metric: str, *, days: int, end: dt.date) -> dict[dt.date, float]:
    """The observed readings of one metric over ``days`` days to ``end``, by day: a day still
    running (``partial_day``) is no reading."""
    from traen.analytics.wellness_view import BaselineStatus, get_wellness_view

    view = get_wellness_view(session, days=days, metrics=[metric], end_date=end)
    if view is None:
        return {}
    out: dict[dt.date, float] = {}
    for day in view.days:
        baseline = day.baselines.get(metric)
        if baseline is None or baseline.observed_value is None or baseline.status == BaselineStatus.PARTIAL_DAY:
            continue
        out[day.date] = float(baseline.observed_value)
    return out


def print_threshold(session: Session, ref: ThresholdMeasure, *, on: dt.date) -> ThresholdValue:
    """One anchor as the selection pipeline stands behind it on ``on`` (``anchor_statuses``; the
    LT1 anchors included, a proxy never: it is no anchor). An anchor with no candidate prints its
    standing and no value."""
    from traen.analytics.threshold_state.status import anchor_statuses
    from traen.analytics.threshold_state.vocabulary import anchor_for
    from traen.analytics.zones_view import normalise_as_of

    anchor = anchor_for(ref.anchor)
    standing = anchor_statuses(session, as_of=normalise_as_of(on), anchor_ids=[anchor]).get(anchor)
    selected = standing.anchor if standing is not None else None
    status = standing.status.value if standing is not None else "unsupported"
    if selected is None or selected.value is None:
        return ThresholdValue(
            available=False, missing=f"no {ref.anchor} selected: {status}", anchor=ref.anchor, standing=status,
        )
    return ThresholdValue(
        available=True, anchor=ref.anchor, standing=status, value=selected.value, unit=selected.unit,
        display_value=selected.display_value, display_unit=selected.display_unit,
        source_date=selected.source_date,
        source_type=selected.source_type.value if selected.source_type is not None else None,
        protocol_id=selected.protocol_id,
        staleness_band=selected.staleness_band.value if selected.staleness_band is not None else None,
    )


def _weight_window(session: Session, end: dt.date) -> tuple[WeightWindow, float | None]:
    """The 7-day mean of the observed weight ending on ``end`` (7 calendar days counting ``end``, the
    window ``rolling_7d_mean`` uses), computed from the observed readings themselves, n their count,
    with the first and last reading's day; a mean at any n of 1 or more, the n shows how many
    (E-S85). Returns the printed window (its mean rounded) and the unrounded mean a ratio divides by."""
    start = end - dt.timedelta(days=6)
    readings = {d: v for d, v in wellness_readings(session, "weight", days=7, end=end).items() if start <= d <= end}
    mean = statistics.fmean(readings.values()) if readings else None
    window = WeightWindow(
        mean_kg=round(mean, 2) if mean is not None else None, n=len(readings),
        first_reading=min(readings) if readings else None, last_reading=max(readings) if readings else None,
        starts_on=start, ends_on=end,
    )
    return window, mean


#: How far the weight printers look for a reading outside the week: the latest one on or before the
#: day for body weight, the nearest to the test day for W/kg (E-S104; J).
NEAREST_WEIGHT_DAYS = 365


def print_body_weight(session: Session, ref: BodyWeightMeasure, *, on: dt.date) -> BodyWeightValue:
    """The 7-day mean of the observed weight ending on ``on`` with its n and reading days, and the
    latest single reading on or before ``on`` over the 365 days with its day, so a week with none
    still shows the last weight. The declared weight is never this measure (E-S85)."""
    window, _ = _weight_window(session, on)
    readings = wellness_readings(session, "weight", days=NEAREST_WEIGHT_DAYS, end=on)
    latest_day = max(readings) if readings else None
    return BodyWeightValue(
        available=window.n > 0, missing=None if window.n else "no weight reading in the 7 days",
        window=window,
        latest=DatedReading(value=readings[latest_day], day=latest_day) if latest_day is not None else None,
    )


def declared_weight(session: Session) -> DeclaredWeight | None:
    """The standing fact that declares ``weight_kg`` with the latest ``said_on``
    (``traen.plan.items_read.declared_values``), labelled with its day, or None."""
    from traen.plan.items_read import declared_values

    found = declared_values(session).get("weight_kg")
    if found is None or found.name != "weight_kg":
        return None
    day = found.said_on
    return DeclaredWeight(kg=float(found.value), declared_on=day,
                          label=f"declared {day.isoformat()}" if day else "declared, date not stated")


def w_per_kg_text(ratio: float) -> str:
    """A W/kg as every reader prints it: two decimals, the precision power-profile tables quote
    ("3.87 W/kg"), on the Profile, the Plan page and the brief alike."""
    return f"{ratio:.2f} W/kg"


def print_w_per_kg(session: Session, ref: WPerKgMeasure, *, on: dt.date) -> WPerKgValue:
    """The selected threshold (``print_threshold``) over the 7-day mean of measured weight ending
    on the threshold's own source day, with both stamps; never today's weight under an old test,
    never the declared weight unlabelled. The ratio divides by the unrounded mean and is rounded
    only when printed. With no reading in that week: no ratio, the nearest measured reading to the
    source day within 365 days either side (and not after ``on``) with its day, and the declared
    weight labelled "declared <day>" or "declared, date not stated" (E-S85, E-S29, E-S89, E-S104)."""
    threshold = print_threshold(session, ThresholdMeasure(measure="threshold", anchor=ref.anchor), on=on)
    if not threshold.available or threshold.source_date is None:
        return WPerKgValue(available=False, missing=threshold.missing or "the threshold has no source day",
                           anchor=ref.anchor, threshold=threshold)
    source = threshold.source_date
    window, mean = _weight_window(session, source)
    if mean:
        return WPerKgValue(
            available=True, anchor=ref.anchor, threshold=threshold, weight=window,
            w_per_kg=round(threshold.value / mean, 2),
        )
    end = min(source + dt.timedelta(days=NEAREST_WEIGHT_DAYS), on)
    first = source - dt.timedelta(days=NEAREST_WEIGHT_DAYS)
    readings = wellness_readings(session, "weight", days=(end - first).days + 1, end=end) if end >= first else {}
    nearest_day = min(readings, key=lambda d: (abs((d - source).days), d)) if readings else None
    return WPerKgValue(
        available=False, missing=f"no weight reading in the 7 days to {source.isoformat()}",
        anchor=ref.anchor, threshold=threshold, weight=window,
        nearest_reading=DatedReading(value=readings[nearest_day], day=nearest_day) if nearest_day else None,
        declared=declared_weight(session),
    )


