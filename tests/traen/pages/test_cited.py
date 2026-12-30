"""A reason's ids in words (``traen.pages.dashboard.cited.in_words``): on production, 49 of the Plan
screen's 50 changes cited the store's ids, 352 in all (2026-12-03)."""

from __future__ import annotations

import pytest

from traen.pages.dashboard.cited import cited_ids, in_words

GATE, NOTE, FACT, OTHER = "i_gatebase2ex1", "i_note00000001", "i_fact00000001", "i_unknown00001"
RIDE, GONE = "s_ride000001", "s_gone000001"
ASKED, UNKNOWN_ASKED = "q_5e5e84ee7c", "q_045a84e396"
WOKEN = "wake_0a1b2c3d4e"
NAMES = {GATE: "“Base 2 exit”", NOTE: "a note", FACT: "a fact", RIDE: "“Long ride”", ASKED: "“How is the calf?”"}


@pytest.mark.parametrize(("reason", "read"), [
    # A bracketed citation of ids alone goes, whatever words and joins it carries.
    (f"Strength A on Wed ({RIDE}, {GONE}).", "Strength A on Wed."),
    (f"Set into the camp (weeks {GATE} and {NOTE}; phase {FACT}) as planned.", "Set into the camp as planned."),
    (f"Warm-ups added, as asked (fact {FACT}; {RIDE}, {GONE}).", "Warm-ups added, as asked."),
    # An id in a sentence reads as what it names; a kind's word before a hidden kind folds into it.
    (f"On 1 Dec: {FACT} rested on it, and note {NOTE} gains.", "On 1 Dec: a fact rested on it, and a note gains."),
    (f"Now tested by {GATE}.", "Now tested by “Base 2 exit”."),
    (f"Kept: R13 {GATE}, R23 {OTHER}.", "Kept: R13 “Base 2 exit”, R23 an item."),
    (f"{RIDE} moves to Thursday; session {GONE} is gone.", "“Long ride” moves to Thursday; a removed session is gone."),
    # A check-in's id alike: its question, or its kind's word when it is not known.
    (f"Read off {ASKED}; check-in {UNKNOWN_ASKED} asked it before.",
     "Read off “How is the calf?”; a check-in asked it before."),
    # A wake-up's is what the app calls it, and a hyphened word before an id in brackets goes with it.
    (f"Saturday waits for wake-up {WOKEN} (check-in {ASKED}).", "Saturday waits for a follow-up."),
    # A stand-in that opens a sentence, or folds a capitalised word, opens with a capital.
    (f"{FACT} holds. Note {NOTE} gains. {GONE} went.", "A fact holds. A note gains. A removed session went."),
    # Brackets without ids stay, and so does a revert's suffix.
    ("A long run (65 min) stays (revert to r3).", "A long run (65 min) stays (revert to r3)."),
])
def test_a_reasons_ids_read_as_words(reason, read):
    assert in_words(reason, NAMES) == read


def test_the_ids_a_reason_cites():
    assert cited_ids([f"x {GATE} and {RIDE}", None, "s_short"]) == {GATE, RIDE}
