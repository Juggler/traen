"""32-dim physiological feature vector for k-NN intent classification.

All features are computed on intensity normalized to sport-specific
threshold. The vector layout is fixed and shared between reference set
generation and query-time classification — any change requires regenerating
the reference sets.
"""

from __future__ import annotations

import numpy as np

from traen.transformers.bout_detector import BoutDetectorResult
from traen.transformers.threshold_resolver import ResolvedThresholds

FEATURE_DIM = 32

# Histogram bin edges on intensity / LT2. Aligned to physiological zones.
_HIST_EDGES = np.array([0.0, 0.50, 0.65, 0.75, 0.82, 0.88, 0.95, 1.02, 1.08, 1.15, 1.25, 10.0])
assert len(_HIST_EDGES) - 1 == 11  # 11 bins


def extract_features(
    *,
    stream: list[float] | np.ndarray,
    bout_result: BoutDetectorResult,
    thresholds: ResolvedThresholds,
    total_duration_s: int,
    hr_pace_decoupling: float = 0.0,
    load_score: float = 0.0,
    is_hr_fallback: bool = False,
    observed: list[bool] | None = None,
) -> np.ndarray:
    """Produce a 32-dim feature vector for one session.

    Layout (indices inclusive):
      0-10   intensity histogram (11 bins, sum=1)
      11-14  intensity percentiles (p50, p90, p95, p99)
      15-22  bout structure (8 scalars)
      23-26  session shape (4 scalars)
      27-31  physiological strain (5 scalars)

    ``load_score`` is 0 for a swim: its load is its clock times one rate, and the references'
    load column is constant zero.

    ``observed`` marks the stream's readings. A second without one — pause-fill, a
    sensor dropout, a hole the watch never filled — leaves the histogram, the
    percentiles and the stream-shape features instead of reading as time at zero
    intensity (BH-46, in part). The bout features are the bout detector's, which reads
    the gaps itself (``detect_bouts``' masks).
    """
    if observed is not None:
        stream = [value for value, ok in zip(stream, observed, strict=True) if ok]
    arr = np.asarray(stream, dtype=np.float64)
    if arr.size == 0:
        return np.zeros(FEATURE_DIM, dtype=np.float64)

    upper = thresholds.upper_boundary or 1.0
    normalized = arr / upper

    vec = np.zeros(FEATURE_DIM, dtype=np.float64)

    # --- 0-10: histogram ---
    hist, _ = np.histogram(normalized, bins=_HIST_EDGES)
    total = hist.sum()
    if total > 0:
        vec[0:11] = hist / total
    else:
        vec[0:11] = 0.0

    # --- 11-14: percentiles ---
    vec[11] = np.percentile(normalized, 50)
    vec[12] = np.percentile(normalized, 90)
    vec[13] = np.percentile(normalized, 95)
    vec[14] = np.percentile(normalized, 99)

    # --- 15-22: bout structure ---
    work_bouts = bout_result.work_bouts
    n_bouts = len(work_bouts)
    work_durations = (
        np.array([b.duration_seconds for b in work_bouts], dtype=np.float64) if work_bouts else np.array([0.0])
    )
    vec[15] = float(n_bouts)
    vec[16] = float(work_durations.mean())
    vec[17] = float(work_durations.std())
    vec[18] = float(work_durations.max())
    # Rest bouts = gaps between work bouts (within stripped main set)
    rest_durations = _rest_durations(work_bouts)
    vec[19] = float(np.mean(rest_durations)) if rest_durations else 0.0
    total_work_s = float(work_durations.sum())
    total_rest_s = float(sum(rest_durations))
    vec[20] = total_work_s / max(total_rest_s, 1.0)
    vec[21] = total_work_s / max(total_duration_s, 1)
    vec[22] = _longest_stretch_above(normalized, 1.05)

    # --- 23-26: session shape ---
    vec[23] = np.log1p(total_duration_s)
    vec[24] = _first_vs_last_third_ratio(normalized)
    vec[25] = float(normalized.std() / max(normalized.mean(), 1e-6))
    vec[26] = float(n_bouts)  # plateau count ≈ bout count (bout detector handles this)

    # --- 27-31: strain ---
    vec[27] = float(hr_pace_decoupling) if hr_pace_decoupling is not None else 0.0
    vec[28] = float(_seconds_above(normalized, thresholds.lower_boundary / upper))
    vec[29] = float(_seconds_above(normalized, 1.0))
    vec[30] = np.log1p(max(load_score, 0.0)) if load_score is not None else 0.0
    vec[31] = 1.0 if is_hr_fallback else 0.0

    return vec


def _rest_durations(work_bouts) -> list[float]:
    if len(work_bouts) < 2:
        return []
    return [float(work_bouts[i + 1].start_sec - work_bouts[i].end_sec) for i in range(len(work_bouts) - 1)]


def _longest_stretch_above(arr: np.ndarray, threshold: float) -> float:
    above = arr >= threshold
    if not above.any():
        return 0.0
    longest = 0
    current = 0
    for v in above:
        if v:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return float(longest)


def _seconds_above(arr: np.ndarray, threshold: float) -> float:
    return float((arr >= threshold).sum())


def _first_vs_last_third_ratio(arr: np.ndarray) -> float:
    n = len(arr)
    if n < 3:
        return 1.0
    third = n // 3
    first = arr[:third].mean()
    last = arr[-third:].mean()
    if first < 1e-6:
        return 1.0
    return float(last / first)
