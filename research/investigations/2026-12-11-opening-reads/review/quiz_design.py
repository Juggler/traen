"""Reviewer's checks of the frozen quiz's items without a model: can they be answered without reading the brief, do
both texts show each quizzed label, and does an item's keyed answer agree with what the brief itself prints?

1. **Surface cues** (Haladyna, Downing and Rodriguez 2002, guideline 24, "keep the length of choices about equal";
   Balepur et al. 2024, choices-only answering; Zhao et al. 2025, a lengthened right option raises accuracy). Two
   responders that never read the brief: ``longest`` picks the longest option; ``overlap`` the option sharing most
   words with the question. Each is scored on the held-out items and run through the prereg's H1 rule as a model
   answering the same way every time (both models alike, so an item is misread when the responder is wrong).
2. **Presence**: each item's label in each of the two quiz texts (``largest``, ``labelled_largest``).
3. **The d7 item against the brief**: whether the keyed option says the session counts as hard, and whether the
   week holding that strength session prints ``hard: none`` (traen's spacing reads a strength session as never hard:
   ``traen/plan/validation.py``, ``_HARD_BY_SPORT``; difficulty 7 or more makes a session *key*,
   ``traen/schemas/plan_vocabulary.py``).

  .venv/bin/python research/investigations/2026-12-11-opening-reads/review/quiz_design.py

Reads the private held-out file (its sha256 checked against prereg.md) and prints counts and item ids only, never an
item's wording, so the held-out set stays usable once its faults are fixed.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re

PRIV = pathlib.Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(pathlib.Path.home() / "traen-research-private"))) \
    / "2026-12-11-opening-reads"
FROZEN_SHA = "f09fb0424078a303e2ef051dffa666450aebe933ecefe24bccbf689e44418aa0"
STOP = {"the", "a", "an", "of", "in", "on", "to", "is", "what", "does", "do", "that", "it", "its", "and", "or", "by",
        "for", "with", "this", "say", "says", "mean", "line", "reads", "report", "are", "be", "as", "at", "from"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]+", text.casefold()) if w not in STOP}


def h1(misread_a: int, misread_c: int) -> str:
    """The prereg's H1 decision on counts alone (its run-failure clause aside)."""
    if misread_c >= 2:
        return "undecided"
    return "supported" if misread_a >= 2 else "refuted"


def main() -> None:
    raw = (PRIV / "quiz" / "questions.json").read_bytes()
    print("held-out file sha256 matches prereg:", hashlib.sha256(raw).hexdigest() == FROZEN_SHA)
    items = json.loads(raw)
    groups = {"ambiguous": [i for i in items if i["group"] == "ambiguous"],
              "control": [i for i in items if i["group"] == "control"]}

    # 1. Surface cues.
    for group, its in groups.items():
        longest = sum(max(range(4), key=lambda k: len(i["options"][k])) == i["gold"] for i in its)
        strict = sum(all(len(i["options"][i["gold"]]) > len(o) for k, o in enumerate(i["options"]) if k != i["gold"])
                     for i in its)
        def distractors(i: dict) -> float:
            return sum(len(o) for k, o in enumerate(i["options"]) if k != i["gold"]) / 3

        ratio = sum(len(i["options"][i["gold"]]) / distractors(i) for i in its) / len(its)
        print(f"{group}: keyed option strictly longest in {strict} of {len(its)}; mean keyed length / mean distractor "
              f"length {ratio:.2f}")
        print(f"  'longest' responder right on {longest} of {len(its)}")
    # Ties are broken against the keyed option (the file keeps it first; the run shuffles), so a cue's score is a
    # lower bound; the expected score under a random tie-break is printed beside it.
    def against_key(i: dict, score) -> tuple[int, float]:
        scores = [score(i, k) for k in range(4)]
        top = [k for k in range(4) if scores[k] == max(scores)]
        pick = next((k for k in top if k != i["gold"]), i["gold"])
        return pick, (1 / len(top) if i["gold"] in top else 0.0)

    cues = {
        "longest": lambda i, k: len(i["options"][k]),
        "overlap": lambda i, k: len(_words(i["options"][k]) & _words(i["q"] + " " + i["label"])),
    }
    for name, score in cues.items():
        miss = {g: [i["id"] for i in its if against_key(i, score)[0] != i["gold"]] for g, its in groups.items()}
        expected = {g: sum(against_key(i, score)[1] for i in its) for g, its in groups.items()}
        right = {g: len(groups[g]) - len(m) for g, m in miss.items()}
        print(f"responder '{name}' (never reads the brief), ties against the key: ambiguous {right['ambiguous']}/16, "
              f"control {right['control']}/16, wrong on {miss['ambiguous'] + miss['control']}; prereg H1 -> "
              f"{h1(len(miss['ambiguous']), len(miss['control']))}; random tie-break expects "
              f"{expected['ambiguous']:.1f}/16 and {expected['control']:.1f}/16")

    # 2. Presence of each label in each quiz text.
    for case in ("largest", "labelled_largest"):
        text = (PRIV / "briefs" / f"{case}.txt").read_text()
        absent = [i["id"] for i in items if i["label"].split(" (")[0] not in text]
        print(f"labels absent from the {case} text: {absent or 'none'}")

    # 3. The d7 item against the brief it quizzes.
    d7 = next(i for i in items if i["label"] == "d7")
    keyed_hard = d7["options"][d7["gold"]].casefold().startswith("yes")
    brief = (PRIV / "briefs" / "largest.txt").read_text()
    week = brief[brief.index("2026-W48 this week"):brief.index("2026-W49 next week")]
    print(f"{d7['id']} (d7): keyed answer says the session counts as hard: {keyed_hard}; the same week prints "
          f"'hard: none' beside the d7 strength session: {'hard: none' in week and 'strength lower 45 d7' in week}")


if __name__ == "__main__":
    main()
