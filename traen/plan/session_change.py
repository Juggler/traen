"""What a write does to one stored session: nothing, its derived values only, or something authored.

The one comparison every plan write makes (``traen.coach.write``) and the drift read reuses
(``traen.plan.drift.same_session``), so a write and a read of the trail mean one thing by "changed".
What counts as derived, and why a derived-only difference is no change (the owner's ruling of
2026-10-02), is ``traen.coach.derived``'s docstring; ``rederived`` is its ``baseline``. Pure, below
the analytics: the drift read sits below them, and the write's derivations, which need the
analytics, stay in ``traen.coach.derived``.
"""

from __future__ import annotations

from typing import Literal

#: What a write does to one stored session: nothing, only its derived values, or
#: something authored.
ChangeKind = Literal["none", "derived", "authored"]


def _comparable(content: dict) -> dict:
    return {k: v for k, v in content.items() if k != "id"}


def change_kind(stored: dict | None, written: dict | None, rederived: dict | None) -> ChangeKind:
    """What a write does to one session: ``"none"`` when it stores exactly the stored
    content, ``"derived"`` when it stores the stored content with only its derived values
    refreshed (``rederived`` is ``traen.coach.derived.baseline`` of ``stored`` under the write's
    anchors), and ``"authored"`` otherwise — a creation, a removal, or any content field moved.

    The comparison is whole-content equality, so nothing but the two derived values can
    ever read as derived: ``rederived`` differs from ``stored`` only in them."""
    if stored is None or written is None:
        return "none" if stored is written else "authored"
    if _comparable(stored) == _comparable(written):
        return "none"
    if rederived is not None and _comparable(rederived) == _comparable(written):
        return "derived"
    return "authored"
