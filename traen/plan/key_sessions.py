"""How two wordings of one key session compare (2026-09-28, a follow-up to the agent design's
G6 and G17).

A session carries a key session by naming it in ``general_info.key_session``, and a linked
session is key whatever its difficulty (``traen.schemas.plan_vocabulary``, the one definition).
The write path (``traen.coach.write``) carries a link as stored and never authors one; it
compares a carried link with the stored one by :func:`entry_key`. The block that once named
the entries was the old season model's, which left in plan-store package 5.

Pure: no DB, no clock, no ``traen.analytics`` (imports flow down).
"""

from __future__ import annotations


def entry_key(text: str) -> str:
    """What two wordings of one key session share: the words, case-insensitive, with the
    whitespace normalised."""
    return " ".join(text.split()).casefold()
