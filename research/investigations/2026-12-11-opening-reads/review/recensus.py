"""Reviewer's re-census of the 16 labels the audit judged ambiguous: where, in any words, does text the athlete's
Claude can read state what each means, and does a second reader judge a decision-moving second reading credible?

The researcher's census (``code/term_audit.py``) counts a label as stated when its printed string occurs verbatim
in the coach-visible corpus. That is both too strict (a meaning can be stated without the label's string, and a
label carrying the fixture's numbers can never occur verbatim) and too loose (``low`` occurs inside "below"). This
re-census instead names, per label, the evidence that states or settles its meaning, and checks that each evidence
string is really there: in the rendered brief (``briefs/largest.txt``), the corpus ``code/corpus.py`` wrote
(definitions, skills, Project block, contract), or the code that prints another read's text (the overview's default
thresholds section, ``session_context``, ``week_review``), or, marked ``code``, the module that says what traen means.

Where each tier is read (the call reports, 18 put_sessions visits): the brief before 15, the contract before 11,
``athlete_overview`` before 8; ``session_context`` and ``week_review`` only when called. The ``judged`` column is the
reviewer's own reading, made label by label before the tallies were printed; it is a second rater, not a fact.

  .venv/bin/python research/investigations/2026-12-11-opening-reads/review/recensus.py

Reads the researcher's private files and repository code; prints counts and label names only (synthetic text).
"""
from __future__ import annotations

import os
import pathlib
import re
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parents[4]
PRIV = pathlib.Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(pathlib.Path.home() / "traen-research-private"))) \
    / "2026-12-11-opening-reads"

#: Where each source is read: the tier a statement there reaches.
SOURCES = {
    "brief": ("brief itself", lambda: (PRIV / "briefs" / "largest.txt").read_text()),
    "definitions": ("every conversation", lambda: (PRIV / "corpus" / "definitions.txt").read_text()),
    "contract": ("the contract", lambda: (PRIV / "corpus" / "contract.txt").read_text()),
    "overview": ("an opening read (athlete_overview, default set)",
                 lambda: (ROOT / "traen/analytics/overview/sections_context.py").read_text()),
    "session_context": ("another read's result",
                        lambda: (ROOT / "traen/analytics/session_analysis/context.py").read_text()),
    "week_review": ("another read's result", lambda: (ROOT / "traen/analytics/hr_at_pace.py").read_text()),
    "code": ("not coach-visible (what traen means)", lambda: "\n".join(
        (ROOT / p).read_text() for p in ("traen/intensity_domains.py", "traen/plan/validation.py"))),
}


class Row(NamedTuple):
    label: str
    #: (source, verbatim string compared whitespace-normalised, kind): ``states`` states or settles the meaning,
    #: ``names`` names it without defining it, ``shows`` is the label in context only, ``means`` is code.
    evidence: tuple[tuple[str, str, str], ...]
    settles: str      # what the evidence states or settles
    judged: str       # "credible", "weak" or "not ambiguous": the reviewer's reading
    why: str


#: Evidence strings used by more than one row.
STATUSES = ("definitions", "each threshold anchor's status (current, provisional, stale, unsupported)", "names")
BANDS = ("overview", "staleness bands, days since the evidence (fresh / aging / stale, beyond = very stale)", "states")
BASELINES = ("definitions", "HRV, resting HR, sleep and weight against the athlete's baselines", "states")
HABITUAL = ("session_context", "the night's habitual onset from the sleep windows of the 28 nights before", "states")

ROWS = [
    Row("absorbed_28d", (("brief", "sport sessions_done sessions_planned missed planned_min done_min unplanned_min "
                          "commitment_min", "states"),),
        "the table's content, by its column names right below the label",
        "weak", "the content is printed; the risk is the word's connotation (tolerated), not a misread table"),
    Row("commitment_min", (("definitions", "and the standing commitments' expected load", "names"),
                           ("brief", "bike 30 commitment", "shows")),
        "named in training_forecast's definition and on each weekday's line; never defined",
        "weak", "the weekday pattern reads as a commute; 'minutes committed to train' is not a natural reading"),
    Row("low", (("code", '"Z2": _z("low", "endurance")', "means"),),
        "nothing coach-visible; in code low holds Z1 and Z2",
        "weak", "three bands read as easy / middle / hard; 'Z1 only' is not a natural reading"),
    Row("mid", (("code", '"Z4": _z("mid", "threshold")', "means"),),
        "nothing coach-visible; in code mid holds tempo and threshold zones",
        "credible", "read as tempo or zone 3 alone, threshold minutes are miscounted for a distribution check"),
    Row("stale very_stale", (STATUSES, BANDS),
        "the status words in thresholds' definition; the bands and their days in the overview's default section 2",
        "weak", "either reading says the anchor is old and due a retest; no decision turns on one field or two"),
    Row("current aging", (STATUSES, BANDS),
        "as above", "weak", "'current but getting old' is the natural reading and the gold"),
    Row("calibration", (("brief", "calibration: recorded run load median 1.10 of planned", "states"),),
        "the direction, in words on the line itself (recorded as a share of planned)",
        "not ambiguous", "the census's lead example ('no stated direction') is contradicted by the printed line"),
    Row("recorded hr 6; planned pace 6",
        (("brief", "(n 6, IQR 1.10-1.10; recorded hr 6; planned pace 6)", "states"),),
        "n 6 on the same line: six pairs, so the same six runs on both sides",
        "weak", "'different runs' contradicts n 6 printed beside it"),
    Row("no review", (), "nothing", "credible",
        "beside a table of missed sessions, 'no review' reads as 'no deviation' as easily as 'no review written'"),
    Row("typical", (BASELINES, ("brief", "vs 59 (28) typical", "shows")),
        "wellness's definition: against the athlete's baselines; the line prints the 28-night reference first",
        "weak", "population norms are not a natural reading after 'vs 59 (28)'"),
    Row("normal", (BASELINES, ("brief", "vs 46 (28) normal", "shows")),
        "as above", "weak", "as above; 'clinically normal' would make a reader more cautious, not less"),
    Row("onset", (HABITUAL, ("brief", "onset 21:25", "shows"), ("brief", "onset 2026-11-26", "shows")),
        "habitual onset stated in session_context's result; the brief uses onset for a clock time and an episode date",
        "credible", "the natural misreading is 'fell asleep at 21:25 that night', which neither the audit nor the "
                    "quiz offers; illness onset is not natural beside a clock time"),
    Row("pace 0.79 vs 0.81", (("week_review", "speed ratio (pace)", "states"), ("brief", "pace 0.79 vs 0.81", "shows")),
        "week_review's definition calls it the speed ratio",
        "weak", "a pace of 0.79 min/km is impossible; the residual risk is the direction (speed vs pace ratio)"),
    Row("1 of 28d planned", (("brief", "baseline projected, 1 of 28d planned", "shows"),), "nothing beyond the words",
        "credible", "'one session planned in the next 28 days' is a natural reading of the words"),
    Row("intensity:", (("brief", "intensity: run low 200", "shows"),), "nothing (the contract's intensity is a target)",
        "credible", "in a week that is half past, planned and done minutes are both natural readings"),
    Row("d7", (("contract", "difficulty: 7 # 1-10", "states"), ("brief", "hard: none", "states"),
                  ("code", "strength and other have no reliable hard/easy split", "means")),
        "the field in the contract's general_info; the week's own 'hard:' line says the session is not hard",
        "not ambiguous", "the decision the audit names (hard for spacing) is answered on the same week's hard line"),
]


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _week_block(brief: str, head: str, nxt: str) -> str:
    return brief[brief.index(head):brief.index(nxt)]


def main() -> None:
    texts = {name: _flat(read()) for name, (_, read) in SOURCES.items()}
    missing = [(r.label, src, s) for r in ROWS for src, s, _ in r.evidence if _flat(s) not in texts[src]]
    print(f"labels {len(ROWS)}; evidence strings {sum(len(r.evidence) for r in ROWS)}; not found {len(missing)}")
    for m in missing:
        print("  NOT FOUND:", m)
    # d7: the hard line and the strength session in the same week block.
    brief = (PRIV / "briefs" / "largest.txt").read_text()
    week = _week_block(brief, "2026-W48 this week", "2026-W49 next week")
    print("d7 strength session and 'hard: none' in the same week:",
          "strength lower 45 d7" in week and "hard: none" in week)
    order = list(SOURCES)  # by reach: the brief first, code last
    tiers: dict[str, list[str]] = {}
    for r in ROWS:
        stated = sorted((order.index(s), s) for s, _, kind in r.evidence if kind == "states")
        named = [s for s, _, kind in r.evidence if kind == "names"]
        tier = SOURCES[stated[0][1]][0] if stated else ("named only, never defined" if named
                                                         else "nowhere the coach reads")
        tiers.setdefault(tier, []).append(r.label)
    for tier, labels in tiers.items():
        print(f"meaning first stated or settled in {tier}: {len(labels)} ({', '.join(labels)})")
    scope = [r.label for r in ROWS if any(kind == "states" and s in ("brief", "definitions", "contract")
                                          for s, _, kind in r.evidence)]
    print(f"stated or settled inside the census's own scope (brief, definitions, contract): {len(scope)} "
          f"({', '.join(scope)})")
    for verdict in ("credible", "weak", "not ambiguous"):
        labels = [r.label for r in ROWS if r.judged == verdict]
        print(f"second reader {verdict}: {len(labels)} ({', '.join(labels)})")
    # Agreement with the researcher over all 49 labels: the reviewer read the other 33 as unambiguous too.
    n, a_yes, b_yes = 49, 16, sum(r.judged == "credible" for r in ROWS)
    both_yes, both_no = b_yes, n - a_yes
    observed = (both_yes + both_no) / n
    expected = (a_yes / n) * (b_yes / n) + ((n - a_yes) / n) * ((n - b_yes) / n)
    print(f"agreement over {n} labels {observed:.3f}, chance {expected:.3f}, Cohen's kappa "
          f"{(observed - expected) / (1 - expected):.2f}")


def census_variants() -> None:
    """The researcher's own headline count, 35 of 49 'stated nowhere', under the readings its log and this review
    give the seven verbatim hits; and under a whole-word search (``low`` inside "below" is no hit)."""
    import importlib.util
    import sys

    sys.dont_write_bytecode = True  # no cache in the researcher's code folder
    here = ROOT / "research/investigations/2026-12-11-opening-reads"
    spec = importlib.util.spec_from_file_location("term_audit", here / "code/term_audit.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)  # defines LABELS; main() (which writes) is not called
    corpus = {p.stem: p.read_text() for p in sorted((PRIV / "corpus").glob("*.txt"))}
    labels = audit.LABELS
    in_brief = {lab.term for lab in labels if lab.brief_says is not None}
    verbatim = {lab.term for lab in labels if any(lab.term in text for text in corpus.values())}
    whole = {lab.term for lab in labels
             if any(re.search(rf"(?<![\w]){re.escape(lab.term)}(?![\w])", text) for text in corpus.values())}
    same_sense_log = {"talk"}                      # log.md: only talk occurs in the brief's sense
    # the contract's week role (unload) and run workout type (long) are the brief's sense too
    same_sense_review = {"talk", "unload", "long"}
    n = len(labels)
    for name, stated in (("script (any verbatim hit counts as stated)", verbatim),
                         ("whole-word hits count as stated", whole),
                         ("only same-sense hits count (the log's reading)", same_sense_log),
                         ("only same-sense hits count (this review's reading)", same_sense_review)):
        nowhere = n - len(in_brief) - len(stated - in_brief)
        print(f"census 'stated nowhere', {name}: {nowhere} of {n}")


if __name__ == "__main__":
    main()
    census_variants()
