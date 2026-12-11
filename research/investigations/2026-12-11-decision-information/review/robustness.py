"""Reviewer's robustness grid on the held-out year: the frozen H1 and H3 statistics under the choices the plan did
not need, plus diagnostics of the outcome's noise in the held-out year against the exploration years.

    uv run --project research python research/investigations/2026-12-11-decision-information/review/robustness.py \
        > "$PRIVATE/review/robustness.txt"
"""
from __future__ import annotations

import numpy as np

from common import (LOG, READ, READ_HRV, READ_RS, build, fmt, h1, h3, hc3_wald, heldout, line_panel, line_plan,
                    prepare)
import features

# An illness's first day index is athlete-tied: read from the private folder, never written here.
ILL_FROM = int((features.PRIVATE / "review" / "illness_first_day.txt").read_text().strip())


def steady_variant(if_lo=65, if_hi=100, min_du=20):
    def f(s):
        return (s["fl"] == 0 and s["tier"] == "f" and s["hr"] is not None and s["hr"] >= 90 and s["du"] is not None
                and s["du"] >= min_du and s["ifr"] is not None and if_lo <= s["ifr"] <= if_hi and s["ef"] is not None)
    return f


def main():
    rows, days, curve = build()
    base_rows = prepare(rows)
    ev = heldout(base_rows)

    print("== reproduction of the frozen run")
    r = h1(ev)
    n_on, ci = h3(ev)
    print(fmt("frozen (clip .15, HRV zero-filled, plan lines)", r, n_on, ci))

    print("\n== the outcome's noise: residual variance after the log model (clipped outcome)")
    ex = [x for x in base_rows if 730 <= x["i"] < 1826]
    for label, rs in (("exploration 2023-2025", ex), ("held-out 2026", ev)):
        rr = h1(rs, extra=READ_RS)
        print(f"  {label:24s} n {rr['n']}: residual variance after the log, as a ratio to the plan's 0.0024 "
              f"{rr['s2_base'] / 0.0024:.2f}")
    for c in "RGP":
        sel = [x for x in ev if x["c"] == c]
        if len(sel) > 5:
            v = np.var([x["yc"] for x in sel])
            print(f"  held-out stratum {c}: n {len(sel)}, raw outcome variance / 0.0024 = {v / 0.0024:.2f}")
    # how many past sessions each held-out outcome model was fitted on
    sess = [s for s in features.load_sessions(["sess_p1.csv", "sess_p2.csv", "sess_h.csv"]) if features.steady(s)]
    npast = []
    for k, s in enumerate(sess):
        if 1826 <= s["i"] <= 2169:
            npast.append((s["c"], sum(1 for p in sess[:k] if p["c"] == s["c"] and s["i"] - 365 <= p["i"] < s["i"])))
    for c in "RGP":
        v = [n for cc, n in npast if cc == c]
        if v:
            print(f"  held-out steady {c}: {len(v)} sessions; past same-stratum sessions in the window: "
                  f"min {min(v)}, median {int(np.median(v))}, share under 50: {np.mean([n < 50 for n in v]):.2f}; "
                  f"with an outcome (>=25): {sum(n >= 25 for n in v)}")
    print(f"  held-out sessions with HRV zero-filled: {sum(x['hrv_missing'] for x in ev)} of {len(ev)}")
    print(f"  panel-true lines vs plan lines on held-out mornings: plan {int(sum(line_plan(x) for x in ev))}, "
          f"panel {int(sum(line_panel(x) for x in ev))}")

    print("\n== H1 and H3 under variants (each a fresh look at the spent held-out year; none decides anything)")
    out = []
    for clip in (None, 0.10, 0.20, 0.25):
        e2 = heldout(prepare(rows, clip=clip))
        out.append((f"clip {clip}", e2))
    out.append(("HRV complete cases only", heldout(prepare(rows, hrv="drop"))))
    for lv in (3, 10):
        out.append((f"recent level over {lv} sessions", heldout(prepare(rows, lvl_n=lv))))
    for label, e2 in out:
        r2 = h1(e2)
        n_on2, ci2 = h3(e2)
        print(fmt(label, r2, n_on2, ci2))

    # base-model variants
    for label, base in (("base without the recent level", [c for c in LOG if c != "lvl"]),
                        ("base = sport only (no log at all)", ["isP"]),
                        ("base = sport + recent level only", ["isP", "lvl"])):
        r2 = h1(ev, base=base)
        print(fmt(label, r2, n_on, ci))
    # readings blocks
    for label, extra in (("resting HR and sleep only", READ_RS), ("HRV only", READ_HRV),
                         ("7-day z's only", ["rhr7", "slp7", "hrv7"]), ("one-night z's only", ["rhrn", "slpn", "hrvn"]),
                         ("resting HR only (7-day, night)", ["rhr7", "rhrn"])):
        r2 = h1(ev, extra=extra)
        print(fmt(label, r2, n_on, ci))
    # lines as the panel draws them
    n_on3, ci3 = h3(ev, flag=line_panel)
    print(fmt("H3 with the panel's lines (both sides, HRV high too)", r, n_on3, ci3))
    # lines as regressors
    for x in ev:
        x["L_rhr7"] = float(x["rhr7"] >= 1.0)
        x["L_slp7"] = float(x["slp7"] <= -1.0)
        x["L_hrv"] = float(x["hrv7"] < -0.5)
        x["L_night"] = float(x["rhrn"] >= 1.5 or x["slpn"] <= -1.5)
        x["L_any"] = line_plan(x)
    r2 = h1(ev, extra=["L_rhr7", "L_slp7", "L_hrv", "L_night"])
    print(fmt("the four plan lines as indicators", r2, n_on, ci))
    r2 = h1(ev, extra=["L_any"])
    print(fmt("the any-line indicator, beyond the log", r2, n_on, ci))
    # robust (HC3) test of the six readings
    Fr, pr = hc3_wald(ev)
    print(f"  HC3-robust Wald test of the six readings: F {Fr:.3f}, p {pr:.3f}")
    # sub-samples
    for label, sel in (("runs only", [x for x in ev if x["c"] != "P"]), ("rides only", [x for x in ev if x["c"] == "P"]),
                       ("second half of the held-out year", [x for x in ev if x["i"] >= 1826 + 172]),
                       ("first half of the held-out year", [x for x in ev if x["i"] < 1826 + 172]),
                       ("one session a day (the first)", [x for k, x in enumerate(ev) if k == 0 or ev[k - 1]["i"] != x["i"]]),
                       ("before any recorded illness (rule: its first day)", [x for x in ev if x["i"] < ILL_FROM])):
        base = LOG if len({x["c"] == "P" for x in sel}) > 1 else [c for c in LOG if c != "isP"]
        r2 = h1(sel, base=base)
        n2, c2 = h3(sel)
        print(fmt(label, r2, n2, c2))

    print("\n== steady-filter and conditions-window variants (rebuild the outcome)")
    for label, kw in (("intensity ratio 0.60-1.05", dict(steady=steady_variant(60, 105))),
                      ("intensity ratio 0.70-0.95", dict(steady=steady_variant(70, 95))),
                      ("at least 30 min", dict(steady=steady_variant(min_du=30))),
                      ("conditions window 180 days", dict(window=180)),
                      ("conditions window 730 days", dict(window=730)),
                      ("min 15 past sessions", dict(min_n=15)),
                      ("min 40 past sessions", dict(min_n=40))):
        rw, _, _ = build(**kw)
        e2 = heldout(prepare(rw))
        r2 = h1(e2)
        n2, c2 = h3(e2)
        print(fmt(label, r2, n2, c2))


if __name__ == "__main__":
    main()
