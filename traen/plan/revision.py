"""Revision tokens — what a read saw, in the form a write is checked against.

The replacement write (``put_sessions``, the tools' session write) submits a WHOLE
session. A submission
authored from a stale read does not merge — it *reverts* whatever landed in
between, and the write succeeds while doing it. The guard is compare-and-write:
the read hands back a token describing the exact state it returned, the write
hands that token back, and the write is refused when the stored state no longer
matches it.

**A token covers the object that is actually replaced, not a row that happens
to be nearby.** One session is one row, so its own revision is the whole story,
and since the MCP pivot the tools write sessions only, each under its own token
(``plan_session``, ``plan_week(full=true)``). The week and season-plan tokens left with
the ``traen plan`` group's whole-document writers (WP29 step 6c); ``_kind`` still
recognises their shapes, so a caller who hands one back is told it names a different
object.

**Only a read that returns the COMPLETE document issues a token.** The compact
views (``plan_week``) do not,
deliberately — a token beside a summary invites a full replacement authored from
partial content, which is the failure mode the guard exists to prevent, arriving
by another door.

Tokens are opaque: read one, hand it back, never construct or edit one. The one
exception is :data:`NEW`, the explicit "this object does not exist yet" base —
which is what makes create-if-absent a *stated intention* rather than the
accidental effect of writing with no base at all.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from traen.db.scoped import get_plan_session

#: The base a caller passes to CREATE an object: "there was nothing here when I
#: looked". A write carrying it is refused when the object turns out to exist,
#: so "create" can never silently become "replace".
NEW = "new"

_DIGEST_CHARS = 12

_WEEK_RE = re.compile(r"^w:(?P<entity>[^@]+)@(?P<revision>\d+)/(?P<count>\d+)/(?P<digest>[0-9a-f]+)$")
_SIMPLE_RE = re.compile(r"^(?P<kind>[imsw]):?(?P<entity>[^@]*)@(?P<revision>\d+)$")


def normalize(base_revision: str | None) -> str | None:
    """A caller's token, trimmed — and ``new`` accepted in any case.

    ``None`` stays ``None`` (the core's unguarded write, used by the test suite's
    seeds and revert). Everything else is compared verbatim: a token is not
    a value a caller may edit, so only whitespace and the ``NEW`` spelling are
    forgiven.
    """
    if base_revision is None:
        return None
    trimmed = base_revision.strip()
    return NEW if trimmed.lower() == NEW else trimmed


# ── builders (one per replaceable object) ────────────────────────────────────


def session_token(session_id: str, revision: int) -> str:
    return f"s:{session_id}@{revision}"


def item_token(item_id: str, revision: int) -> str:
    """A plan item's token (``traen.coach.items``): its id and its current revision. Issued only by
    the item store's full read; the store's own lookup is ``traen.plan.items_read.item_token_for``,
    so this module never names the item table."""
    return f"i:{item_id}@{revision}"


# ── readers (a Session in, the current token out) ────────────────────────────


def session_token_for(session: Session, session_id: str) -> str:
    row = get_plan_session(session, session_id)
    return NEW if row is None else session_token(session_id, row.revision)


# ── the compare-and-write boundary ───────────────────────────────────────────


def _kind(token: str) -> str | None:
    """``w`` | ``s`` | ``m`` | ``i`` (a plan item) for a token this store issued, else None."""
    match = _WEEK_RE.match(token) or _SIMPLE_RE.match(token)
    return token[0] if match else None


def _what_moved(given: str, current: str) -> str:
    """One clause naming what changed, for the conflict message. Best-effort."""
    if given == NEW:
        return "it already exists"
    if current == NEW:
        return "it no longer exists — another writer deleted it"
    if _kind(given) is None:
        return "and that is not a token this store issued — read the object and use the base_revision it returns"
    if _kind(given) != _kind(current):
        return "and that is a base_revision for a different object — read THIS one and use the token it returns"
    return "another writer changed it"


def stale_reason(
    base_revision: str | None, current: str, *, what: str, reread: str
) -> str | None:
    """``None`` when the write may proceed, else the conflict message to raise.

    ``base_revision is None`` is the core's unguarded write (the test suite's seeds,
    revert): the caller is not a model holding a document it read minutes ago. Every model-facing tool passes one.

    The message carries the CURRENT token and the exact recovery call, and is
    built entirely from this athlete's own RLS-scoped rows — a conflict never
    discloses another athlete's data, not even the fact that one exists.
    """
    given = normalize(base_revision)
    if given is None or given == current:
        return None
    return (
        f"CONFLICT: {what} moved since you read it, so nothing was written. "
        f"You passed base_revision {given!r}; the stored base_revision is {current!r} "
        f"({_what_moved(given, current)}). "
        f"Recovery: re-read with {reread}, merge your change into what it returns, and write "
        "again with the base_revision that read hands back. Retrying with the same "
        "base_revision will be refused again, and resubmitting your copy unchanged would "
        "discard the other writer's work."
    )
