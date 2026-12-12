"""Reviewer's simulation of the prereg's H1 decision rule, as frozen, under answer models the prereg's power section
does not cover: answers that repeat within a model (its own caveat, sized here) and the d7 item's keyed answer
contradicting the brief (review/quiz_design.py).

The rule (prereg.md, "Analysis" and "Decision rule"): each item gets 20 answers, 10 per model (2 texts x 5 repeats);
an item is misread when it is right in at most 14 of them and wrong at least once under each model. H1 is supported
when 2 or more of the 16 ambiguous items are misread and at most 1 of the 16 controls; refuted when at most 1 and at
most 1; undecided when 2 or more controls are (the run-failure clause aside).

Answers: per item and model a propensity theta drawn from a Beta with mean p and intra-class correlation rho, then
10 answers Bernoulli(theta). rho 0 is the prereg's independent binomial; rho near 1 is a model giving the same answer
every time. The two texts share theta: their training-dose parts are identical but for the goal line (the d7, onset
and every other quizzed label print the same in both).

  uv run --project research python research/investigations/2026-12-11-opening-reads/review/h1_sim.py

Synthetic; prints rates only. Seed 20261212.
"""
from __future__ import annotations

import numpy as np

SIMS = 20_000
PER_MODEL = 10
MODELS = 2


def answers(p: np.ndarray, rho: float, rng: np.random.Generator) -> np.ndarray:
    """Right answers per simulation, item and model: shape (SIMS, items, MODELS)."""
    p = np.broadcast_to(p[None, :, None], (SIMS, p.size, MODELS))
    if rho == 0:
        theta = p
    else:
        a, b = p * (1 - rho) / rho, (1 - p) * (1 - rho) / rho
        theta = rng.beta(np.maximum(a, 1e-9), np.maximum(b, 1e-9))
    return rng.binomial(PER_MODEL, theta)


def misread(right: np.ndarray) -> np.ndarray:
    """The prereg's per-item rule: at most 14 of 20 right and wrong at least once under each model."""
    return (right.sum(axis=2) <= 14) & (right < PER_MODEL).all(axis=2)


def decide(p_amb: np.ndarray, p_ctl: np.ndarray, rho: float, rng: np.random.Generator) -> tuple[float, float, float]:
    m_a = misread(answers(p_amb, rho, rng)).sum(axis=1)
    m_c = misread(answers(p_ctl, rho, rng)).sum(axis=1)
    undecided = m_c >= 2
    supported = ~undecided & (m_a >= 2)
    refuted = ~undecided & (m_a <= 1)
    return supported.mean(), refuted.mean(), undecided.mean()


def scenario(base: float, changes: dict[int, float]) -> np.ndarray:
    p = np.full(16, base)
    for index, value in changes.items():
        p[index] = value
    return p


def main() -> None:
    rng = np.random.default_rng(20261212)
    # The prereg's own per-item figures, rho 0: P(flag) at 0.9 with and without the each-model clause.
    right = answers(np.array([0.9]), 0.0, rng)
    print(f"check, rho 0, p 0.90: P(<=14 of 20) {(right.sum(axis=2) <= 14).mean():.4f}; with the each-model clause "
          f"{misread(right).mean():.4f} (prereg: 0.011)")
    D7 = 15  # a16, the d7 item, as the 16th ambiguous item
    cases = {
        "null, every item read right at 0.95": (scenario(0.95, {}), 0.95),
        "null, every item read right at 0.90": (scenario(0.90, {}), 0.90),
        "null 0.95, d7 answered as the brief prints (right 0.10)": (scenario(0.95, {D7: 0.10}), 0.95),
        "null 0.90, d7 answered as the brief prints (right 0.10)": (scenario(0.90, {D7: 0.10}), 0.90),
        "null 0.95, d7 split (right 0.50)": (scenario(0.95, {D7: 0.50}), 0.95),
        "2 ambiguous items truly misread at 0.50, rest 0.95": (scenario(0.95, {0: 0.5, 1: 0.5}), 0.95),
        "2 ambiguous items truly misread at 0.70, rest 0.95": (scenario(0.95, {0: 0.7, 1: 0.7}), 0.95),
        "4 ambiguous items truly misread at 0.50, rest 0.95": (scenario(0.95, {i: 0.5 for i in range(4)}), 0.95),
    }
    for rho in (0.0, 0.5, 0.9):
        print(f"\nrho {rho}: P(H1 supported) / P(refuted) / P(undecided)")
        for name, (p_amb, p_ctl_value) in cases.items():
            s, r, u = decide(p_amb, np.full(16, p_ctl_value), rho, rng)
            print(f"  {name}: {s:.3f} / {r:.3f} / {u:.3f}")


if __name__ == "__main__":
    main()
