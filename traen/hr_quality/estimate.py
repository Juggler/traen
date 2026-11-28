"""The estimates: a stretch's heart rate from the same recording's own output (WP47 PR 1 and PR 2; E-S73).

Two methods, both a correction's (``CorrectionMethod``), neither chosen by itself: which one is used follows
the holdout's numbers (``traen corrections holdout``).

**The first, ``estimate_same_output``** (the second science pre-review, section 1; its stored meaning is
unchanged): heart rate is fitted against output on the recording's clean steady seconds, the output delayed by
a first-order lag of ``config.TAU_S`` (E-S63), ``HR = a + b x lagged output``; the stretch is predicted from
its own output through that fit.

**The second, ``estimate_drift_aware``** (the archive-reading review, section 1): ``HR = a + b x lagged output
+ c x (t - t_ref)``, fitted on the same reference seconds only, ``t_ref`` the first of them. **The time term is
held at zero before ``t_ref``**: drift is flat, then rising (E-S65), so a slope fitted on later minutes and run
backwards would read below the true early level. Over a start stretch it therefore reads the level at the
reference's start for the stretch's output; what bias remains is the drift between the stretch and ``t_ref``,
small and positive. A flat or uncertain drift (its 95 % interval contains 0, or is wider than
``DRIFT_MAX_CI_BPM_PER_MIN``) falls back to the first method's form; only a clearly negative one refuses
(:func:`fit_drift_estimate`; :func:`_drift_interval` says how the interval is read). A
variant whose drift starts at ``DRIFT_KNOT_S`` (:func:`fit_drift_variant`) is a sensitivity check the holdout
prints, never a correction's method (``layer.HrCorrectionSpec`` refuses its parameters).

**Both, over a stretch at the start,** rise from the first reading toward the predicted level on the same time
constant (Hunt's model, not a straight line), never starting above the prediction. **The ramp's origin is the
first reading INSIDE the stretch being replaced**, i.e. a reading of the very sensor the correction doubts;
capping it at the prediction keeps a high one from lifting the estimate, but a low one (a dry strap reading low
at first) is taken as the start. The holdout reports the onset's error apart for this reason.

**Their error is unknown until measured** (E-S73: no published method validates either). The first's bias is
expected to be HIGH for an early stretch filled from a later reference, because drift has begun by then
(E-S64, E-S65); the second is built to shrink it.

**Both refuse** (and the correction can then only be ``no_reading``) for: a swim; no power and no
grade-adjusted speed; intervals (heart rate is not at steady state); a low-reading stretch (the true value is
not bounded the same way); a stretch away from the start; under ``ESTIMATE_MIN_REFERENCE_S`` of clean
reference at the stretch's output, or a reference further than ``ESTIMATE_MAX_REFERENCE_GAP_S`` from it. The
reference never reads the recording's onset, a pause, or the ``ONSET_SKIP_S`` after a pause (a new onset; since
PR 2).

What is stored is the parameters, never the values: :func:`estimate_values` recomputes them from the
recording's own output at every transform, so an estimate is a pure function of the recording and its
correction row.
"""

from __future__ import annotations

import math
from enum import StrEnum

import numpy as np
from pydantic import BaseModel, ConfigDict

from traen.enums import SportType
from traen.hr_quality import config
from traen.hr_quality.methods import CorrectionMethod
from traen.hr_quality.series import OutputChannel, RecordingSeries


class EstimateParams(BaseModel):
    """What a correction stores for ``estimate_same_output``: enough to recompute every estimated second."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    output_channel: OutputChannel
    tau_s: float
    #: heart rate = intercept + slope x lagged output, fitted on the reference.
    intercept: float
    slope: float
    #: Where the start ramp begins (bpm), on a stretch at the start; None elsewhere.
    ramp_from_bpm: float | None
    start_s: int
    end_s: int
    #: The reference the fit read: its seconds, its mean output and its mean heart rate.
    reference_s: int
    reference_output: float
    reference_bpm: float


class DriftEstimateParams(BaseModel):
    """What a correction stores for ``estimate_drift_aware``: heart rate = intercept + slope x lagged output +
    drift x max(0, t - drift_from_s), with ``drift_from_s`` the first reference second ``t_ref_s``. The
    sensitivity variant carries ``drift_from_s = DRIFT_KNOT_S`` and is never stored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    output_channel: OutputChannel
    tau_s: float
    intercept: float
    slope: float
    #: The drift the estimate uses (bpm per minute): the fitted one, or 0 where it fell back (``flat``).
    drift_bpm_per_min: float
    #: The drift as fitted, and the half-width of its 95 % interval.
    drift_fitted_bpm_per_min: float
    drift_ci_bpm_per_min: float
    #: True where the fitted drift was flat or uncertain and the estimate fell back to the first method's form
    #: (``a + b x lagged output``, fitted as the first method fits it): "drift-aware (flat)".
    flat: bool
    #: The time term is zero before this second (no extrapolation back into the stretch).
    drift_from_s: int
    #: The first reference second.
    t_ref_s: int
    ramp_from_bpm: float | None
    start_s: int
    end_s: int
    reference_s: int
    reference_output: float
    reference_bpm: float


class EstimateRefusalReason(StrEnum):
    SWIM = "swim"
    NO_OUTPUT = "no_output"
    INTERVALS = "intervals"
    LOW_READING = "low_reading"
    NOT_AT_START = "not_at_start"
    TOO_LITTLE_REFERENCE = "too_little_reference"
    REFERENCE_TOO_FAR = "reference_too_far"
    #: The drift-aware method only: a drift whose whole 95 % interval is below 0.
    DRIFT_NEGATIVE = "drift_negative"


class EstimateRefusal(BaseModel):
    """Why no estimate is defensible here, and the one method that remains."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reason: EstimateRefusalReason
    fallback_method: CorrectionMethod = CorrectionMethod.NO_READING


def lagged(output: list[float | None], tau_s: float) -> list[float | None]:
    """The output through a first-order lag: each second moves toward the output by ``1 - e^(-1/tau)``. It
    starts at the first reading and holds its value across a second without one."""
    step = 1.0 - math.exp(-1.0 / tau_s)
    out: list[float | None] = []
    level: float | None = None
    for value in output:
        if value is not None:
            level = value if level is None else level + (value - level) * step
        out.append(level)
    return out


def _steady_level(output: list[float | None], t: int) -> float | None:
    half = config.STEADY_WINDOW_S // 2
    window = [v for v in output[max(t - half, 0) : t + half] if v is not None]
    if len(window) < half:
        return None
    level = sum(window) / len(window)
    if level <= 0:
        return None
    for i in range(0, len(window), 10):
        part = window[i : i + 10]
        if abs(sum(part) / len(part) - level) > config.STEADY_TOLERANCE * level:
            return None
    return level


class _Reference(BaseModel):
    """The clean steady seconds a fit reads: ``(second, lagged output, heart rate)`` within the gap."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    near: list[tuple[int, float, float]]
    target: float
    lag: list[float | None]


def _reference(
    series: RecordingSeries, *, start_s: int, end_s: int, structure: str | None, low_reading: bool
) -> _Reference | EstimateRefusal:
    """The refusals both methods share, else the reference they fit on."""
    def refuse(reason: EstimateRefusalReason) -> EstimateRefusal:
        return EstimateRefusal(reason=reason)

    if series.sport is SportType.SWIM:
        return refuse(EstimateRefusalReason.SWIM)
    if series.output_channel is None:
        return refuse(EstimateRefusalReason.NO_OUTPUT)
    if structure != "continuous":
        return refuse(EstimateRefusalReason.INTERVALS)
    if low_reading:
        return refuse(EstimateRefusalReason.LOW_READING)
    if start_s > config.PLATEAU_START_WITHIN_S:
        return refuse(EstimateRefusalReason.NOT_AT_START)

    stretch = [v for v in series.output[start_s:end_s] if v is not None]
    if not stretch:
        return refuse(EstimateRefusalReason.NO_OUTPUT)
    target = sum(stretch) / len(stretch)
    lag = lagged(series.output, config.TAU_S)
    restarting = series.restarting(config.ONSET_SKIP_S)
    # Clean steady reference: outside the stretch and its onset, after the start's onset, read, not paused, and
    # not in the restart after a pause (WP47 PR 2: a new onset, like the start's).
    near: list[tuple[int, float, float]] = []  # (second, lagged output, heart rate) within the gap, any output
    same_near = same_far = 0
    for t in range(len(series)):
        if start_s - config.TAU_S * 3 <= t < end_s + config.TAU_S * 3 or t < config.ONSET_SKIP_S:
            continue
        hr, y = series.hr[t], lag[t]
        if hr is None or y is None or restarting[t]:
            continue
        level = _steady_level(series.output, t)
        if level is None:
            continue
        gap = start_s - t if t < start_s else t - end_s
        same = abs(level - target) <= config.STEADY_TOLERANCE * target
        if gap <= config.ESTIMATE_MAX_REFERENCE_GAP_S:
            near.append((t, y, hr))
            same_near += same
        else:
            same_far += same
    if same_near < config.ESTIMATE_MIN_REFERENCE_S:
        if same_near + same_far >= config.ESTIMATE_MIN_REFERENCE_S:
            return refuse(EstimateRefusalReason.REFERENCE_TOO_FAR)
        return refuse(EstimateRefusalReason.TOO_LITTLE_REFERENCE)
    return _Reference(near=near, target=target, lag=lag)


def _fits_slope(ys: list[float]) -> bool:
    """Whether the reference's lagged output spreads enough to fit a slope against it."""
    mean_y = sum(ys) / len(ys)
    var_y = sum((y - mean_y) ** 2 for y in ys) / len(ys)
    return mean_y > 0 and math.sqrt(var_y) / mean_y >= config.ESTIMATE_MIN_OUTPUT_SPREAD


def _ramp_from(series: RecordingSeries, start_s: int, end_s: int, predicted: float) -> float | None:
    """The start ramp's origin on a stretch at the start (the module says why it is capped), else None."""
    if start_s > config.ONSET_SKIP_S:
        return None
    first = next((h for h in series.hr[start_s:end_s] if h is not None), None)
    return predicted if first is None else min(first, predicted)


def fit_estimate(
    series: RecordingSeries,
    *,
    start_s: int,
    end_s: int,
    structure: str | None,
    low_reading: bool = False,
) -> EstimateParams | EstimateRefusal:
    """The first method's parameters for ``[start_s, end_s)``, or why it refuses.

    ``structure`` is the bout detector's verdict (``session_intent.structure``): only ``continuous`` admits an
    estimate. ``low_reading`` says the stretch is a low-reading finding.
    """
    reference = _reference(series, start_s=start_s, end_s=end_s, structure=structure, low_reading=low_reading)
    if isinstance(reference, EstimateRefusal):
        return reference
    return _fit_level(series, reference, start_s=start_s, end_s=end_s)


def _fit_level(series: RecordingSeries, reference: _Reference, *, start_s: int, end_s: int) -> EstimateParams:
    """The first method's fit on ``reference``: heart rate against lagged output."""
    near = [(y, hr) for _t, y, hr in reference.near]
    ys = [y for y, _ in near]
    hrs = [hr for _, hr in near]
    mean_y, mean_hr = sum(ys) / len(ys), sum(hrs) / len(hrs)
    var_y = sum((y - mean_y) ** 2 for y in ys) / len(ys)
    slope = 0.0
    if _fits_slope(ys):
        slope = max(0.0, sum((y - mean_y) * (h - mean_hr) for y, h in near) / len(near) / var_y)
    intercept = mean_hr - slope * mean_y

    ramp_from = _ramp_from(
        series, start_s, end_s, intercept + slope * (reference.lag[start_s] or reference.target)
    )
    return EstimateParams(
        output_channel=series.output_channel,
        tau_s=config.TAU_S,
        intercept=round(intercept, 4),
        slope=round(slope, 6),
        ramp_from_bpm=None if ramp_from is None else round(ramp_from, 2),
        start_s=start_s,
        end_s=end_s,
        reference_s=len(near),
        reference_output=round(mean_y, 2),
        reference_bpm=round(mean_hr, 2),
    )


def _drift_interval(residuals: np.ndarray, xtx_inv: np.ndarray, column: int, parameters: int) -> float:
    """The half-width of the 95 % interval of one least-squares coefficient, in its own unit.

    Per-second residuals are not independent (heart rate wanders slowly), so the ordinary interval would be
    far too narrow at 1 Hz. The residuals' lag-1 autocorrelation ``rho`` (floored at 0) gives an effective
    sample size ``n (1 - rho) / (1 + rho)`` (an AR(1) correction), and the coefficient's variance is inflated
    by ``n / n_eff``. Normal quantile 1.96. One place, so the reviewer can change its form.

    [A: a heuristic. The usual Quenouille-style effective sample size, an engineering approximation with no
    source read for it; at 1 Hz rho is near 0.99, so n_eff is about n / 200 and the interval is wide. The
    science post-review of #814 accepts it as such; fitting on 30-60 s block means is the named alternative.]
    """
    n = len(residuals)
    sigma2 = float(residuals @ residuals) / max(n - parameters, 1)
    centred = residuals - residuals.mean()
    denominator = float(centred @ centred)
    rho = float(centred[1:] @ centred[:-1]) / denominator if denominator > 0 and n > 1 else 0.0
    rho = min(max(rho, 0.0), 0.999)
    n_eff = max(n * (1 - rho) / (1 + rho), parameters + 1.0)
    variance = sigma2 * float(xtx_inv[column, column]) * n / n_eff
    return 1.96 * math.sqrt(max(variance, 0.0))


def _fit_drift(
    series: RecordingSeries, reference: _Reference, *, start_s: int, end_s: int, knot_s: int | None
) -> DriftEstimateParams:
    """The drift fit on ``reference``: the time term from ``knot_s``, or from the first reference second."""
    t_ref = reference.near[0][0]
    drift_from = t_ref if knot_s is None else knot_s
    ts = np.array([t for t, _y, _h in reference.near], dtype=float)
    ys = np.array([y for _t, y, _h in reference.near], dtype=float)
    hrs = np.array([h for _t, _y, h in reference.near], dtype=float)
    columns = [np.ones_like(ts)]
    with_slope = _fits_slope(list(ys))
    if with_slope:
        columns.append(ys)
    columns.append(np.maximum(ts - drift_from, 0.0))
    x = np.column_stack(columns)
    coefficients, *_ = np.linalg.lstsq(x, hrs, rcond=None)
    residuals = hrs - x @ coefficients
    xtx_inv = np.linalg.pinv(x.T @ x)
    intercept = float(coefficients[0])
    slope = float(coefficients[1]) if with_slope else 0.0
    drift_per_s = float(coefficients[-1])
    ci_per_s = _drift_interval(residuals, xtx_inv, x.shape[1] - 1, x.shape[1])
    predicted = intercept + slope * (reference.lag[start_s] or reference.target)
    if start_s > drift_from:
        predicted += drift_per_s * (start_s - drift_from)
    ramp_from = _ramp_from(series, start_s, end_s, predicted)
    return DriftEstimateParams(
        output_channel=series.output_channel,
        tau_s=config.TAU_S,
        intercept=round(intercept, 4),
        slope=round(slope, 6),
        drift_bpm_per_min=round(drift_per_s * 60, 5),
        drift_fitted_bpm_per_min=round(drift_per_s * 60, 5),
        drift_ci_bpm_per_min=round(ci_per_s * 60, 5),
        flat=False,
        drift_from_s=int(drift_from),
        t_ref_s=int(t_ref),
        ramp_from_bpm=None if ramp_from is None else round(ramp_from, 2),
        start_s=start_s,
        end_s=end_s,
        reference_s=len(reference.near),
        reference_output=round(float(ys.mean()), 2),
        reference_bpm=round(float(hrs.mean()), 2),
    )


def fit_drift_estimate(
    series: RecordingSeries,
    *,
    start_s: int,
    end_s: int,
    structure: str | None,
    low_reading: bool = False,
) -> DriftEstimateParams | EstimateRefusal:
    """The drift-aware method's parameters for ``[start_s, end_s)``, or why it refuses (the science post-review
    of #814, replacing PR 2's two refusals). With the fitted drift ``c`` and the half-width ``h`` of its 95 %
    interval:

    - ``c - h > 0`` and ``h <= DRIFT_MAX_CI_BPM_PER_MIN``: the estimate uses ``c``;
    - the interval contains 0 (``|c| <= h``), or ``c > 0`` with ``h`` wider than the bar: it **falls back** to
      ``c = 0``, the first method's form and fit (``flat``): a flat slope is not a reason to refuse;
    - ``c + h < 0``: it refuses (``drift_negative``): heart rate falling at the same output across the reference
      means the reference itself is not steady (carry-over decaying, cooling), and no estimate rests on it.

    Every refusal of the first method is its refusal too."""
    reference = _reference(series, start_s=start_s, end_s=end_s, structure=structure, low_reading=low_reading)
    if isinstance(reference, EstimateRefusal):
        return reference
    params = _fit_drift(series, reference, start_s=start_s, end_s=end_s, knot_s=None)
    c, h = params.drift_fitted_bpm_per_min, params.drift_ci_bpm_per_min
    if c + h < 0:
        return EstimateRefusal(reason=EstimateRefusalReason.DRIFT_NEGATIVE)
    if abs(c) <= h or h > config.DRIFT_MAX_CI_BPM_PER_MIN:
        level = _fit_level(series, reference, start_s=start_s, end_s=end_s)
        return params.model_copy(update={
            "intercept": level.intercept, "slope": level.slope, "ramp_from_bpm": level.ramp_from_bpm,
            "drift_bpm_per_min": 0.0, "flat": True,
        })
    return params


def fit_drift_variant(
    series: RecordingSeries, *, start_s: int, end_s: int, structure: str | None = "continuous"
) -> DriftEstimateParams | EstimateRefusal:
    """The sensitivity variant: drift held flat until ``DRIFT_KNOT_S`` (E-S65's 10-20 min, an assumption the
    data cannot test). The holdout prints it beside the method; no correction can carry it, and it does not
    apply the drift refusals (it is read, never chosen)."""
    reference = _reference(series, start_s=start_s, end_s=end_s, structure=structure, low_reading=False)
    if isinstance(reference, EstimateRefusal):
        return reference
    return _fit_drift(series, reference, start_s=start_s, end_s=end_s, knot_s=config.DRIFT_KNOT_S)


def estimate_values(params: EstimateParams | DriftEstimateParams, output: list[float | None]) -> list[float]:
    """The estimated heart rate of every second of ``[start_s, end_s)``, from the recording's own output."""
    lag = lagged(output, params.tau_s)
    fallback = params.reference_output
    drift = isinstance(params, DriftEstimateParams)
    values: list[float] = []
    first_predicted: float | None = None
    for t in range(params.start_s, params.end_s):
        y = lag[t] if t < len(lag) and lag[t] is not None else fallback
        predicted = params.intercept + params.slope * y
        if drift:
            predicted += params.drift_bpm_per_min / 60.0 * max(0, t - params.drift_from_s)
        if params.ramp_from_bpm is not None:
            if first_predicted is None:
                first_predicted = predicted
            predicted += (params.ramp_from_bpm - first_predicted) * math.exp(-(t - params.start_s) / params.tau_s)
        values.append(predicted)
    return values
