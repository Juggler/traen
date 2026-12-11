"""Reviewer's check of a sensor change in the held-out year: about a fifth of 2026's runs with an efficiency figure
carry wrist-optical heart rate (a twentieth in 2025), which the outcome model does not know. The frozen H1 and H3
statistics without those sessions. The wrist sessions' keys (day index, start minute) were fetched with
query_training_data (activities.hr_source) into the private folder's review/wrist_2026.csv.

    uv run --project research python research/investigations/2026-12-11-decision-information/review/sensor.py \
        > "$PRIVATE/review/sensor.txt"
"""
from __future__ import annotations

import csv

from common import build, fmt, h1, h3, heldout, prepare  # sets sys.path
import features  # noqa: E402


def main():
    with open(features.PRIVATE / "review" / "wrist_2026.csv") as f:
        wrist = {(int(r["i"]), int(r["st"])) for r in csv.DictReader(f)}
    # features.build drops the start minute; rebuild the key from the session files in the same order
    sess = [s for s in features.load_sessions(["sess_p1.csv", "sess_p2.csv", "sess_h.csv"]) if features.steady(s)]
    rows, _, _ = build()
    assert len(rows) <= len(sess)
    # rows are emitted in session order for sessions with an outcome; match them back by (i, c) order
    keyed, k = [], 0
    for s in sess:
        if k < len(rows) and rows[k]["i"] == s["i"] and rows[k]["c"] == s["c"]:
            keyed.append((rows[k], (s["i"], int(s["st"]) if s["st"] is not None else -1)))
            k += 1
    assert k == len(rows), (k, len(rows))
    for r, key in keyed:
        r["wrist"] = key in wrist
    ev = heldout(prepare(rows))
    print(f"held-out evaluated sessions with wrist-optical HR: {sum(r['wrist'] for r in ev)} of {len(ev)}")
    for label, sel in (("all (frozen)", ev), ("paired-sensor HR only", [r for r in ev if not r["wrist"]])):
        res = h1(sel)
        n_on, ci = h3(sel)
        print(fmt(label, res, n_on, ci))


if __name__ == "__main__":
    main()
