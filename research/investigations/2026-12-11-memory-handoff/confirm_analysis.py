"""The frozen analysis of prereg.md over the confirmatory replay's JSON lines.

Per (config, seed, arm): durable-fact coverage, the mean over sampled days holding at least one open
durable fact (a standing fact with no window) of the share of those facts whose id the brief prints.
Per config, the paired per-seed differences of the three comparisons, their mean and a 95 % percentile
bootstrap interval over seeds (independent replays: block length 1, 10,000 draws, seed 0). Then the
decision rules, the cost (the share of sampled days with any cut beyond the index's) and the first week
the index is cut. Prints counts and differences only (all data synthetic).
"""
import json
import statistics
import sys
from collections import defaultdict

import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))
from research.lab.stats import block_bootstrap_ci  # noqa: E402

rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
refusals = [r for r in rows if "summary" in r and r["summary"]["refusals"]]
rows = [r for r in rows if "arm" in r]
print(f"rows {len(rows)}; replays with a refused write: {len(refusals)}")

cover = defaultdict(list)   # (config, seed, arm) -> per-day coverage
deeper = defaultdict(list)  # (config, seed, arm) -> per-day any deeper cut
first = {}                  # (config, seed, arm) -> first week with any cut
for r in rows:
    key = (r["config"], r["seed"], r["arm"])
    o, s = r["shown"]["durable_fact"]
    if o:
        cover[key].append(s / o)
    deeper[key].append(any(c != "index to its counts" for c in r["cuts"]))
    if r["cuts"] and key not in first:
        first[key] = r["week"]

configs = sorted({k[0] for k in cover})
COMPARISONS = (("ips", "traen", 0.10), ("ips", "recency", 0.0), ("ips_recency", "recency", 0.0))
verdicts = defaultdict(dict)
for config in configs:
    seeds = sorted({k[1] for k in cover if k[0] == config and k[2] == "ips_recency"})
    print(f"\n== {config} ({len(seeds)} seeds)")
    if len(seeds) < 2:
        print("  fewer than two complete seeds: skipped")
        continue
    for arm in ("traen", "ips", "ips_durable", "recency", "ips_recency", "counts_only"):
        c = [statistics.fmean(cover[(config, s, arm)]) for s in seeds]
        d = [statistics.fmean(deeper[(config, s, arm)]) for s in seeds]
        fw = [first.get((config, s, arm), 999) for s in seeds]
        print(f"  {arm:12s} coverage {statistics.fmean(c):.3f}  deeper-cut days {statistics.fmean(d):.3f}  "
              f"first cut week median {statistics.median(fw)} (999: none by week 103)")
    for a, b, bar in COMPARISONS:
        diffs = [statistics.fmean(cover[(config, s, a)]) - statistics.fmean(cover[(config, s, b)]) for s in seeds]
        ci = block_bootstrap_ci(diffs, block_length=1, draws=10_000, seed=0)
        verdict = "above" if ci.low > bar else ("below" if ci.high < bar else "undecided")
        verdicts[(a, b)][config] = verdict
        print(f"  {a} - {b}: {ci.estimate:+.3f} (95 % {ci.low:+.3f} to {ci.high:+.3f}); bar {bar:+.2f}: {verdict}")
    cost = [statistics.fmean(deeper[(config, s, 'ips_durable')]) - statistics.fmean(deeper[(config, s, 'traen')])
            for s in seeds]
    print(f"  cost: ips_durable - traen deeper-cut days {statistics.fmean(cost):+.3f}")

print("\n== decisions")
h1 = verdicts[("ips", "traen")]
above = [c for c, v in h1.items() if v == "above"]
below = [c for c, v in h1.items() if v == "below"]
doses = {c.split("_")[0] for c in above}
if len(above) >= 4 and doses == {"d3900", "d6500"}:
    print(f"H1 supported: above the bar in {len(above)} of {len(h1)} ({', '.join(above)})")
elif len(below) >= 4:
    print(f"H1 refuted: below the bar in {len(below)} of {len(h1)}")
else:
    print(f"H1 undecided: above in {above}, below in {below}")
for key in (("ips", "recency"), ("ips_recency", "recency")):
    print(f"{key[0]} vs {key[1]}: " + ", ".join(f"{c} {v}" for c, v in verdicts[key].items()))
