"""Compare a reviewer's re-run of the researcher's replay with the confirmatory output, per (config, seed, arm,
sampled week): identical brief size, cuts and per-category counts expected for every arm but the two recency
arms, whose bisection breaks ties between items written in the same instant by their random ids.
Usage: uv run --project research python -I <this> <confirm.jsonl> <rerun.jsonl>
"""
import json
import sys

def load(path):
    out = {}
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            if "arm" in r:
                out[(r["config"], r["seed"], r["arm"], r["week"])] = (r["chars"], tuple(r["cuts"]),
                                                                       json.dumps(r["shown"], sort_keys=True))
    return out

a, b = load(sys.argv[1]), load(sys.argv[2])
keys = sorted(b)
same = {arm: [0, 0] for arm in sorted({k[2] for k in keys})}
for k in keys:
    same[k[2]][1] += 1
    same[k[2]][0] += a.get(k) == b[k]
for arm, (n_same, n) in same.items():
    print(f"{arm:12s} identical {n_same} of {n}")
