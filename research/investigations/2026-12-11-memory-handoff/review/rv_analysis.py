"""The reviewer's analysis of ``rv_replay.py``'s output (synthetic data only; counts and differences printed).

For each durable-fact rate (the generator's ``d3900_f*`` histories; the dose stub is swept inside each replay)
and each dose stub: durable-fact coverage per seed as the frozen analysis defines it, over the frozen window
(sampled weeks 8 to 103) and over year three (weeks 104 to 155); the IPS - traen difference with the frozen
interval (percentile bootstrap over seeds, 10,000 draws, seed 0) and a Student-t interval; the frozen decision
rule applied to the corrected configurations (dose stub 2,600 and 5,200, so that parts 2 and 3 measure the
3,900 and 6,500 the configurations are named for); ``ips_weeks`` (past weeks and ended phases only) beside
``ips``; the unused budget on cut days; and the index's own size, whole, with and without the rule.
Usage: uv run --project research python -I <this> <rv.jsonl>
"""
import json
import pathlib
import statistics
import sys
from collections import defaultdict

from scipy import stats as st

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[4]))
from research.lab.stats import block_bootstrap_ci  # noqa: E402

rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
summaries = [r for r in rows if "summary" in r]
rows = [r for r in rows if r.get("arm") == "rv"]
print(f"sampled days {len(rows)}; replays {len(summaries)}; refused writes "
      f"{sum(len(s['summary']['refusals']) for s in summaries)}")

WINDOWS = {"weeks 8-103 (frozen)": (8, 103), "weeks 104-155 (year 3)": (104, 155)}
cov = defaultdict(list)       # (config, window, seed, key) -> per-day durable coverage
first_cut = {}                # (config, seed, key) -> first sampled week with a cut
unused = defaultdict(list)    # (config, key) -> 24,000 - chars on cut days (frozen window)
index_size = defaultdict(list)  # (config, arm, week bucket) -> whole index chars
expired_seen = defaultdict(lambda: [0, 0])  # (config, key, category) -> open, shown (frozen window)
for r in rows:
    week = r["week"]
    for key, m in r["m"].items():
        o, s = m["shown"]["durable_fact"]
        for name, (a, b) in WINDOWS.items():
            if a <= week <= b and o:
                cov[(r["config"], name, r["seed"], key)].append(s / o)
        if m["cuts"] and (r["config"], r["seed"], key) not in first_cut:
            first_cut[(r["config"], r["seed"], key)] = week
        if key.endswith("uncut"):
            for bucket in (52, 104, 154):
                if week in (bucket, bucket + 1):
                    index_size[(r["config"], key.split("@")[0], bucket)].append(m["index_chars"])
            continue
        if 8 <= week <= 103:
            if m["cuts"]:
                unused[(r["config"], key)].append(24_000 - m["chars"])
            for c in ("week_past", "phase_ended", "window_fact_ended", "note"):
                expired_seen[(r["config"], key, c)][0] += m["shown"][c][0]
                expired_seen[(r["config"], key, c)][1] += m["shown"][c][1]

configs = sorted({r["config"] for r in rows})
seeds = sorted({r["seed"] for r in rows})
STUBS = (2600, 3900, 5200, 6500, 9000)


def per_seed(config, window, key):
    return [statistics.fmean(cov[(config, window, s, key)]) for s in seeds if cov[(config, window, s, key)]]


def interval(diffs):
    ci = block_bootstrap_ci(diffs, block_length=1, draws=10_000, seed=0)
    m, sd = statistics.fmean(diffs), statistics.stdev(diffs)
    half = st.t.ppf(0.975, len(diffs) - 1) * sd / len(diffs) ** 0.5
    return ci, (m - half, m + half)


verdicts = {}
for window in WINDOWS:
    print(f"\n######## {window}")
    for config in configs:
        print(f"\n== {config}, {len(seeds)} seeds")
        for stub in STUBS:
            t, i = per_seed(config, window, f"traen@{stub}"), per_seed(config, window, f"ips@{stub}")
            diffs = [b - a for a, b in zip(t, i, strict=True)]
            ci, tci = interval(diffs)
            verdict = "above" if ci.low > 0.10 else ("below" if ci.high < 0.10 else "undecided")
            if window.startswith("weeks 8"):
                verdicts[(config, stub)] = verdict
            fw_t = statistics.median(first_cut.get((config, s, f"traen@{stub}"), 999) for s in seeds)
            fw_i = statistics.median(first_cut.get((config, s, f"ips@{stub}"), 999) for s in seeds)
            label = {2600: "parts 2+3 = 3,900 (corrected)", 5200: "parts 2+3 = 6,500 (corrected)",
                     3900: "as frozen d3900", 6500: "as frozen d6500", 9000: "heavier never-cut part"}[stub]
            print(f"  dose stub {stub:5d} [{label}]: traen {statistics.fmean(t):.3f}  ips {statistics.fmean(i):.3f}  "
                  f"ips-traen {ci.estimate:+.3f} (boot {ci.low:+.3f} to {ci.high:+.3f}; t {tci[0]:+.3f} to {tci[1]:+.3f})"
                  f" vs bar 0.10: {verdict}; first cut median week traen {fw_t}, ips {fw_i} (999 none)")
            if stub in (2600, 5200):
                w = per_seed(config, window, f"ips_weeks@{stub}")
                dw = [b - a for a, b in zip(t, w, strict=True)]
                ciw, _ = interval(dw)
                print(f"      ips_weeks (past weeks and ended phases only) {statistics.fmean(w):.3f}: "
                      f"ips_weeks-traen {ciw.estimate:+.3f} ({ciw.low:+.3f} to {ciw.high:+.3f}); "
                      f"share of the ips gain {ciw.estimate / ci.estimate if ci.estimate else float('nan'):.2f}")

print("\n######## the frozen decision rule on the corrected configurations (stubs 2,600 and 5,200)")
corrected = {(c, s): v for (c, s), v in verdicts.items() if s in (2600, 5200)}
above = [k for k, v in corrected.items() if v == "above"]
below = [k for k, v in corrected.items() if v == "below"]
doses = {s for _, s in above}
print(f"above {len(above)} of {len(corrected)}: {above}; below {below}")
print("H1 supported" if len(above) >= 4 and doses == {2600, 5200} else
      ("H1 refuted" if len(below) >= 4 else "H1 undecided"))
print("as frozen (stubs 3,900 and 6,500) on these fresh seeds:",
      {k: v for k, v in verdicts.items() if k[1] in (3900, 6500)})

print("\n######## unused budget on cut days, weeks 8-103 (median, 24,000 less the brief's length)")
for config in configs:
    print(f"  {config}: " + "; ".join(
        f"{key} {statistics.median(unused[(config, key)]):,.0f} (n {len(unused[(config, key)])})"
        for key in (f"traen@{s}" for s in STUBS) if unused[(config, key)]))

print("\n######## the whole index's size in characters (uncut build), median at sampled weeks 52-53, 104-105, 154-155")
for config in configs:
    for arm in ("traen", "ips"):
        print(f"  {config} {arm:5s} " + "  ".join(
            f"wk{b}: {statistics.median(index_size[(config, arm, b)]):,.0f}" for b in (52, 104, 154)
            if index_size[(config, arm, b)]))

print("\n######## what the rule takes out of the index: share of open expired items printed, weeks 8-103")
for config in configs:
    for key in ("traen@2600", "traen@5200", "ips@2600"):
        print(f"  {config} {key:11s} " + " ".join(
            f"{c}={expired_seen[(config, key, c)][1] / max(1, expired_seen[(config, key, c)][0]):.2f}"
            f"(open {expired_seen[(config, key, c)][0] / max(1, len(seeds) * 48):.1f}/day)"
            for c in ("week_past", "phase_ended", "window_fact_ended", "note")))
