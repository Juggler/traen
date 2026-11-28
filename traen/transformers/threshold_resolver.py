"""Operational-boundary resolver for the session-intent pipeline.

The upper anchor is FTP, threshold speed, LTHR, or CSS. The lower boundary is
an individual LT1-family anchor when one exists; otherwise it is an explicitly
labelled fixed-fraction proxy. A fixed percentage is never promoted to LT1.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from traen.enums import SportWord

_LOWER_PROXY_FRACTION_POWER = 0.75
_LOWER_PROXY_FRACTION_BIKE_HR = 0.81
_LOWER_PROXY_FRACTION_RUN_HR = 0.85
_LOWER_PROXY_FRACTION_RUN_SPEED = 0.78
_LOWER_PROXY_FRACTION_SWIM = 0.85

LowerBoundaryBasis = Literal["individual_first_threshold_anchor", "fixed_fraction_proxy"]
IntensityMetric = Literal["power", "speed", "heart_rate"]


@dataclass(frozen=True)
class ResolvedThresholds:
    """Resolved operational intensity boundaries with honest provenance."""

    lower_boundary: float
    upper_boundary: float
    metric: IntensityMetric
    sport: SportWord
    upper_source: str
    lower_source: str
    lower_basis: LowerBoundaryBasis


def resolve_thresholds(
    sport: SportWord | str,
    athlete_metrics: dict[str, float | int | None],
    *,
    channels: Collection[IntensityMetric] | None = None,
) -> ResolvedThresholds | None:
    """Resolve operational lower/upper boundaries for a given sport.

    ``channels`` names the intensity metrics the session recorded (``power``, ``speed``,
    ``heart_rate``); a bike or run anchor whose channel it did not record is passed over,
    as if it were not on file. A ride without a power meter by an athlete with an FTP is
    then classified on its HR through ``lthr_bike``, and a run with no speed channel on its
    HR through ``lthr_run``, never on a stream of zeros (BH-18). None, the default, means
    every channel: the caller has no stream to read. A swim's anchor is CSS whatever
    ``channels`` says, because its structure comes from its laps (``detect_bouts``).

    Returns None if no usable threshold data is available.
    """
    if sport == "bike":
        return _resolve_bike(athlete_metrics, channels)
    elif sport == "run":
        return _resolve_run(athlete_metrics, channels)
    elif sport == "swim":
        return _resolve_swim(athlete_metrics)
    return None


def _recorded(channels: Collection[IntensityMetric] | None, metric: IntensityMetric) -> bool:
    return channels is None or metric in channels


def _resolve_lower_boundary(
    *,
    individual_value: float | int | None,
    individual_source: str,
    upper_boundary: float | int,
    proxy_fraction: float,
    upper_source: str,
) -> tuple[float, str, LowerBoundaryBasis]:
    """Use a plausible individual lower anchor, otherwise an explicit proxy.

    Independently selected anchors can become internally inconsistent as they
    age. A lower anchor at or above the upper anchor cannot define a usable
    band, so classification falls back to a labelled fraction instead.
    """
    if individual_value is not None and 0 < individual_value < upper_boundary:
        return float(individual_value), individual_source, "individual_first_threshold_anchor"
    return (
        float(upper_boundary * proxy_fraction),
        f"{upper_source}_fraction_{proxy_fraction:.2f}",
        "fixed_fraction_proxy",
    )


def _resolve_bike(
    metrics: dict[str, float | int | None], channels: Collection[IntensityMetric] | None = None
) -> ResolvedThresholds | None:
    ftp = metrics.get("ftp")
    if ftp and ftp > 0 and _recorded(channels, "power"):
        lower, lower_source, lower_basis = _resolve_lower_boundary(
            individual_value=metrics.get("lt1_power"),
            individual_source="lt1_power",
            upper_boundary=ftp,
            proxy_fraction=_LOWER_PROXY_FRACTION_POWER,
            upper_source="ftp",
        )
        return ResolvedThresholds(
            lower_boundary=lower,
            upper_boundary=ftp,
            metric="power",
            sport="bike",
            upper_source="ftp",
            lower_source=lower_source,
            lower_basis=lower_basis,
        )
    lthr = metrics.get("lthr_bike")
    if lthr and lthr > 0 and _recorded(channels, "heart_rate"):
        return hr_thresholds("bike", lthr)
    return None


def _resolve_run(
    metrics: dict[str, float | int | None], channels: Collection[IntensityMetric] | None = None
) -> ResolvedThresholds | None:
    threshold_speed = metrics.get("threshold_speed")
    if threshold_speed and threshold_speed > 0 and _recorded(channels, "speed"):
        lower, lower_source, lower_basis = _resolve_lower_boundary(
            individual_value=metrics.get("lt1_speed"),
            individual_source="lt1_speed",
            upper_boundary=threshold_speed,
            proxy_fraction=_LOWER_PROXY_FRACTION_RUN_SPEED,
            upper_source="threshold_speed",
        )
        return ResolvedThresholds(
            lower_boundary=lower,
            upper_boundary=threshold_speed,
            metric="speed",
            sport="run",
            upper_source="threshold_speed",
            lower_source=lower_source,
            lower_basis=lower_basis,
        )
    lthr = metrics.get("lthr_run")
    if lthr and lthr > 0 and _recorded(channels, "heart_rate"):
        return hr_thresholds("run", lthr)
    return None


def hr_thresholds(sport: Literal["bike", "run"], lthr: float | int) -> ResolvedThresholds:
    """A ride's or run's heart-rate boundaries on the sport's LTHR: the lower one at the labelled
    proxy fraction (0.81 bike, 0.85 run), there being no individual LT1 heart-rate anchor. The
    stream's heart-rate fallback reads them (:func:`resolve_thresholds`) and so does a summary-only
    session's label (``domain_classifier.classify_summary_average``)."""
    fraction = _LOWER_PROXY_FRACTION_BIKE_HR if sport == "bike" else _LOWER_PROXY_FRACTION_RUN_HR
    return ResolvedThresholds(
        lower_boundary=lthr * fraction,
        upper_boundary=lthr,
        metric="heart_rate",
        sport=sport,
        upper_source=f"lthr_{sport}",
        lower_source=f"lthr_{sport}_fraction_{fraction:.2f}",
        lower_basis="fixed_fraction_proxy",
    )


def _resolve_swim(metrics: dict[str, float | int | None]) -> ResolvedThresholds | None:
    css = metrics.get("css")
    if css and css > 0:
        lower, lower_source, lower_basis = _resolve_lower_boundary(
            individual_value=metrics.get("lt1_swim_speed"),
            individual_source="lt1_swim_speed",
            upper_boundary=css,
            proxy_fraction=_LOWER_PROXY_FRACTION_SWIM,
            upper_source="css",
        )
        return ResolvedThresholds(
            lower_boundary=lower,
            upper_boundary=css,
            metric="speed",
            sport="swim",
            upper_source="css",
            lower_source=lower_source,
            lower_basis=lower_basis,
        )
    return None


def reference_feature_thresholds(thresholds: ResolvedThresholds) -> ResolvedThresholds:
    """Pin k-NN featurization to the fixed proxies used by its reference set."""
    if thresholds.lower_basis == "fixed_fraction_proxy":
        return thresholds
    fractions = {
        ("bike", "power"): _LOWER_PROXY_FRACTION_POWER,
        ("run", "speed"): _LOWER_PROXY_FRACTION_RUN_SPEED,
        ("swim", "speed"): _LOWER_PROXY_FRACTION_SWIM,
    }
    fraction = fractions.get((thresholds.sport, thresholds.metric))
    if fraction is None:
        return thresholds
    return ResolvedThresholds(
        lower_boundary=thresholds.upper_boundary * fraction,
        upper_boundary=thresholds.upper_boundary,
        metric=thresholds.metric,
        sport=thresholds.sport,
        upper_source=thresholds.upper_source,
        lower_source=f"{thresholds.upper_source}_fraction_{fraction:.2f}",
        lower_basis="fixed_fraction_proxy",
    )
