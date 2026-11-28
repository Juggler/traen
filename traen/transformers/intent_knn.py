"""k-NN session intent classifier backed by synthetic reference sets.

Loads per-sport reference data (``intent_reference/``) on first call, then classifies
new sessions via cosine-similarity nearest-neighbour voting with
distance-weighted ballots (weight = similarity^2), counted over the stored labels: a
``long_endurance`` reference votes ``endurance``, so the confidence is the stored label's whole
share and the runner-up is another label (:func:`knn_classify`, E-S154).

The composite served as ``session_intent`` (:func:`classify_session_knn`) —
the rule-based :func:`classify_session` always runs and always supplies
``structure``, ``strain`` and ``intensity_band_summary``; the label
(``primary``/``secondary``/``confidence``) is owned by ONE instrument and
``label_source`` says which:

* ``bands`` — the session was structured on purpose: the bout detector
  isolated at least ``_STRUCTURED_MIN_BOUTS`` work periods AND either the
  recovery between them adds up to at least ``bout_detector.STRUCTURED_MIN_REST_FRACTION``
  of the work time or the bands read those periods as ``threshold``,
  ``vo2max`` or ``sprint`` (``_UPPER_BAND_LABELS`` — work at the upper anchor
  and above, whatever the recovery; :func:`_bands_own_the_label`). The label
  is the band those periods sit in, read straight off the bouts — or, when
  they are too small a share of the session to read a band at all, the
  volume gate's verdict, and ``label_source`` then says ``volume_gate``
  (f7639aeae67a in the labelled set). The k-NN's synthetic archetypes do not
  respect the app's own band cut-offs: six 3 min reps at 1.02 of threshold
  pace sit in the near-threshold band (0.95–1.05) and are ``threshold`` by
  band but ``vo2max`` (1.0) to the k-NN, and so are 2 x 20 min at 1.03 with
  a 2 min jog; 45 s reps at 1.25 of threshold are ``vo2max`` by band and
  ``sprint`` (1.0) to the k-NN — as are four of the eight human-labelled
  VO2max rep sessions in the labelled set (43c61847ebcb, 5f5d2f8c561d,
  a2f0566a7f95, df73f72df286). So the k-NN gets no vote here.
* ``knn`` — one work period, or several with no real recovery between them:
  there is no structure to read and the label is where a steady effort sits
  between fuzzy band edges. The band reader calls a 92 min run at 0.86 of
  threshold pace ``tempo`` (1.0); the k-NN's whole-shape similarity
  (histogram, percentiles, duration, load, drift) says ``endurance`` (0.73)
  and is the better instrument there. Below ``_FALLBACK_CONFIDENCE`` it
  still defers to the rule-based verdict, whose ``label_source`` is then
  ``bands`` or ``volume_gate`` (too little deliberate work to read a band).

An unmeasured load (a run's or ride's duration fallback, or none; ``garmin._load_unmeasured``)
does not change who owns the label. Every reference row holds 0 in the load column (feature 30)
and the drift column (27), so a query's load or drift only scales every similarity alike and
moves no vote (E-S156). What must not read such a load is the volume gate
(``garmin._volume_gate_reading``).

Session stimulus W4a (2026-09-29) replaced the band reader's one generic ratio
table (tempo from 0.82, near-threshold 0.95–1.05, the edges quoted above) with each
sport's own zones through :mod:`traen.intensity_domains`, and dropped the HR-drift
condition from the recovery rule. The gate is unchanged. On the labelled runs this
composite now reads 41/50 and the band reader alone 44/50
(``test_session_intent_labeled_set``); whether the k-NN stays is W4d's ruling. The
measurements below predate that change.

Why the recovery clause — measured 2026-09-02 on the 50 labelled runs with
streams rebuilt from their lap splits (``test_session_intent_labeled_set``)
and on synthetic runs at a threshold pace of 4.0 m/s::

  gate                                          labelled    92 min @0.86 + one 40 s stop
  bands always                                  32/50 64%
  k-NN always (rule-based below 0.40)           33/50 66%
  (a) >= 2 work bouts                           40/50 80%   flips to tempo (1.0)
  (b) structure != continuous                   37/50 74%   holds; three stops -> long_intervals -> tempo
  (c) >= 2 bouts, every gap >= 60 / 90 / 120 s  37/37/36    holds; flips at a 90 s (60 and 90 s variants) or
                                                (74/74/72%) a 2 min stop
      >= 2 bouts, some gap >= 60 s              40/50 80%   holds; flips at a 90 s stop
      >= 2 bouts, rest >= 5 / 8 / 10 % of work  40/50 80%   holds, also at a 90 s, 2 min or 3 min stop and
                                                            at two or three 40 s stops in 60 min (5 % flips
                                                            at two 45 s stops in 3 x 10 min: 90 s over
                                                            1800 s = 5.0 %) — but hands cruise intervals at
                                                            >= 1.02 with short jogs to the k-NN: vo2max
  (d) >= 2 bouts AND (rest >= 10 % OR the band  40/50 80%   holds every stop probe above; threshold on every
      verdict is threshold / vo2max / sprint)               cruise probe — SHIPPED
      >= 2 bouts AND that band verdict alone    38/50 76%   no rest clause: loses the two easy two-bout
                                                            runs the k-NN reads as tempo (0.42)

Bout count alone (a) made the label depend on the watch again: one 40 s
standing stop in a 92 min steady run split it into two bouts and handed the
bands a ``tempo`` (1.0) verdict for a run the k-NN reads as ``endurance``
(0.72). ``structure`` is no gate — a two-bout session was ``continuous`` when this
was measured (two bouts are now reps on this rest fraction or at the upper anchor,
WORKLOG D163) and four stops make ``long_intervals``. A minimum gap costs three labelled
VO2max sessions whose lap-detected reps abut (0 s gaps): 5f5d2f8c561d,
a2f0566a7f95, df73f72df286. The rest fraction tells a stop from a recovery:
every labelled multi-bout session carries >= 12 % (the least, 09c140782dad,
12.3 %), a steady run with one to three stops <= 5 % in every probe (0.7 %
for the 40 s stop), and on the labelled set every value from 3 % to 12 %
ties at 40/50. It does not tell the instruments' blind spots apart, though:
interval sessions with < 10 % recovery are labelled the same by both only
up to 1.01 of threshold (2 x 20 min at 0.98 with a 90 s jog, 3.8 %; 2 x 20
at 1.00 with 2 min, 5.0 %; 2 x 15 at 0.98 with 2 min, 6.7 %; 3 x 15 at 0.90
with 2 min, 8.9 %), while from 1.02 the k-NN calls cruise intervals
``vo2max`` (1.0) — 2 x 20 min at 1.03 with 2 min (5.0 %), 4 x 8 at 1.02
with 60 s (9.4 %), 3 x 10 at 1.04 with 75 s (8.3 %), 3 x 12 at 1.02 with
90 s (8.3 %) — where the bands read ``threshold``. Hence the second clause
of (d): a band verdict at or above the upper anchor hands the label to the
bands whatever the recovery, which labels every one of those ``threshold``
and changes no verdict on the labelled set. Probes the shipped gate keeps:
8 x 45 s at 1.15 with 120 s jog -> vo2max (bands); 5 min jog + 40 min at
0.85 -> endurance (k-NN; the bands say tempo); 2 x 15 min at 0.98 with 3 min
jog -> threshold (bands); 92 min at 0.86 with and without a 40 s, 90 s or
3 min stop -> endurance (k-NN); 60 min at 0.86 with two or three 40 s stops
-> endurance (k-NN). From four stops the k-NN's own bout-count features flip
on these probes — 45 min at 0.86 with four 45 s stops and 60 min with four
or five 40 s stops read ``tempo`` (0.57–0.58, ``endurance`` the runner-up),
60 min with eight 30 s stops ``tempo`` (0.71) — which is the bout detector
treating a standing stop as a recovery, not this gate.

Before 2026-09-02 the transformer re-ran the band labeler over the k-NN's
verdict whenever a warm-up or cool-down second was detected — i.e. on most
sessions — so which instrument answered depended on how the athlete started
the watch, not on the session. The gate above is a property of the session.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from traen.transformers.bout_detector import STRUCTURED_MIN_REST_FRACTION, BoutDetectorResult, rest_fraction
from traen.transformers.domain_classifier import SessionIntent, classify_session

REFERENCE_DIR = Path(__file__).resolve().parent / "intent_reference"

VALID_SPORTS = ("run", "bike", "swim")
VALID_LABELS = (
    "recovery",
    "endurance",
    "long_endurance",
    "tempo",
    "threshold",
    "vo2max",
    "sprint",
    "mixed",
)

# The stored intent vocabulary has 7 labels — long_endurance folds into endurance.
_LABEL_MAP: dict[str, str] = {
    "long_endurance": "endurance",
}

_LOW_CONFIDENCE = 0.15
_FALLBACK_CONFIDENCE = 0.40  # below this, defer to rule-based label
# Work periods the bout detector must have isolated, and how much recovery must
# lie between them as a fraction of the work time (``bout_detector``'s
# ``STRUCTURED_MIN_REST_FRACTION``, which also decides when two bouts are two reps),
# for the band reader to own the label (module docstring). Two bouts is "the
# detector split the session"; the rest fraction is what tells a deliberate
# recovery from a standing stop.
_STRUCTURED_MIN_BOUTS = 2
# Band verdicts for work at the upper anchor and above. The k-NN's archetypes do
# not respect the band cut-offs there (cruise intervals at 1.02 read vo2max), so
# these stay with the bands whatever the recovery between the periods.
_UPPER_BAND_LABELS = frozenset({"threshold", "vo2max", "sprint"})


def _bands_own_the_label(bout_result: BoutDetectorResult, band_verdict: str) -> bool:
    """Does the band reader own ``primary`` for this session? (module docstring)

    ``band_verdict`` is the rule-based ``primary`` the caller already holds.
    """
    if len(bout_result.work_bouts) < _STRUCTURED_MIN_BOUTS:
        return False
    return rest_fraction(bout_result.work_bouts) >= STRUCTURED_MIN_REST_FRACTION or band_verdict in _UPPER_BAND_LABELS


# ---------------------------------------------------------------------------
# Per-sport reference index
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _SportIndex:
    labels: np.ndarray  # (n,) fixed-width unicode labels
    features_l2: np.ndarray  # (n, 32) z-scored + L2-normalised
    mean: np.ndarray  # (32,)
    std: np.ndarray  # (32,)


_cache: dict[str, _SportIndex] = {}


def _read_reference(sport: str) -> tuple[np.ndarray, np.ndarray]:
    """The stored reference set for *sport*: its labels and raw ``(n, 32)`` feature rows, in file order.

    ``reference_<sport>.npz`` holds ``labels`` (fixed-width unicode), ``features``
    (float64) and two members nothing reads (``seed``, ``spec_json``, the archetype
    each row was generated from). No member is pickled, and none may be.
    """
    with np.load(REFERENCE_DIR / f"reference_{sport}.npz", allow_pickle=False) as data:
        labels = data["labels"]
        # Column-major, as the parquet reader handed it over until WP30: the summation
        # order in the row norms and the matrix product follows the layout, so another
        # layout could move a similarity in its last bit and break a near-tie.
        features = np.asfortranarray(data["features"], dtype=np.float64)
    return labels, features


def _load_sport(sport: str) -> _SportIndex:
    """Load and cache reference data for *sport*."""
    if sport in _cache:
        return _cache[sport]

    labels, features = _read_reference(sport)
    stats_path = REFERENCE_DIR / f"norm_stats_{sport}.json"

    with open(stats_path) as f:
        stats = json.load(f)
    mean = np.array(stats["mean"], dtype=np.float64)
    std = np.array(stats["std"], dtype=np.float64)
    std[std < 1e-6] = 1.0

    z = (features - mean) / std
    norms = np.linalg.norm(z, axis=1, keepdims=True)
    norms[norms < 1e-10] = 1.0
    features_l2 = z / norms

    idx = _SportIndex(labels=labels, features_l2=features_l2, mean=mean, std=std)
    _cache[sport] = idx
    return idx


# ---------------------------------------------------------------------------
# Core k-NN prediction
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KnnPrediction:
    """Raw k-NN result before merging with rule-based fields."""

    label: str  # in the stored 7-label space (long_endurance folded into endurance)
    confidence: float  # 0.0 – 1.0, the label's share of the folded vote
    runner_up: str | None


def knn_classify(
    feature_vector: np.ndarray,
    sport: str,
    *,
    k: int = 7,
) -> KnnPrediction:
    """Classify a session by cosine k-NN against the reference set.

    Parameters
    ----------
    feature_vector:
        Raw 32-dim vector from :func:`extract_features` (not normalised).
    sport:
        One of ``"run"``, ``"bike"``, ``"swim"``.
    k:
        Number of neighbours.

    Returns
    -------
    KnnPrediction
    """
    if sport not in VALID_SPORTS:
        return KnnPrediction(
            label="unclassified",
            confidence=_LOW_CONFIDENCE,
            runner_up=None,
        )

    vec = np.asarray(feature_vector, dtype=np.float64)
    if vec.shape != (32,) or np.all(vec == 0):
        return KnnPrediction(
            label="unclassified",
            confidence=_LOW_CONFIDENCE,
            runner_up=None,
        )

    idx = _load_sport(sport)

    # Z-score + L2-normalise the query
    z = (vec - idx.mean) / idx.std
    norm = np.linalg.norm(z)
    if norm < 1e-10:
        return KnnPrediction(
            label="unclassified",
            confidence=_LOW_CONFIDENCE,
            runner_up=None,
        )
    q = z / norm

    # Cosine similarities (dot product of L2-normalised vectors)
    sims = idx.features_l2 @ q  # (n,)
    top_k_idx = np.argpartition(sims, -k)[-k:]
    top_k_sims = sims[top_k_idx]

    # Distance-weighted voting over the stored labels: a reference's label is folded
    # (long_endurance into endurance) before its ballot is counted, so a stored label's
    # confidence is its whole vote share and the runner-up is another stored label. Folding
    # after the argmax counted the endurance family as two halves: it understated confidence,
    # let secondary equal primary and could hand the win to a smaller label (D-4, E-S154).
    weights: dict[str, float] = {}
    for i, s in zip(top_k_idx, top_k_sims):
        lbl = str(idx.labels[i])
        lbl = _LABEL_MAP.get(lbl, lbl)
        weights[lbl] = weights.get(lbl, 0.0) + s * s

    total_weight = sum(weights.values())
    if total_weight < 1e-12:
        return KnnPrediction(
            label="unclassified",
            confidence=_LOW_CONFIDENCE,
            runner_up=None,
        )

    sorted_labels = sorted(weights.items(), key=lambda x: -x[1])
    label = sorted_labels[0][0]
    confidence = sorted_labels[0][1] / total_weight

    runner_up: str | None = None
    if len(sorted_labels) >= 2:
        ru_label = sorted_labels[1][0]
        ru_conf = sorted_labels[1][1] / total_weight
        if ru_conf >= confidence * 0.5:
            runner_up = ru_label

    return KnnPrediction(
        label=label,
        confidence=round(confidence, 3),
        runner_up=runner_up,
    )


# ---------------------------------------------------------------------------
# Integration wrapper — merges k-NN label with rule-based structure/strain
# ---------------------------------------------------------------------------


def classify_session_knn(
    feature_vector: np.ndarray,
    sport: str,
    *,
    bout_result: BoutDetectorResult,
    total_duration_s: int | None = None,
    intensity_ratio: float | None = None,
    hr_pace_decoupling: float | None = None,
    is_hr_fallback: bool = False,
    load_score: float | None = None,
    k: int = 7,
) -> SessionIntent:
    """The composite session label — see the module docstring for who owns what.

    The band reader always runs and always supplies ``structure``, ``strain`` and
    ``intensity_band_summary``. It also owns the label when the session was
    structured on purpose (:func:`_bands_own_the_label`: enough work periods with
    a real recovery between them, or read as upper-anchor work); otherwise the
    k-NN owns it, unless its
    confidence is below ``_FALLBACK_CONFIDENCE``. ``intensity_ratio`` is the
    whole-session figure and feeds only the strain flag.
    """
    rule_based = classify_session(
        bout_result,
        total_duration_s=total_duration_s,
        intensity_ratio=intensity_ratio,
        hr_pace_decoupling=hr_pace_decoupling,
        is_hr_fallback=is_hr_fallback,
        load_score=load_score,
    )
    if _bands_own_the_label(bout_result, rule_based.primary):
        return rule_based

    knn = knn_classify(feature_vector, sport, k=k)
    if knn.confidence < _FALLBACK_CONFIDENCE:
        return rule_based

    return SessionIntent(
        primary=knn.label,
        secondary=knn.runner_up,
        structure=rule_based.structure,
        confidence=round(knn.confidence, 2),
        strain=rule_based.strain,
        intensity_band_summary=rule_based.intensity_band_summary,
        lower_boundary_basis=rule_based.lower_boundary_basis,
        lower_boundary_source=rule_based.lower_boundary_source,
        upper_boundary_source=rule_based.upper_boundary_source,
        label_source="knn",
    )
