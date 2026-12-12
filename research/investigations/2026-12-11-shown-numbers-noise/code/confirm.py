"""The confirmatory analysis frozen in ../prereg.md, run once with `python -m research.lab confirm`.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/code/confirm.py \
        <file pattern> <first day> <last day> [ill-days file]

Steps: (0) validity: rules_np against traen's own functions on the window (traen_rules.py's output, made first with
traen's .venv); (1) the two primary hypotheses at Bonferroni alpha 0.05/2 under the `resample` null, 400 draws;
(2) secondaries at alpha 0.05: the resting-HR control (H2), the sleep word's NOR, every E7 and E3, and the `gauss`
and `weekly` nulls."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from analysis import run  # noqa: E402
from load import load, private_dir  # noqa: E402
from rules_np import shown  # noqa: E402

pattern, first, last = sys.argv[1:4]
ill_name = sys.argv[4] if len(sys.argv) > 4 else None
ill = frozenset()
if ill_name:
    ill = frozenset(dt.date.fromisoformat(x.strip()) for x in open(private_dir() / "data" / ill_name) if x.strip())
f, l = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
touched = {d + dt.timedelta(days=k) for d in ill for k in range(35)}

# (0) validity
rows = load(pattern)
dl = [d for d, _ in rows]
tr = pd.read_csv(private_dir() / "traen_rules_confirm.csv")
print("step 0, rules_np against traen's functions on the window's scored days (illness-touched days left out):")
for m in ("overnight_hrv", "resting_hr", "sleep_duration"):
    x = np.array([v[m] if v[m] is not None else np.nan for _, v in rows])
    if m == "overnight_hrv":
        x = np.log(x)
    s = shown(x, m)
    keep = [i for i, d in enumerate(dl) if f <= d <= l and d not in touched and not np.isnan(s["sign"][i])]
    t = tr[tr.metric == m].set_index("day")
    dis = 0
    for i in keep:
        w = str(t.loc[dl[i].isoformat(), "word"])
        sign = -1 if w.startswith("low") else (1 if w.startswith("high") else 0)
        dis += sign != s["sign"][i]
    print(f"  {m}: {len(keep)} days, sign disagreements {dis}")

# (1) primaries
A = 0.05 / 2
out, res = run(pattern, first, last, draws=400, null="resample", alpha=A, ill=ill)
print("\nstep 1, primaries (resample null, alpha 0.05/2):\n" + "\n".join(out))
hrv, slp = res["overnight_hrv"], res["sleep_duration"]


def verdict(lo, hi, cut, want_above):
    if want_above:
        return "supported" if lo > cut else ("refuted" if hi < cut else "undecided")
    return "supported" if hi < cut else ("refuted" if lo > cut else "undecided")


print("\nH1 HRV band word NOR >= 0.5:", verdict(hrv["nor"][1], hrv["nor"][2], 0.5, True), hrv["nor"])
h3 = [verdict(r["e3"][1], r["e3"][2], 0.15, False) for r in (hrv, slp)]
h3v = "supported" if all(v == "supported" for v in h3) else ("refuted" if any(v == "refuted" for v in h3) else "undecided")
print("H3 3-night means of HRV and sleep, E3 < 0.15:", h3v, "HRV", hrv["e3"], "sleep", slp["e3"])

# (2) secondaries
print("\nstep 2, secondaries (alpha 0.05):")
for null in ("resample", "gauss", "weekly"):
    out, res2 = run(pattern, first, last, draws=200, null=null, alpha=0.05, ill=ill)
    print("\n".join(out))
    if null == "resample":
        rhr, s2 = res2["resting_hr"], res2["sleep_duration"]
        print("H2 (control) resting-HR 7-day word NOR < 0.5:", verdict(rhr["nor"][1], rhr["nor"][2], 0.5, False),
              rhr["nor"])
        print("S1 sleep 7-day word NOR >= 0.5:", verdict(s2["nor"][1], s2["nor"][2], 0.5, True), s2["nor"])
