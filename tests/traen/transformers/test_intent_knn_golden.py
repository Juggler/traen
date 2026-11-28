"""The session-intent k-NN's answers, pinned exactly (WP30 step 4).

Recorded with the parquet loader before the reference sets changed format, so a
change of storage that moves one value, one label or the row order shows up here
as a changed prediction. Per sport the queries are:

- every reference row, raw, as a query (it must find its own neighbourhood);
- ``PERTURBED`` reference rows with Gaussian noise of ``NOISE_SD`` standard
  deviations per feature;
- ``INTERPOLATED`` points on the line between two random reference rows, which is
  where neighbours of different labels sit close to a tie.

Each query is put through ``knn_classify`` (``label``, ``raw_label``, the served
``confidence`` as its ``repr``, ``runner_up``) and through ``classify_session_knn``
with one easy work bout, so the k-NN owns the label (``primary``, ``secondary``,
``confidence``, ``label_source``). The served confidence is rounded (3 dp in
``knn_classify``, 2 dp in the composite), and comparing it exactly is not flaky
across machines: measured at WP30's science review, the closest golden confidence
sits 1.8e-7 from a rounding edge and the tightest gap between the 7th and 8th
similarity of different labels is 3.4e-7, against about 1e-16 of BLAS noise.

The perturbations come from a seeded ``np.random.default_rng``. Under numpy's RNG
policy (NEP 19) only the bit generator's stream (PCG64) is stable; ``Generator.normal``,
``integers`` and ``uniform`` may change between numpy versions, so a numpy upgrade
may move the queries. The golden pins a sha256 of the query matrix, so that fails
loudly at the ``queries_sha256`` assertion, never as a moved prediction.

Regenerate only on purpose (a change to the reference set or the classifier):
``python -m tests.traen.transformers.test_intent_knn_golden --write``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from traen.transformers.bout_detector import BoutDetectorResult, WorkBout
from traen.transformers.intent_knn import (
    VALID_SPORTS,
    _load_sport,
    _read_reference,
    classify_session_knn,
    knn_classify,
)

GOLDEN_PATH = Path(__file__).resolve().parent / "fixtures" / "intent_knn_golden.json"

SEED = 20261110
PERTURBED = 1000
INTERPOLATED = 1000
NOISE_SD = 1.0


def _queries(sport: str) -> np.ndarray:
    """Every query for *sport*, one per row: the reference rows, then the perturbed, then the interpolated."""
    _labels, raw = _read_reference(sport)
    std = _load_sport(sport).std
    rng = np.random.default_rng([SEED, VALID_SPORTS.index(sport)])
    n = raw.shape[0]
    picks = rng.integers(0, n, size=PERTURBED)
    noise = rng.normal(0.0, NOISE_SD, size=(PERTURBED, raw.shape[1]))
    perturbed = raw[picks] + noise * std
    a = rng.integers(0, n, size=INTERPOLATED)
    b = rng.integers(0, n, size=INTERPOLATED)
    t = rng.uniform(0.0, 1.0, size=(INTERPOLATED, 1))
    interpolated = t * raw[a] + (1.0 - t) * raw[b]
    return np.ascontiguousarray(np.vstack([raw, perturbed, interpolated]), dtype=np.float64)


def _knn_owned_bouts() -> BoutDetectorResult:
    """One easy work bout: fewer than two, so the band reader never owns the label."""
    bout = WorkBout(
        start_sec=0,
        end_sec=3600,
        duration_seconds=3600,
        avg_intensity=200.0,
        peak_intensity=250.0,
        dominant_band="easy",
        band_time={"easy": 3600.0, "tempo": 0.0, "near_threshold": 0.0, "above_threshold": 0.0, "sprint": 0.0},
    )
    return BoutDetectorResult(work_bouts=[bout], structure="continuous")


def _record(sport: str) -> dict:
    queries = _queries(sport)
    bouts = _knn_owned_bouts()
    knn: list[str] = []
    composite: list[str] = []
    for q in queries:
        p = knn_classify(q, sport)
        knn.append(f"{p.label} {p.raw_label} {float(p.confidence)!r} {p.runner_up or '-'}")
        c = classify_session_knn(q, sport, bout_result=bouts, total_duration_s=3600, load_score=50.0)
        composite.append(f"{c.primary} {c.secondary or '-'} {float(c.confidence)!r} {c.label_source}")
    return {
        "queries_sha256": hashlib.sha256(queries.tobytes()).hexdigest(),
        "reference_rows": int(queries.shape[0] - PERTURBED - INTERPOLATED),
        "perturbed": PERTURBED,
        "interpolated": INTERPOLATED,
        "knn": knn,
        "composite": composite,
    }


def _golden() -> dict:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize("sport", VALID_SPORTS)
def test_knn_answers_equal_the_golden(sport: str):
    want = _golden()[sport]
    got = _record(sport)
    assert got["queries_sha256"] == want["queries_sha256"], "the queries moved, not (only) the classifier"
    assert got["reference_rows"] == want["reference_rows"]
    assert len(got["knn"]) == len(want["knn"]) >= want["reference_rows"] + PERTURBED + INTERPOLATED
    for field in ("knn", "composite"):
        moved = [i for i, (g, w) in enumerate(zip(got[field], want[field])) if g != w]
        assert not moved, (
            f"{sport} {field}: {len(moved)} answers moved, first at query {moved[0]}: "
            f"{got[field][moved[0]]!r} != {want[field][moved[0]]!r}"
        )


def test_the_golden_has_every_sport_and_the_k_nn_owns_its_composites():
    golden = _golden()
    assert sorted(golden) == sorted(VALID_SPORTS)
    for sport in VALID_SPORTS:
        sources = {line.rsplit(" ", 1)[1] for line in golden[sport]["composite"]}
        assert "knn" in sources, f"{sport}: no composite answer came from the k-NN"


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        sys.exit("usage: python -m tests.traen.transformers.test_intent_knn_golden --write")
    data = {sport: _record(sport) for sport in VALID_SPORTS}
    GOLDEN_PATH.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print({s: len(d["knn"]) for s, d in data.items()}, GOLDEN_PATH.stat().st_size, "bytes")
