"""C2 of prereg.md: traen's stored HR load against its pace load on the owner's runs, one window.

Reads a JSON export of `query_training_data` ({"columns": [...], "rows": [...]}) with at least date, load,
load_basis, hr_load, flags and temperature_c, kept in the private folder. Prints only statistics.

Usage (from the repository's root):
  uv run --project research python -I research/investigations/2026-12-11-load-model-assumptions/confirm_runs.py <json>
"""

from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import sys
from pathlib import Path

from scipy import stats as ss

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from research.lab.stats import block_bootstrap_ci  # noqa: E402

ANCHOR_TEST = dt.date(2026, 4, 15)
BAND = (0.8, 1.25)


def main(path: Path) -> None:
    data = json.loads(path.read_text())
    rows = [dict(zip(data["columns"], r)) for r in data["rows"]]
    runs = sorted(
        (r for r in rows if r["load_basis"] == "pace" and r["hr_load"] and r["hr_load"] > 0 and r["load"]
         and r["load"] > 0 and "athlete_flagged" not in (r.get("flags") or "")),
        key=lambda r: r["date"],
    )
    ratios = [r["hr_load"] / r["load"] for r in runs]
    print(f"C2 runs analysed: {len(runs)} (of {len(rows)} rows)")
    ci = block_bootstrap_ci(ratios, statistics.median, draws=2000, seed=0)
    print(f"PRIMARY median hr_load/load {ci.estimate:.3f} [{ci.low:.3f}, {ci.high:.3f}] "
          f"(moving-block bootstrap, block {ci.block_length}, {ci.draws} draws)")
    logs = [math.log(x) for x in ratios]
    med = statistics.median(logs)
    print(f"secondary: robust SD of the log ratio {1.4826 * statistics.median(abs(v - med) for v in logs):.3f}")
    below = sum(x < BAND[0] for x in ratios)
    above = sum(x > BAND[1] for x in ratios)
    sign_p = ss.binomtest(below, below + above, 0.5).pvalue if below + above else float("nan")
    print(f"secondary: below {BAND[0]}: {below}; above {BAND[1]}: {above}; two-sided sign test p {sign_p:.3g}")
    days = [(dt.date.fromisoformat(r["date"]) - ANCHOR_TEST).days for r in runs]
    rho = ss.spearmanr(days, logs)
    print(f"secondary: Spearman log ratio vs days since the anchor test {rho.statistic:.3f} (p {rho.pvalue:.3g})")
    temp = [(r["temperature_c"], v) for r, v in zip(runs, logs) if r.get("temperature_c") is not None]
    if len(temp) > 2:
        rho_t = ss.spearmanr(*zip(*temp))
        print(f"secondary: Spearman log ratio vs air temperature {rho_t.statistic:.3f} (p {rho_t.pvalue:.3g}, "
              f"n {len(temp)})")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
