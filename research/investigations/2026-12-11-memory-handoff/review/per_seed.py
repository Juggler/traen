"""Reviewer's re-analysis of the confirmatory replay's JSON lines (synthetic data only).

Per (config, seed, arm): durable-fact coverage as in confirm_analysis.py. Prints, per config, the per-seed
IPS - traen differences, the percentile-bootstrap interval the prereg froze and a Student-t interval over the
8 seeds (n = 8 is small for a percentile bootstrap), and the coverage of the categories the IPS rule takes out
of the index (week_past, phase_ended, window_fact_ended), which the frozen metric does not count.
Usage: uv run --project research python -I <this> <confirm.jsonl>
"""
import json
import statistics
import sys
from collections import defaultdict

from scipy import stats as st

rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
rows = [r for r in rows if "arm" in r]
cover = defaultdict(list)
cat = defaultdict(lambda: [0, 0])
chars_cut = defaultdict(list)
for r in rows:
    key = (r["config"], r["seed"], r["arm"])
    o, s = r["shown"]["durable_fact"]
    if o:
        cover[key].append(s / o)
    for c in ("week_past", "phase_ended", "window_fact_ended", "note"):
        o, s = r["shown"][c]
        cat[(r["config"], r["arm"], c)][0] += o
        cat[(r["config"], r["arm"], c)][1] += s
    if r["cuts"]:
        chars_cut[(r["config"], r["arm"])].append(r["chars"])

for config in sorted({k[0] for k in cover}):
    seeds = sorted({k[1] for k in cover if k[0] == config})
    d = [statistics.fmean(cover[(config, s, "ips")]) - statistics.fmean(cover[(config, s, "traen")]) for s in seeds]
    m, sd = statistics.fmean(d), statistics.stdev(d)
    half = st.t.ppf(0.975, len(d) - 1) * sd / len(d) ** 0.5
    print(f"{config}: per-seed ips-traen {' '.join(f'{x:+.2f}' for x in d)}; mean {m:+.3f}, sd {sd:.3f}, "
          f"t 95% {m - half:+.3f} to {m + half:+.3f}; min seed {min(d):+.3f}")
    for arm in ("traen", "ips", "recency", "ips_recency"):
        shares = " ".join(f"{c}={cat[(config, arm, c)][1] / max(1, cat[(config, arm, c)][0]):.2f}"
                          for c in ("week_past", "phase_ended", "window_fact_ended", "note"))
        cc = chars_cut[(config, arm)]
        size = f"; chars on cut days median {statistics.median(cc):,.0f}" if cc else ""
        print(f"   {arm:12s} {shares}{size}")
