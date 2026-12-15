"""The health-report vocabulary and its two reading rules (``traen.interactions.health_words``).

One vocabulary and one negation rule serve every reader of the athlete's words: the
``list_interactions`` flags (``traen.interactions.athlete_input``) and the load watch's energy
signs. These pin the words and the rules themselves, so a reader
can be read against them.
"""

from __future__ import annotations

import pytest

from traen.interactions import athlete_input
from traen.interactions.health_words import (
    ENERGY_PHRASE_RE,
    ENERGY_PHRASES,
    FEVER_TERMS,
    ILLNESS_TERMS,
    INJURY_TERMS,
    NEGATION_REACH,
    negated,
    zero_scored,
)


def _span(text: str, word: str) -> tuple[int, int]:
    start = text.index(word)
    return start, start + len(word)


# ── the words ─────────────────────────────────────────────────────────────────


def test_the_illness_words_hold_the_fever_words_and_the_injury_words_hold_the_niggles():
    assert set(FEVER_TERMS) <= set(ILLNESS_TERMS)
    assert {"sick", "ill", "flu", "covid"} <= set(ILLNESS_TERMS)
    assert {"pain", "hurts", "injured", "niggle", "niggles", "niggling"} <= set(INJURY_TERMS)
    # Training talk uses these for other things ("a high-strain day", "pulled the pace").
    assert not {"strain", "pulled", "tweaked"} & set(INJURY_TERMS)


def test_every_energy_phrase_is_matched_whole_and_in_any_case():
    for phrase in ENERGY_PHRASES:
        assert ENERGY_PHRASE_RE.fullmatch(phrase), phrase
        assert ENERGY_PHRASE_RE.fullmatch(phrase.upper()), phrase
    text = "Missed my period, always hungry and light-headed"
    assert [m.group(0) for m in ENERGY_PHRASE_RE.finditer(text)] == [
        "Missed my period", "always hungry", "light-headed",
    ]
    assert not ENERGY_PHRASE_RE.search("dizzyness")  # a whole phrase, never a stem


# ── the one negation rule ─────────────────────────────────────────────────────


@pytest.mark.parametrize(("text", "word", "said_opposite"), [
    ("no pain today", "pain", True),
    ("NOT sick at all", "sick", True),
    ("without a fever", "fever", True),  # within the reach of three words
    ("pain-free run", "pain", True),
    ("pain free run", "pain", True),
    ("shoulder pain freestyle sets", "pain", False),  # "free" only as a word of its own
    ("no, I really have pain", "pain", False),  # four words back: out of reach
    ("knee pain again", "pain", False),
    ("not dizzy", "dizzy", True),
    ("never sick", "sick", True),
    ("zero pain", "pain", True),
    ("nothing hurts", "hurts", True),
    ("none of the swelling", "swelling", True),
    ("dizzy 0/10 today", "dizzy", False),  # a zero score is not a negation
    # The rule reads across punctuation; list_interactions reads it inside a clause.
    ("No fever. Pain in my calf", "Pain", True),
])
def test_a_negation_within_reach_or_free_after_says_the_opposite(text, word, said_opposite):
    assert NEGATION_REACH == 3
    assert negated(text, *_span(text, word)) is said_opposite


# ── the zero score beside a health word ───────────────────────────────────────


@pytest.mark.parametrize(("text", "word", "scored_zero"), [
    ("pain 0/10", "pain", True),
    ("0/10 pain", "pain", True),
    ("0 out of 10 knee pain", "pain", True),  # one word before
    ("0/10 for the pain", "pain", False),  # two words before: not beside
    ("pain has been at 0/10", "pain", True),  # three words after
    ("pain has been sitting at 0/10", "pain", False),  # four: not beside
    ("pain 0/10 then 4/10", "pain", False),  # a score above zero beside it still reports
    ("pain 0.0/10", "pain", True),
    ("pain 0,5/10", "pain", False),
    ("hip 0/10, but the knee hurts", "hurts", False),  # the clause ends between them
    ("knee pain and hip 0/10", "pain", False),
    ("hip 0/10. Knee pain", "pain", False),
    ("pain since 0/10/2026", "pain", False),  # a date is no score
    ("pain was 0 today", "pain", False),  # a bare number is no score
    ("pain 8/10", "pain", False),
    ("no score at all, pain", "pain", False),
])
def test_a_zero_score_beside_the_word_in_its_clause_scores_it_zero(text, word, scored_zero):
    assert zero_scored(text, *_span(text, word)) is scored_zero


# ── the readers read these, not a copy ───────────────────────────────────────


def test_list_interactions_reads_this_vocabulary_and_these_rules():
    assert athlete_input.ILLNESS_TERMS is ILLNESS_TERMS and athlete_input.INJURY_TERMS is INJURY_TERMS
    assert athlete_input.ENERGY_PHRASE_RE is ENERGY_PHRASE_RE
    assert athlete_input.negated is negated and athlete_input.zero_scored is zero_scored
    assert athlete_input.health_words("pain 0/10, no fever") == []
    assert athlete_input.energy_words("not dizzy, but always hungry") == ["always hungry"]
    # The zero score is the health words' rule only: an energy sign scored zero still reads.
    assert athlete_input.energy_words("dizzy 0/10 today") == ["dizzy"]
