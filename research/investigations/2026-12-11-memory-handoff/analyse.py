"""Summarise replay output (JSON lines) per arm: sizes, cuts, and the share of open items of each category
printed with their id. Usage: uv run --project research python <this> <jsonl> [config ...]."""
import json
import sys
from collections import defaultdict

rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
summaries = [r for r in rows if "summary" in r]
rows = [r for r in rows if "arm" in r]
configs = sys.argv[2:] or sorted({r["config"] for r in rows})
for s in summaries:
    if s["summary"]["refusals"]:
        print("refusals", s["config"], s["summary"]["seed"], s["summary"]["refusals"][:3])
for config in configs:
    print(f"== {config}")
    by_arm = defaultdict(list)
    for r in rows:
        if r["config"] == config:
            by_arm[r["arm"]].append(r)
    for arm, rs in by_arm.items():
        n = len(rs)
        index_cut = sum("index to its counts" in r["cuts"] for r in rs) / n
        deeper = sum(len([c for c in r["cuts"] if c != "index to its counts"]) > 0 for r in rs) / n
        chars = sum(r["chars"] for r in rs) / n
        tot = defaultdict(lambda: [0, 0])
        for r in rs:
            for c, (o, s) in r["shown"].items():
                tot[c][0] += o
                tot[c][1] += s
        cats = " ".join(f"{c}={s / o:.2f}({o / n:.1f})" for c, (o, s) in tot.items() if o)
        print(f"{arm:12s} n={n} chars={chars:,.0f} index_cut={index_cut:.2f} deeper_cut={deeper:.2f} | {cats}")
