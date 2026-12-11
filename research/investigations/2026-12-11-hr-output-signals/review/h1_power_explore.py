"""REVIEWER'S CHECK (not the researcher's): does the output spread alone account for the drop from the exploration's
ratio (2025 targets) to the held-out year's? h1_attack.py's simulation and out-of-sample slope, run on the 2025
exploration targets instead of the held-out year's, with the same k and the 2025 short-lag session noise.

Usage (from the repository's root): uv run --project research python -I
research/investigations/2026-12-11-hr-output-signals/review/h1_power_explore.py <runs_explore.csv> <anchors.csv>
Output: printed, into the private folder.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import h1_attack as ha  # noqa: E402
import prequential as pq  # noqa: E402


def main() -> int:
    anc = pd.read_csv(sys.argv[2]).iloc[0]
    k = (anc.lthr - (anc.rhr28 + 26.0)) / anc.threshold_speed
    df = pq.load(sys.argv[1], anc.threshold_speed)
    ha.FIRST, ha.LAST = "2025-01-01", "2025-12-31"
    out = ha.table(df, k, ha.FIRST, ha.LAST)
    ha.slope_test(out, k, "exploration 2025")
    ha.ratio_line(out, "hrk", "ef", "exploration 2025 (reproduction of the researcher's 1.51)")
    win = pq.cohort(df, pq.BAND)
    win = win[(win.date >= ha.FIRST) & (win.date <= ha.LAST)]
    t = win.day.to_numpy()
    y = (win.hr - k * win.v).to_numpy()
    i, j = np.triu_indices(len(t), 1)
    m = np.abs(t[j] - t[i]) <= 7
    noise = math.sqrt(0.5 * float(np.mean((y[j][m] - y[i][m]) ** 2)))
    ha.simulate(df, k, noise, 400)
    return 0


if __name__ == "__main__":
    sys.exit(main())
