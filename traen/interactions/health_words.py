"""The words an athlete uses to report a health problem or an energy-availability warning
sign, and the two rules every reader of those words shares.

One reader reads the athlete's own text for them today: the word flags of
``list_interactions`` (``traen.interactions.athlete_input``); the load watch that also
read them is gone. The vocabulary and the negation rule are kept here, apart from that
reader:

- :data:`ILLNESS_TERMS` (the fever words among them) and :data:`INJURY_TERMS`, read as
  whole words;
- :data:`ENERGY_PHRASES`, the energy-availability warning signs as an athlete says them,
  matched by :data:`ENERGY_PHRASE_RE`;
- :func:`negated`, the one negation rule ("no pain", "not sick", "pain-free"), and
  :func:`zero_scored`, the health words' own reading of a zero score beside a word
  ("pain 0/10").

Never an inference from wellness data: nothing here reads a row.
"""

from __future__ import annotations

import re

#: The whole words that count as a fever report in the athlete's own text.
FEVER_TERMS = ("fever", "feverish", "temperature")
#: The whole words that report an illness — the fever words and being ill (G12).
ILLNESS_TERMS = (*FEVER_TERMS, "ill", "sick", "illness", "flu", "covid", "vomiting", "vomited", "diarrhoea",
                 "diarrhea")
#: The whole words that report pain or an injury (G12). "Niggle" is the product's own word
#: for an injury ("Report a new injury/niggle", the injury procedure; the phase 3b review,
#: P3b-09). "Ache" is a word of the running-problem question (pain, ache, stiffness, swelling,
#: instability/giving way, locking); "tender" is the cardinal sign of bone stress and the
#: palpation sign of Achilles tendinopathy (E-S235). The question's phrases are the flag's own
#: (``athlete_input.HEALTH_PHRASES``). "Strain", "pulled" and "tweaked" stay out on purpose:
#: training talk uses them for other things ("a high-strain day", "pulled the pace", "tweaked
#: the plan"), and so do "sore", "stiff" and "achy" (the soreness after a hard session).
INJURY_TERMS = ("pain", "painful", "hurt", "hurts", "hurting", "injury", "injured", "sprain", "sprained",
                "swollen", "swelling", "niggle", "niggles", "niggling", "ache", "aches", "aching", "tender",
                "tenderness")
#: A word just before a term (within :data:`NEGATION_REACH` words) that says the
#: opposite — "no pain", "not sick", "without a fever" — and the suffix "-free".
NEGATIONS = frozenset({"no", "not", "never", "without", "zero", "nothing", "none"})
NEGATION_REACH = 3
#: "-free" or " free" just after a term, as a word of its own: "pain-free", not "pain freestyle".
_FREE_AFTER_RE = re.compile(r"[- ]free\b", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z]+", re.IGNORECASE)
#: A score the athlete states: "8/10", "8 / 10", "7.5/10", "8 out of 10" ("2-3/10" states
#: 3). Never a bare number, which the athlete's words use as often for hours, reps or
#: kilometres ("slept 8", "8 reps"), and never a date ("8/10/2026").
_SCORE_RE = re.compile(r"(?<![\d.,/])(\d{1,2}(?:[.,]\d+)?)\s*(?:/|out\s+of)\s*10\b(?![/.,]\d)", re.IGNORECASE)
#: A score is beside a health word when it sits at most this many words after it ("pain
#: 0/10", "pain was 0/10", "pain has been at 0/10")...
_SCORE_AFTER_REACH = 3
#: ...or at most this many before it ("0/10 pain", "0/10 knee pain")...
_SCORE_BEFORE_REACH = 1
#: ...with none of these between them, which end the clause ("hip 0/10, but the knee
#: hurts"; "knee pain and hip 0/10").
_CLAUSE_BREAK_RE = re.compile(r"[,.;!?\n]|\b(?:but|and)\b", re.IGNORECASE)

#: Energy-availability warning signs as an athlete says them (Mountjoy et al. 2023's
#: REDs signs an athlete can report: menstrual disturbance, weight loss, persistent
#: hunger or restricted eating, dizziness, feeling cold, a bone-stress injury; and a man's
#: lower libido and fewer morning erections, which can come with a stable weight, E-S235). A
#: phrase counts only where the words do not negate it — "not hungry" is not a sign —
#: by the one negation rule (:func:`negated`).
ENERGY_PHRASES: tuple[str, ...] = (
    "missed period", "missed my period", "no period", "lost my period", "irregular period", "amenorrhea",
    "amenorrhoea", "lost weight", "losing weight", "weight loss", "always hungry", "constantly hungry",
    "starving", "not eating enough", "under-eating", "undereating", "skipping meals", "dizzy", "lightheaded",
    "light-headed", "always cold", "cold all the time", "stress fracture", "bone stress",
    "low libido", "reduced libido", "decreased libido", "loss of libido", "lost my libido", "low sex drive",
    "reduced sex drive", "lost my sex drive", "no morning erections", "fewer morning erections",
    "lost my morning erections", "erectile dysfunction",
)
ENERGY_PHRASE_RE = re.compile(r"\b(" + "|".join(re.escape(p) for p in ENERGY_PHRASES) + r")\b", re.IGNORECASE)


def negated(text: str, start: int, end: int) -> bool:
    """Whether the athlete's words say the opposite of ``text[start:end]``: a negation
    within :data:`NEGATION_REACH` words before it ("no pain", "not sick", "without a
    fever"), or "-free" after it ("pain-free"). The one negation rule — the health words
    and the energy signs both read it (the phase 3b review, P3b-17). A zero score beside a
    word is the health words' own reading (:func:`zero_scored`), so it never reaches the
    energy signs."""
    before = [w.lower() for w in _WORD_RE.findall(text[:start])][-NEGATION_REACH:]
    return not NEGATIONS.isdisjoint(before) or _FREE_AFTER_RE.match(text, end) is not None


def _scores(text: str) -> list[re.Match[str]]:
    return [m for m in _SCORE_RE.finditer(text) if _value(m) <= 10]


def _value(match: re.Match[str]) -> float:
    return float(match.group(1).replace(",", "."))


def zero_scored(text: str, start: int, end: int) -> bool:
    """Whether the athlete scores ``text[start:end]`` zero: a score of 0 beside it and no
    score above 0 beside it ("pain 0/10 then 4/10" still reports). Beside is the same
    clause and close by — :data:`_SCORE_AFTER_REACH` words after the word or
    :data:`_SCORE_BEFORE_REACH` before it, with no :data:`_CLAUSE_BREAK_RE` between; a
    score between them is neither."""
    beside: list[float] = []
    for m in _scores(text):
        if m.start() >= end:
            gap, reach = text[end:m.start()], _SCORE_AFTER_REACH
        elif m.end() <= start:
            gap, reach = text[m.end():start], _SCORE_BEFORE_REACH
        else:
            continue
        gap = _SCORE_RE.sub(" ", gap)
        if not _CLAUSE_BREAK_RE.search(gap) and len(_WORD_RE.findall(gap)) <= reach:
            beside.append(_value(m))
    return bool(beside) and max(beside) == 0
