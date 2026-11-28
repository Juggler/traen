"""Tests for the k-NN session intent classifier."""

from __future__ import annotations

import numpy as np
import pytest

import traen.transformers.intent_knn as intent_knn
from traen.transformers.bout_detector import BoutDetectorResult, WorkBout
from traen.transformers.domain_classifier import classify_session
from traen.transformers.intent_knn import (
    VALID_LABELS,
    VALID_SPORTS,
    KnnPrediction,
    _bands_own_the_label,
    _load_sport,
    _read_reference,
    classify_session_knn,
    knn_classify,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _empty_bout_result() -> BoutDetectorResult:
    return BoutDetectorResult(work_bouts=[], structure="continuous")


def _make_bout(duration: int, dominant: str, *, start: int = 0) -> WorkBout:
    band_time = {
        "easy": 0.0,
        "tempo": 0.0,
        "near_threshold": 0.0,
        "above_threshold": 0.0,
        "sprint": 0.0,
    }
    band_time[dominant] = float(duration)
    return WorkBout(
        start_sec=start,
        end_sec=start + duration,
        duration_seconds=duration,
        avg_intensity=200.0,
        peak_intensity=250.0,
        dominant_band=dominant,
        band_time=band_time,
    )


def _reps(count: int, duration: int, dominant: str, *, recovery: int, start: int = 0) -> list[WorkBout]:
    """``count`` work periods of ``duration`` s laid end to end with ``recovery`` s between them."""
    return [_make_bout(duration, dominant, start=start + i * (duration + recovery)) for i in range(count)]


# ---------------------------------------------------------------------------
# Reference data loading
# ---------------------------------------------------------------------------


class TestLoadSport:
    @pytest.mark.parametrize("sport", VALID_SPORTS)
    def test_shapes(self, sport: str):
        idx = _load_sport(sport)
        n = len(idx.labels)
        assert n > 0
        assert idx.features_l2.shape == (n, 32)
        assert idx.mean.shape == (32,)
        assert idx.std.shape == (32,)

    @pytest.mark.parametrize("sport", VALID_SPORTS)
    def test_l2_normalised(self, sport: str):
        idx = _load_sport(sport)
        norms = np.linalg.norm(idx.features_l2, axis=1)
        np.testing.assert_allclose(norms, 1.0, atol=1e-6)

    @pytest.mark.parametrize("sport", VALID_SPORTS)
    def test_labels_valid(self, sport: str):
        idx = _load_sport(sport)
        for lbl in idx.labels:
            assert lbl in VALID_LABELS, f"unexpected label {lbl!r}"


# ---------------------------------------------------------------------------
# Core k-NN classification
# ---------------------------------------------------------------------------


class TestKnnClassify:
    def test_returns_valid_label(self):
        idx = _load_sport("run")
        # Use an actual reference vector so the prediction is meaningful
        vec_raw = idx.features_l2[0] * idx.std + idx.mean  # reverse z-score (approx)
        pred = knn_classify(vec_raw, "run")
        assert pred.label in (*VALID_LABELS, "unclassified")
        assert 0.0 <= pred.confidence <= 1.0

    def test_all_zero_low_confidence(self):
        pred = knn_classify(np.zeros(32), "run")
        assert pred.label == "unclassified"
        assert pred.confidence < 0.4

    def test_unknown_sport(self):
        pred = knn_classify(np.ones(32), "rowing")
        assert pred.label == "unclassified"
        assert pred.confidence < 0.4

    def test_deterministic(self):
        idx = _load_sport("bike")
        vec = idx.features_l2[10] * idx.std + idx.mean
        p1 = knn_classify(vec, "bike")
        p2 = knn_classify(vec, "bike")
        assert p1.label == p2.label
        assert p1.confidence == p2.confidence

    def test_long_endurance_mapped(self):
        """The long_endurance reference rows, as queries, read endurance: never long_endurance,
        which is no stored label."""
        idx = _load_sport("run")
        le_indices = [i for i, lbl in enumerate(idx.labels) if lbl == "long_endurance"]
        if not le_indices:
            pytest.skip("no long_endurance samples in run reference set")
        got = [knn_classify(idx.features_l2[i] * idx.std + idx.mean, "run").label for i in le_indices]
        assert "long_endurance" not in got
        assert got.count("endurance") > len(got) / 2

    def test_the_vote_is_counted_over_the_stored_labels(self, monkeypatch):
        """D-4 (E-S154): 2 endurance, 2 long_endurance and 3 tempo neighbours at equal similarity
        are 4 of 7 endurance. Folding after the argmax counted 2 + 2 against 3 and picked tempo."""
        labels = ["endurance"] * 2 + ["long_endurance"] * 2 + ["tempo"] * 3
        unit = np.zeros(32)
        unit[0] = 1.0
        stub = intent_knn._SportIndex(
            labels=np.array(labels),
            features_l2=np.tile(unit, (len(labels), 1)),
            mean=np.zeros(32),
            std=np.ones(32),
        )
        monkeypatch.setattr(intent_knn, "_load_sport", lambda _sport: stub)
        pred = knn_classify(unit, "run")
        assert (pred.label, pred.confidence, pred.runner_up) == ("endurance", 0.571, "tempo")
        intent = classify_session_knn(unit, "run", bout_result=_empty_bout_result(), total_duration_s=3600,
                                      load_score=50.0)
        assert (intent.primary, intent.confidence, intent.secondary) == ("endurance", 0.57, "tempo")

    @pytest.mark.parametrize("sport", VALID_SPORTS)
    def test_no_reference_row_is_its_own_runner_up(self, sport):
        """D-4: the runner-up is another stored label, never the winner again."""
        idx = _load_sport(sport)
        for row in idx.features_l2:
            pred = knn_classify(row * idx.std + idx.mean, sport)
            assert pred.runner_up != pred.label

    @pytest.mark.parametrize("sport", VALID_SPORTS)
    def test_the_knn_reads_no_load(self, sport):
        """E-S156: every reference holds 0 in the load column (30) and the drift column (27), so a
        query's load or drift only scales every similarity alike and moves no answer."""
        _labels, raw = _read_reference(sport)
        for row in raw[::50]:
            answers = set()
            for load in (0.0, np.log1p(40.0), np.log1p(200.0)):
                for drift in (0.0, 10.0):
                    query = row.copy()
                    query[30], query[27] = load, drift
                    pred = knn_classify(query, sport)
                    answers.add((pred.label, float(pred.confidence), pred.runner_up))
            assert len(answers) == 1, answers

    def test_wrong_shape_returns_unclassified(self):
        pred = knn_classify(np.ones(16), "run")  # wrong dim
        assert pred.label == "unclassified"


# ---------------------------------------------------------------------------
# Integration wrapper
# ---------------------------------------------------------------------------


class TestClassifySessionKnn:
    def test_returns_session_intent(self):
        idx = _load_sport("run")
        vec = idx.features_l2[0] * idx.std + idx.mean
        bout = _make_bout(3600, "easy")
        result = classify_session_knn(
            vec,
            "run",
            bout_result=BoutDetectorResult(work_bouts=[bout], structure="continuous"),
            total_duration_s=3600,
            load_score=30.0,
        )
        assert hasattr(result, "primary")
        assert hasattr(result, "secondary")
        assert hasattr(result, "structure")
        assert hasattr(result, "confidence")
        assert hasattr(result, "strain")
        assert hasattr(result, "intensity_band_summary")
        assert result.structure == "continuous"

    def test_no_race_override_to_defer_to(self):
        """The `is_race` pass-through was dead in both layers (no caller set it);
        neither classifier takes it now, and no label `race` is ever produced."""
        import inspect

        assert "is_race" not in inspect.signature(classify_session_knn).parameters
        result = classify_session_knn(
            np.ones(32),
            "run",
            bout_result=_empty_bout_result(),
            total_duration_s=3600,
        )
        assert result.primary != "race"

    def test_all_zero_falls_back_to_rule_based(self):
        """All-zero feature vector → low k-NN confidence → rule-based fallback."""
        bout = _make_bout(1800, "easy")
        result = classify_session_knn(
            np.zeros(32),
            "run",
            bout_result=BoutDetectorResult(work_bouts=[bout], structure="continuous"),
            total_duration_s=1800,
            load_score=20.0,
        )
        # Rule-based would classify short easy session as recovery
        assert result.primary in ("recovery", "endurance", "unclassified")
        assert result.label_source == "bands"

    def test_to_dict_complete(self):
        idx = _load_sport("bike")
        vec = idx.features_l2[5] * idx.std + idx.mean
        bout = _make_bout(3600, "near_threshold")
        result = classify_session_knn(
            vec,
            "bike",
            bout_result=BoutDetectorResult(work_bouts=[bout], structure="intervals"),
            total_duration_s=3600,
        )
        d = result.to_dict()
        assert "primary" in d
        assert "secondary" in d
        assert "structure" in d
        assert "confidence" in d
        assert "strain" in d
        assert "intensity_band_summary" in d


# ---------------------------------------------------------------------------
# The composite — who owns the label (intent_knn module docstring)
# ---------------------------------------------------------------------------


def _knn_says(monkeypatch, label: str, confidence: float) -> None:
    """Pin the k-NN verdict so the test is about the composite, not the reference set."""
    monkeypatch.setattr(
        intent_knn,
        "knn_classify",
        lambda *_a, **_k: KnnPrediction(label=label, confidence=confidence, runner_up=None),
    )


class TestComposite:
    def test_single_bout_session_is_the_knns_even_when_the_bands_disagree(self, monkeypatch):
        """One work period after a warm-up: nothing to read, the k-NN owns the label.

        Before 2026-09-02 the transformer re-ran the band reader over this verdict
        whenever a warm-up second was detected, so the 'tempo' below is what
        every such session got."""
        result = BoutDetectorResult(work_bouts=[_make_bout(2400, "tempo")], structure="continuous", warmup_seconds=300)
        assert classify_session(result, total_duration_s=2700).primary == "tempo"
        _knn_says(monkeypatch, "endurance", 0.9)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=2700)
        assert intent.primary == "endurance"
        assert intent.confidence == 0.9
        assert intent.label_source == "knn"
        assert intent.structure == "continuous"  # metadata stays the band reader's
        assert intent.intensity_band_summary["tempo"] == pytest.approx(40.0)

    def test_a_session_the_detector_split_is_labelled_from_its_bands(self, monkeypatch):
        """8 x 45 s above threshold with a 120 s jog between: vo2max by band; a confident
        k-NN 'sprint' gets no vote."""
        bouts = _reps(8, 45, "above_threshold", recovery=120, start=600)
        result = BoutDetectorResult(work_bouts=bouts, structure="short_intervals", warmup_seconds=600)
        _knn_says(monkeypatch, "sprint", 1.0)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=3600)
        assert intent.primary == "vo2max"
        assert intent.label_source == "bands"

    def test_two_work_periods_with_a_real_recovery_between_them_hand_the_label_to_the_bands(self, monkeypatch):
        """2 x 15 min near threshold with a 3 min jog (recovery = 10 % of the work): structured on purpose."""
        bouts = _reps(2, 900, "near_threshold", recovery=180)
        result = BoutDetectorResult(work_bouts=bouts, structure="continuous")
        _knn_says(monkeypatch, "tempo", 0.9)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=3000)
        assert intent.primary == "threshold"
        assert intent.label_source == "bands"

    def test_cruise_intervals_with_short_jogs_stay_the_band_readers(self, monkeypatch):
        """Round-2 review probe: 4 x 8 min at 1.02 of threshold with 60 s jogs (recovery 9.4 %
        of the work — under the rest-fraction floor). Near-threshold work is 'threshold' by
        band; the k-NN's archetypes call it 'vo2max' (1.0). The round-1 gate handed it to the
        k-NN and a planned threshold session would have read as executed vo2max."""
        bouts = _reps(4, 480, "near_threshold", recovery=60, start=300)
        result = BoutDetectorResult(work_bouts=bouts, structure="long_intervals", warmup_seconds=300)
        _knn_says(monkeypatch, "vo2max", 1.0)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=2760)
        assert intent.primary == "threshold"
        assert intent.label_source == "bands"

    def test_two_work_periods_split_by_a_standing_stop_stay_the_knns(self, monkeypatch):
        """The reviewer's probe: a 92 min steady run at 0.86 of threshold pace with one 40 s
        stop at minute 50. The detector splits it into two 'tempo' bouts with 0.7 % recovery
        between them — a stop, not a structure. Until the rest-fraction gate (2026-09-02)
        two bouts alone handed the label to the bands, and one traffic light turned the
        k-NN's 'endurance' into 'tempo' (1.0)."""
        bouts = [_make_bout(3000, "tempo"), _make_bout(2480, "tempo", start=3040)]
        result = BoutDetectorResult(work_bouts=bouts, structure="continuous")
        assert classify_session(result, total_duration_s=5520).primary == "tempo"
        _knn_says(monkeypatch, "endurance", 0.72)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=5520)
        assert intent.primary == "endurance"
        assert intent.label_source == "knn"
        assert intent.intensity_band_summary["tempo"] == pytest.approx((3000 + 2480) / 60)

    def test_a_low_confidence_knn_defers_to_the_bands_on_a_single_bout(self, monkeypatch):
        result = BoutDetectorResult(work_bouts=[_make_bout(2400, "tempo")], structure="continuous")
        _knn_says(monkeypatch, "endurance", 0.39)
        intent = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=2400)
        assert intent.primary == "tempo"
        assert intent.label_source == "bands"

    def test_label_source_reaches_the_payload(self, monkeypatch):
        result = BoutDetectorResult(work_bouts=[_make_bout(2400, "tempo")], structure="continuous")
        _knn_says(monkeypatch, "endurance", 0.8)
        payload = classify_session_knn(np.ones(32), "run", bout_result=result, total_duration_s=2400).to_dict()
        assert payload["label_source"] == "knn"
        # The work-portion figure is the transformer's to attach; absent here.
        assert "work_intensity_ratio" not in payload


class TestOwnershipGate:
    """The band reader owns the label when the session was structured on purpose: at least
    two work periods AND either a recovery between them worth at least a tenth of the work
    or a band verdict at the upper anchor or above — threshold / vo2max / sprint, where the
    k-NN's archetypes ignore the band cut-offs (intent_knn module docstring, the measured
    case for both clauses)."""

    @pytest.mark.parametrize(
        "bouts, band_verdict, owns",
        [
            ([], "endurance", False),
            ([_make_bout(2400, "tempo")], "tempo", False),  # one period: nothing to read
            ([_make_bout(2400, "near_threshold")], "threshold", False),  # still one period
            (_reps(2, 900, "near_threshold", recovery=180), "threshold", True),  # 10.0 %: the floor
            (_reps(2, 900, "tempo", recovery=180), "tempo", True),  # 10.0 % of tempo work: the rest clause
            (_reps(2, 900, "tempo", recovery=178), "tempo", False),  # 9.9 % of tempo work
            ([_make_bout(3000, "tempo"), _make_bout(2480, "tempo", start=3040)], "tempo", False),  # a 40 s stop
            ([_make_bout(1200, "near_threshold"), _make_bout(1200, "near_threshold", start=1240)], "threshold", True),
            (_reps(4, 480, "near_threshold", recovery=60), "threshold", True),  # 4 x 8 min / 60 s: 9.4 %, upper
            (_reps(2, 1200, "near_threshold", recovery=90), "threshold", True),  # 2 x 20 min / 90 s: 3.8 %, upper
            (_reps(2, 1200, "tempo", recovery=90), "tempo", False),  # 2 x 20 min of tempo / 90 s: 3.8 %
            (_reps(8, 45, "above_threshold", recovery=120), "vo2max", True),  # 233 %
            (_reps(8, 45, "above_threshold", recovery=1), "vo2max", True),  # abutting laps: the verdict clause
            (_reps(20, 30, "above_threshold", recovery=30), "vo2max", True),  # 30/30s: 100 %
            (_reps(3, 60, "sprint", recovery=1), "sprint", True),
            (_reps(3, 60, "easy", recovery=1), "volume_gate", False),  # trivial bouts, no rest: the gate's own verdict
        ],
    )
    def test_enough_periods_with_a_real_recovery_or_upper_anchor_work(self, bouts, band_verdict, owns):
        result = BoutDetectorResult(work_bouts=bouts, structure="continuous")
        assert _bands_own_the_label(result, band_verdict) is owns
