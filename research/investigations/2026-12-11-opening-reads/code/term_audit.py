"""Audit the labels of the brief's training-dose part: is each one's meaning stated anywhere the athlete's Claude
reads, and does a second reading exist that would move a coaching decision?

Exploratory. Inputs (private, generated): the brief rendered from traen's own fixtures by ``render_brief.py`` and the
coach-visible text written by ``corpus.py``. Each label below is as the dose part prints it on the fixtures'
largest day; ``gold`` is what traen's code means by it (the module named), ``alt`` a reading the label's words allow,
``moves`` the decision the difference would touch. ``brief_says`` is where the brief itself states the meaning, or
None (judged by reading the rendered brief; recorded here, before the counts). ``ambiguous`` is the researcher's
judgement, made label by label before any count was taken: ``alt`` is a natural reading of the printed words AND it
moves ``moves``. The judgement is what the frozen model test (prereg.md) puts to a model; it is no finding by itself.

  .venv/bin/python research/investigations/2026-12-11-opening-reads/code/term_audit.py

Prints counts only; writes the per-label table to the private folder.
"""
from __future__ import annotations

import json
import os
import pathlib
from typing import NamedTuple

PRIV = pathlib.Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(pathlib.Path.home() / "traen-research-private"))) \
    / "2026-12-11-opening-reads"


class Label(NamedTuple):
    term: str          # searched verbatim
    line: str          # the dose line it is on
    gold: str
    alt: str | None
    moves: str | None
    brief_says: str | None
    ambiguous: bool


L = Label
LABELS = [
    L("goal:", "head", "next open goal, its priority letter and the weeks to it", None, None, None, False),
    L("next A", "head", "the next A-priority goal, when it differs from the next goal", None, None, None, False),
    L("absorbed_28d", "absorbed", "done against planned per sport over the 28 days to today (dose.ABSORBED_COLUMNS)",
      "load the athlete has adapted to or tolerated", "whether recent load is safe to build on", None, True),
    L("unplanned_min", "absorbed", "minutes done with no planned session matched", None, None, None, False),
    L("commitment_min", "absorbed", "minutes of operator-held commitments (e.g. a commute), not coaching sessions",
      "minutes the athlete committed to train", "whether commute riding counts as training dose", None, True),
    L("missed", "absorbed", "planned sessions in the 28 days not done", None, None, None, False),
    L("one basis per activity", "time_in_zone", "each activity counted once, on its load's zone basis (intensity_done)",
      None, None, "time_in_zone_28d line", False),
    L("low", "time_in_zone", "the low domain of the one domain table: below the first threshold (intensity_domains)",
      "Z1 only, or 'easy' as the athlete felt it", "how much of the 28 days was below LT1 for a polarised check",
      None, True),
    L("mid", "time_in_zone", "between the first and second thresholds", "zone 3 alone, or moderate RPE",
      "intensity distribution judgement", None, True),
    L("by avg HR only", "time_in_zone", "summary-only activities held whole in their average HR's zone, counted apart",
      None, None, "time_in_zone_28d line", False),
    L("unzoned", "time_in_zone", "duration with no zone minutes on any basis", None, None, None, False),
    L("zoned on", "time_in_zone", "the anchors that zoned the counted minutes", None, None, None, False),
    L("stale very_stale", "anchors", "pipeline status 'stale' then staleness band 'very_stale' (two fields)",
      "one status said twice, or 'very stale' without knowing the anchor is still used to zone",
      "whether zones and loads on this anchor are trusted; when to retest", None, True),
    L("current aging", "anchors", "status current, staleness band aging (182 fresh days passed for an LTHR)",
      "a contradiction (current yet aging) or a declining fitness reading", "whether to retest", None, True),
    L("talk", "anchors", "LT1 from a talk test", None, None, None, False),
    L("calibration", "calibration", "median of recorded / planned run load over 60 days (load_calibration)",
      "planned / recorded (the reverse), so 1.10 read as the plan over-forecasting",
      "whether planned run loads understate the athlete's real load", None, True),
    L("IQR", "calibration", "interquartile range of the ratio", None, None, None, False),
    L("recorded hr 6; planned pace 6", "calibration", "the bases counted: 6 recordings on HR, 6 forecasts on pace",
      "6 runs with HR, 6 with pace (different runs)", "how much the ratio is a basis mismatch", None, True),
    L("deviations_28d", "deviations", "the review items' deviations by cause over 28 days", None, None, None, False),
    L("no review", "deviations", "no review item in the 28 days", "no deviation happened",
      "whether missed sessions had causes", None, True),
    L("7d mean (n) vs 28d before (n, ill out), 3d mean", "latest",
      "a 7-night mean with its nights, against the 28 nights before (illness nights excluded), then a 3-night mean",
      None, None, "latest line, said once", False),
    L("typical", "latest", "the HRV band's word: inside the athlete's own band (latest_readings)",
      "a population-typical value", "whether HRV supports a hard session", None, True),
    L("normal", "latest", "the resting HR or sleep band's word: inside the athlete's own band",
      "clinically normal", "readiness", None, True),
    L("watch estimate", "latest", "sleep minutes as the watch estimates them", None, None, "latest line", False),
    L("onset", "latest", "the night's habitual sleep onset after the evening's last finish (D237)",
      "the onset of illness or symptoms", "readiness after a late session", None, True),
    L("RPE/feel", "latest", "session RPE and feel (1 very weak to 5 very strong)", None, None,
      "latest line gives the feel scale", False),
    L("easy runs HR at pace", "latest", "average HR less k x speed over easy runs, recent 21d vs the 56d before",
      "the HR at one fixed pace", None, "latest line", False),
    L("pace 0.79 vs 0.81", "latest", "median average speed / threshold speed of those runs (hr_at_pace)",
      "a pace in min/km or a decimal of an hour", "whether the HR change came from running faster", None, True),
    L("check-in answer none in 28d", "latest", "no check-in answered in 28 days", None, None, None, False),
    L("unload", "week", "the week item's role as the coach wrote it", None, None, None, False),
    L("baseline done", "week", "the 28-day baseline is executed (no planned days in it)", None, None, None, False),
    L("1 of 28d planned", "week", "the projected baseline holds 1 planned day of its 28",
      "one planned session in the next 28 days", "how much the projected average can be trusted", None, True),
    L("load at low confidence", "week", "sessions whose load estimate is low confidence, by reason", None, None,
      None, False),
    L("anchor_unusable", "week", "no usable anchor for the session's load basis", None, None, None, False),
    L("coarse_strength", "week", "a strength load on a coarse flat estimate", None, None, None, False),
    L("flat rate only", "week", "the swim's load on the flat rate (50 an hour), outside that count", None, None, None,
      False),
    L("planned_load", "sports", "planned load with the bases it stands on, no cross-sport total", None, None, None,
      False),
    L("vs_prev_week_min", "sports", "planned minutes less the previous week's (done, or done+planned), signed",
      None, None, "sports label says the basis", False),
    L("avg_week_min_28d", "sports", "the 28-day weekly average of minutes (done, or projected)", None, None, None,
      False),
    L("longest_30d_min", "sports", "the longest session in the 30 days before, dated, done or projected", None, None,
      None, False),
    L("run_spike", "run_spike", "the longest planned run against the 30-day longest, by minutes and by distance",
      None, None, None, False),
    L("equals", "run_spike", "the comparison's word: the planned longest equals the reference", None, None, None,
      False),
    L("intensity:", "intensity", "planned minutes per sport by domain (low, mid, high)",
      "time in zone done", "planned vs done intensity", None, True),
    L("quality, not hard", "hard", "quality sessions that are not hard (tempo, sweet spot) (audit spacing)", None,
      None, None, False),
    L("seam", "hard", "the previous week's last hard session, for spacing across the week boundary",
      None, None, None, False),
    L("training days in a row", "days", "training days in a row into the week (done to yesterday, then planned)",
      None, None, None, False),
    L("long", "days", "the session's own workout type says long", None, None, None, False),
    L("d7", "days", "the strength session's authored difficulty, 7 (7 or more is hard: plan_vocabulary)",
      "day 7 of a cycle, or a 7-day something", "whether the strength day counts as hard for spacing", None, True),
    L("load 57", "days", "the day's estimated training load (TSS-like units, the load model's)", None, None, None,
      False),
]


def main() -> None:
    corpus = {p.stem: p.read_text() for p in sorted((PRIV / "corpus").glob("*.txt"))}
    every = corpus["definitions"] + corpus["project"]
    rows = []
    for lab in LABELS:
        hits = {name: text.count(lab.term) for name, text in corpus.items()}
        rows.append({**lab._asdict(), "hits": hits, "in_every_conversation": lab.term in every,
                     "anywhere": any(hits.values())})
    (PRIV / "term_audit.json").write_text(json.dumps(rows, indent=1))
    n = len(rows)
    anywhere = sum(r["anywhere"] for r in rows)
    said_in_brief = sum(r["brief_says"] is not None for r in rows)
    unstated = [r for r in rows if not r["anywhere"] and r["brief_says"] is None]
    amb = [r for r in rows if r["ambiguous"]]
    amb_unstated = [r for r in amb if not r["anywhere"] and r["brief_says"] is None]
    print(f"labels {n}; named verbatim anywhere in the coach-visible text {anywhere}; "
          f"meaning said in the brief itself {said_in_brief}; stated nowhere {len(unstated)}")
    print(f"judged ambiguous {len(amb)}; of them stated nowhere {len(amb_unstated)}")
    for r in rows:
        if r["anywhere"]:
            print("  named:", r["term"], {k: v for k, v in r["hits"].items() if v})
    print("ambiguous:", ", ".join(r["term"] for r in amb))


if __name__ == "__main__":
    main()
