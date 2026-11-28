import numpy as np

from traen.transformers.bout_detector import detect_bouts
from traen.transformers.intent_features import (
    FEATURE_DIM,
    extract_features,
)
from traen.transformers.threshold_resolver import ResolvedThresholds


def _flat_stream(intensity: float, duration_s: int) -> list[float]:
    return [intensity] * duration_s


def _thresholds(lower_boundary=0.75, upper_boundary=1.00):
    return ResolvedThresholds(
        lower_boundary=lower_boundary,
        upper_boundary=upper_boundary,
        metric="power",
        sport="run",
        upper_source="test",
        lower_source="test_individual_anchor",
        lower_basis="individual_first_threshold_anchor",
    )


def _featurize(stream, total_duration_s=None, **kw):
    th = _thresholds()
    bout = detect_bouts(stream, th)
    return extract_features(
        stream=stream,
        bout_result=bout,
        thresholds=th,
        total_duration_s=total_duration_s or len(stream),
        hr_pace_decoupling=kw.get("hr_pace_decoupling", 0.0),
        load_score=kw.get("load_score", 50.0),
        is_hr_fallback=kw.get("is_hr_fallback", False),
    )


def test_vector_has_fixed_dim():
    vec = _featurize(_flat_stream(0.70, 3600))
    assert vec.shape == (FEATURE_DIM,)
    assert FEATURE_DIM == 32


def test_vector_is_deterministic():
    s = _flat_stream(0.70, 3600)
    v1 = _featurize(s)
    v2 = _featurize(s)
    np.testing.assert_array_equal(v1, v2)


def test_warmup_length_changes_vector_minimally():
    # Two sessions: identical 4x4 VO2max main sets, different warmup lengths.
    def session(warmup_s):
        block = []
        for _ in range(4):
            block += [1.12] * 240 + [0.55] * 180
        return _flat_stream(0.65, warmup_s) + block + _flat_stream(0.60, 600)

    v_short = _featurize(session(600))
    v_long = _featurize(session(1500))
    cos = np.dot(v_short, v_long) / (np.linalg.norm(v_short) * np.linalg.norm(v_long))
    assert cos > 0.95, f"warmup length shifted vector too much (cos={cos})"


def test_histogram_bins_sum_to_one():
    vec = _featurize(_flat_stream(0.70, 3600))
    hist = vec[0:11]
    assert abs(hist.sum() - 1.0) < 1e-6


def test_hr_fallback_flag_in_vector():
    vec_normal = _featurize(_flat_stream(0.70, 3600), is_hr_fallback=False)
    vec_fallback = _featurize(_flat_stream(0.70, 3600), is_hr_fallback=True)
    assert not np.array_equal(vec_normal[-5:], vec_fallback[-5:])


def test_seconds_without_a_reading_are_no_intensity_samples_in_the_features():
    """BH-46, in part: a stretch with no reading — pause-fill, a power-meter dropout or a
    hole the watch never filled, each written into the positional stream as 0 — is masked
    out of the histogram, the percentiles and the shape features instead of reading as rest."""
    steady = _flat_stream(0.92, 5400)
    gapped = steady[:2700] + [0.0] * 180 + steady[2700:]
    observed = [True] * 2700 + [False] * 180 + [True] * 2700
    th = _thresholds()
    bout = detect_bouts(steady, th)

    def features(stream, observed_mask=None):
        return extract_features(
            stream=stream, bout_result=bout, thresholds=th, total_duration_s=5400,
            load_score=50.0, observed=observed_mask,
        )

    plain, masked = features(steady), features(gapped, observed)
    assert not np.allclose(features(gapped)[0:15], plain[0:15])  # unmasked, the zeros read as rest
    np.testing.assert_allclose(masked[0:15], plain[0:15])  # histogram and percentiles
    np.testing.assert_allclose(masked[22:26], plain[22:26])  # longest stretch and session shape
    np.testing.assert_allclose(masked[28:30], plain[28:30])  # seconds above the anchors
