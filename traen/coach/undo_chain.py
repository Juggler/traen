"""Which undo of a write is in force: one rule for both trails (the owner's rule, 2026-11-19).

A write W is undone when some write U carries ``reverts_write_id = W`` and U is not itself undone;
the newest such U is the undo in force. So undoing the undo makes W stand again, and undoing W once
more undoes it again. Each trail hands in its own read of the writes that undid a write, oldest
first: the sessions' over ``plan_revisions`` (``traen.coach.write.undo``) and the items' over
``plan_item_revisions`` (``traen.coach.items.undo``). Undo ids are minted fresh and a write undoes
one write, so the chain is a tree that never loops. It is walked iteratively, so its depth meets no
recursion limit; the item trail caps it (``max_depth``) and refuses past the cap.
"""

from __future__ import annotations

from collections.abc import Callable


class UndoChainTooDeep(Exception):
    """The chain of undos runs deeper than the ``max_depth`` its trail allows."""


def undo_in_force(
    write_id: str, undoing_writes: Callable[[str], list[str]], *, max_depth: int | None = None,
) -> str | None:
    """The undo of ``write_id`` in force, or None when it stands. ``undoing_writes(w)`` names the
    writes that undid ``w``, oldest first. Depth first, each write's undoers read once; past
    ``max_depth`` undos deep, :class:`UndoChainTooDeep`."""
    undoers: dict[str, list[str]] = {}
    in_force: dict[str, str | None] = {}
    stack: list[tuple[str, int]] = [(write_id, 0)]
    while stack:
        current, depth = stack[-1]
        if max_depth is not None and depth > max_depth:
            raise UndoChainTooDeep(write_id)
        if current in in_force:
            stack.pop()
            continue
        if current not in undoers:
            undoers[current] = undoing_writes(current)
        pending = [undo for undo in undoers[current] if undo not in in_force]
        if pending:
            stack.extend((undo, depth + 1) for undo in pending)
            continue
        in_force[current] = next((u for u in reversed(undoers[current]) if in_force[u] is None), None)
        stack.pop()
    return in_force[write_id]
