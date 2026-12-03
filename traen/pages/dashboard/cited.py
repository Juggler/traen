"""Claude's reasons as the athlete reads them: words, not the store's handles (DESIGN.md, principle 7).

A reason Claude writes for a change cites the store's ids, an item's (``i_`` and twelve characters) and
a session's (``s_`` and ten): on production, 49 of the Plan screen's 50 changes did, 352 ids in all
(2026-12-03). A page sets a reason through :func:`in_words`:

- **A citation in brackets goes**, made only of ids, each perhaps after a word ("(s_…, s_…)", "(weeks
  i_… and i_…; phase i_…)"): the sentence reads without it.
- **An id in a sentence reads as what it names**: a shown item's handle and a session's title, in
  quotes; an item of a kind the page never reads (a fact, a note, a review, a question, an injury or
  illness note) as that kind's word, so none of its text reaches the page, and a kind word written
  before it ("note i_…") is taken into it ("a note"); a session the plan no longer holds as "a removed
  session", and an item the page cannot name as "an item".

The names come from :func:`cited_names`, one read of the ids a page's reasons cite: an item's kind and
its content only for a kind the page shows (``items_read.cited_items``), and a session's title.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanSession
from traen.plan.items_read import cited_items

_ID = r"(?:i_[a-z0-9]{12}|s_[a-z0-9]{10})"
ID_TOKEN = re.compile(rf"(?<!\w){_ID}(?!\w)")
#: A bracketed citation of ids alone, each perhaps after a word, joined by commas, semicolons or "and".
_CITATION = re.compile(rf"\s*\((?:\s*(?:[A-Za-z]+\s+)?{_ID}\s*(?:,|;|and)?)+\s*\)")
#: An id in a sentence, with the word written before it when it is a kind's (to fold "note i_…" into "a note").
_IN_SENTENCE = re.compile(rf"(?:\b(?P<word>[A-Za-z]+)\s+)?(?P<id>(?<!\w){_ID}(?!\w))")

#: The word a kind the page never reads stands as; its text is not read at all.
HIDDEN_KIND_WORDS = {"fact": "a fact", "note": "a note", "review": "a review", "ask": "a question",
                     "episode": "an injury or illness note"}
#: A word Claude writes before an id, and the stand-in it folds into ("note i_…" reads "a note").
_FOLDS = {**HIDDEN_KIND_WORDS, "question": "a question", "session": "a removed session", "item": "an item"}


def in_words(text: str, names: Mapping[str, str]) -> str:
    """``text`` with its bracketed citations of ids gone and each other id in words: ``names[id]``,
    which :func:`cited_names` gives."""
    text = _CITATION.sub("", text)

    def name(match: re.Match[str]) -> str:
        word, said = match.group("word"), names.get(match.group("id"))
        if said is None:
            said = "a removed session" if match.group("id").startswith("s_") else "an item"
        if word is not None:
            # "note i_…" is "a note", not "note a note": a kind's word before its stand-in folds into it.
            if _FOLDS.get(word.lower().removesuffix("s")) != said:
                return f"{word} {said}"
            if word[0].isupper():
                return said[0].upper() + said[1:]
        before = match.string[:match.start()].rstrip()
        return said[0].upper() + said[1:] if not before or before.endswith((".", "!", "?")) else said

    return _IN_SENTENCE.sub(name, text)


def item_handle(kind: str, content: dict) -> str:
    """An item's handle on screen, from its content: a title, a claim, or a week's number and year
    (a season crosses New Year)."""
    if kind == "week":
        week = str(content.get("week", ""))
        return f"Week {int(week[6:])}, {week[:4]}" if len(week) == 8 and week[6:].isdigit() else "Week"
    for name in ("title", "claim"):
        if isinstance(content.get(name), str):
            return " ".join(content[name].split())
    return kind.capitalize()


def cited_ids(texts: Iterable[str | None]) -> set[str]:
    """Every id the texts cite."""
    return {token for text in texts if text for token in ID_TOKEN.findall(text)}


def cited_names(session: Session, ids: set[str], *, shown: tuple[str, ...]) -> dict[str, str]:
    """What each of ``ids`` reads as on a page: an item of a ``shown`` kind as its handle in quotes, an
    item of a hidden kind as its kind's word (its content is not read), and a session as its title in
    quotes. An id the store does not hold is left out."""
    names: dict[str, str] = {}
    for item_id, (kind, content) in cited_items(session, [i for i in ids if i.startswith("i_")], shown).items():
        names[item_id] = f"“{item_handle(kind, content)}”" if kind in shown else HIDDEN_KIND_WORDS.get(kind, "an item")
    sessions = sorted(i for i in ids if i.startswith("s_"))
    if sessions:
        for session_id, title in session.execute(
                select(PlanSession.id, PlanSession.title).where(PlanSession.id.in_(sessions))).all():
            names[session_id] = f"“{' '.join(title.split())}”" if title and title.strip() else "a session"
    return names
