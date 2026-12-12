"""Reviewer: the private wellness export against an independent query of the snapshot (monthly counts and sums of the
three overnight metrics, saved privately as review/monthly_check_query.json by the reviewer). Prints, per month and
metric, whether the export's count and sum agree with the query's (truncated and rounded casts); values stay private.

    uv run --project research python research/investigations/2026-12-11-shown-numbers-noise/review/check_export.py
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "code"))
from load import load, private_dir  # noqa: E402

q = json.loads((private_dir() / "review" / "monthly_check_query.json").read_text())
cols = q["columns"]
rows = [dict(zip(cols, r)) for r in q["rows"]]
exp = load("well_202[456]*.txt")
agg: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
for day, vals in exp:
    for m, v in vals.items():
        if v is not None:
            agg[day.strftime("%Y-%m")][m].append(v)
names = {"overnight_hrv": ("n_hrv", "s_hrv", "s_hrv_r"), "resting_hr": ("n_rhr", "s_rhr", "s_rhr_r"),
         "sleep_duration": ("n_sl", "s_sl", "s_sl_r")}
out = []
bad = 0
for r in rows:
    mon = r["month"]
    if mon not in agg:
        out.append(f"{mon}: not in the export")
        continue
    for m, (n, s, sr) in names.items():
        v = agg[mon][m]
        n_ok = len(v) == r[n]
        # the export holds whole units; the query's raw sum differs from a truncated cast by the fractions
        s_ok = abs(sum(v) - r[sr]) < 0.5 or abs(sum(v) - math.floor(r[s])) <= r[n]
        bad += (not n_ok) + (not s_ok)
        out.append(f"{mon} {m}: count {'ok' if n_ok else 'DIFF'}; sum {'ok' if s_ok else 'DIFF'}"
                   f" (export minus rounded query {sum(v) - r[sr]:+.0f})")
out.append(f"mismatches: {bad}")
(private_dir() / "review" / "check_export.txt").write_text("\n".join(out) + "\n")
print(f"mismatches: {bad} (details in the private folder)")
