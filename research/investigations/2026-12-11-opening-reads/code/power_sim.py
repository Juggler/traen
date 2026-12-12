"""Power of the frozen quiz design (prereg.md, "Power"): 16 ambiguous items, each asked R times per arm (2 models x
2 fixture texts x 5 repeats = 20); per item the accuracy difference key minus as-is; a one-sided paired sign-flip
test over the 16 items (block length 1: items are not ordered in time), alpha 0.05. Scenarios: a share f of the
items is misread at accuracy p_mis without the key, lifted to p_fix with it; the rest sit at p_ok in both arms.
Also the premise test's chance: the as-is mean accuracy on the ambiguous items below 0.80.

  uv run --project research python research/investigations/2026-12-11-opening-reads/code/power_sim.py
"""
from __future__ import annotations

import pathlib
import random
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
from research.lab.stats import paired_sign_flip_test  # noqa: E402

R, N, SIMS = 20, 16, 400


def one(f: float, p_mis: float, p_fix: float, p_ok: float, rng: random.Random) -> tuple[bool, bool]:
    diffs, base = [], []
    for i in range(N):
        mis = i < round(f * N)
        a = sum(rng.random() < (p_mis if mis else p_ok) for _ in range(R)) / R
        b = sum(rng.random() < (p_fix if mis else p_ok) for _ in range(R)) / R
        diffs.append(b - a)
        base.append(a)
    res = paired_sign_flip_test(diffs, block_length=1, draws=2000, alternative="greater",
                                seed=rng.randrange(1 << 30))
    return res.p_value < 0.05, statistics.fmean(diffs), statistics.fmean(base) < 0.80


def main() -> None:
    rng = random.Random(20261212)
    for f, p_mis, p_fix, p_ok in [(0.25, 0.5, 0.9, 0.95), (0.5, 0.5, 0.9, 0.95), (0.25, 0.3, 0.9, 0.95),
                                  (0.125, 0.4, 0.9, 0.95), (0.0, 0.95, 0.95, 0.95)]:
        out = [one(f, p_mis, p_fix, p_ok, rng) for _ in range(SIMS)]
        power = statistics.fmean(o[0] for o in out)
        premise = statistics.fmean(o[2] for o in out)
        gain = statistics.fmean(o[1] for o in out)
        print(f"misread share {f:.3f} at {p_mis} -> {p_fix} (others {p_ok}): mean gain {gain:+.3f}, "
              f"P(sign-flip p<0.05) {power:.2f}, P(as-is mean < 0.80) {premise:.2f}")


if __name__ == "__main__":
    main()
