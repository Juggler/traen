"""Reviewer's check of the claim's firmest part: resting HR and sleep (the four readings) under the variants that
moved the six-reading verdict to undecided (robustness.py, sensor.py), on the held-out year.

    uv run --project research python research/investigations/2026-12-11-decision-information/review/rs_variants.py \
        > "$PRIVATE/review/rs_variants.txt"
"""
from __future__ import annotations

import csv

from common import READ_HRV, READ_RS, build, h1, heldout, prepare  # sets sys.path
import features  # noqa: E402
from robustness import steady_variant  # noqa: E402


def wrist_keys():
    with open(features.PRIVATE / "review" / "wrist_2026.csv") as f:
        return {(int(r["i"]), int(r["st"])) for r in csv.DictReader(f)}


def tag_wrist(rows, steady=None):
    wrist = wrist_keys()
    f = steady or features.steady
    sess = [s for s in features.load_sessions(["sess_p1.csv", "sess_p2.csv", "sess_h.csv"]) if f(s)]
    k = 0
    for s in sess:
        if k < len(rows) and rows[k]["i"] == s["i"] and rows[k]["c"] == s["c"]:
            rows[k]["wrist"] = (s["i"], int(s["st"]) if s["st"] is not None else -1) in wrist
            k += 1
    assert k == len(rows)
    return rows


def line(label, ev):
    rs = h1(ev, extra=READ_RS)
    hv = h1(ev, extra=READ_HRV)
    print(f"{label:44s} n {rs['n']:4d} | resting HR and sleep pR2 {rs['pr2']:.4f} p {rs['p']:.3f} exact95 upper "
          f"{rs['hi']:.4f} | HRV pR2 {hv['pr2']:.4f} p {hv['p']:.3f} upper {hv['hi']:.4f}")


def main():
    rows, _, _ = build()
    tag_wrist(rows)
    line("frozen", heldout(prepare(rows)))
    line("recent level over 10 sessions", heldout(prepare(rows, lvl_n=10)))
    line("no clip", heldout(prepare(rows, clip=None)))
    line("paired-sensor HR only", [r for r in heldout(prepare(rows)) if not r["wrist"]])
    for lo, hi in ((70, 95), (60, 105)):
        st = steady_variant(lo, hi)
        rw, _, _ = build(steady=st)
        tag_wrist(rw, steady=st)
        line(f"intensity ratio {lo / 100:.2f}-{hi / 100:.2f}", heldout(prepare(rw)))
        if (lo, hi) == (70, 95):
            line("intensity 0.70-0.95, paired-sensor HR only", [r for r in heldout(prepare(rw)) if not r["wrist"]])


if __name__ == "__main__":
    main()
