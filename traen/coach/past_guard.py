"""The past/done guard: no plan write changes the record of what was planned.

A session dated before the athlete's today is the record of what was planned, which the
week review reads against what was done, and so is a session that already has its matched
activity, whatever its date (a session can be done before its day: the sync matches an
activity a day early, and the athlete can mark one done on the dashboard). No write
changes either one: :func:`judge` names the first such session a write touches, and
the session writers (``traen.coach.write``: ``put_sessions``, a session ``revert`` and
``undo_write``) refuse with it before anything lands, whoever calls, checking again under
their week locks. That second check is final: a session becomes done only under its week's
lock (``traen.sync.plan_match.lock_plan_week``), so no activity is linked to it between that
check and the write's commit.
``allow_past_or_done`` on ``put_sessions`` lifts it, and no command or tool can pass it:
only the test suite's seeds do (``past-done-override``).

What counts as a change is what is AUTHORED (:func:`touch`): the stored session is
compared with what the write stores, its ordinal aside, so a faithful resubmission of a
past session is no change and is never refused. The plan write hands the stored side
re-derived under its own anchors (``traen.coach.derived.baseline``), so a difference in
derived values alone is no change either.

**The record keeps its derived values too** (decided 2026-11-28). The minutes and the
effective intensity a write derives (``traen.coach.derived``) are part of what was planned:
the week review reads a past session's planned minutes, and its effective intensity decides
whether it was a key session. So a faithful resubmission of a past or done session stores
nothing at all for it, where a session still to come gets its derived values refreshed
quietly (no revision, no push: the owner's ruling of 2026-10-02, which holds for every
other session). :func:`judge` names those sessions (:attr:`Verdict.record`) from the one
executed read the refusal makes, and the writers hand them to the upsert
(``traen.coach.write.revisions.upsert_session``), which then leaves their rows as stored; the
draft overlay (``traen.coach.draft``) asks :func:`judge` the same, and reads those sessions as
stored. A seed's ``allow_past_or_done`` lifts this with the rest of the guard. The repredict
(``traen.coach.write.repredict``) re-issues predictions only for sessions still to come and
writes no content.

A session's place in its week is not authored, and nothing reads it as the record: an
activity's link names the session by its own id (``traen.plan.match_source``), so a write
that removes, moves or reorders other sessions of a done session's week leaves it, and
its link, as they were.

Pure: the dates come from the contents, and "today" and the executed read are handed in.
The executed read is the week summary's matcher (the sync's link, else the same-day,
same-sport inference that never lets a standing commitment's occurrence claim a planned
session), which the plan write path may not import (``commitment-authorship``), so its
caller injects it, and the writers bind it to their transaction's session
(``traen.coach.write.txn.executed_in``). A writer's read is the required one, which reads a week
that no longer loads as its rows stand rather than as matching nothing
(``traen.analytics.executed_sessions``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.plan.dates import session_date

#: ``{session_id: the stored session's date}`` in, the ids among them that already have
#: their matched activity out.
ExecutedReader = Callable[[Mapping[str, dt.date]], AbstractSet[str]]

#: Where a correction goes instead, named in every refusal.
CORRECTION = (
    "What happened goes in the activity record (log_activity, or the athlete's completed toggle) or the "
    "athlete's session report (record_session_report); missed work becomes a new session on a day to come."
)

#: The content fields that are not authored about a session: its id, and its place in
#: its container week.
_PLACEMENT = ("id", "ordinal", "iso_week")


class SessionTouch(BaseModel):
    """One session a write creates, changes or removes, with the dates it touches."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    action: Literal["create", "update", "remove"]
    #: The stored session's date (None for a new one) and the date it lands on (None
    #: for a removal).
    was_on: dt.date | None = None
    lands_on: dt.date | None = None

    @property
    def dates(self) -> tuple[dt.date, ...]:
        """Every date the write touches for it: where it was, and where it lands."""
        return tuple(sorted({d for d in (self.was_on, self.lands_on) if d is not None}))


def content_date(content: dict) -> dt.date:
    """A revision-shaped content's date, from its ``iso_week`` and ``day``."""
    return session_date(str(content["iso_week"]), str(content["day"]))


def touch(session_id: str, before: dict | None, after: dict | None) -> SessionTouch | None:
    """The touch between a stored content and what the write stores (both revision-shaped:
    ``iso_week`` + ``day`` + the authored fields), or None when nothing authored moved.

    The ordinal is a place in the week, not something authored about the session, so an
    ordinal change alone is no change. A move to another date is, and so is a move to
    another week."""
    if before is None and after is None:
        return None
    if before is not None and after is not None:
        def authored(content: dict) -> dict:
            return {k: v for k, v in content.items() if k not in _PLACEMENT}

        if authored(before) == authored(after) and before.get("iso_week") == after.get("iso_week"):
            return None
    return SessionTouch(
        session_id=session_id,
        action="create" if before is None else "remove" if after is None else "update",
        was_on=content_date(before) if before is not None else None,
        lands_on=content_date(after) if after is not None else None,
    )


class Verdict(BaseModel):
    """What the guard makes of one write (:func:`judge`)."""

    model_config = ConfigDict(frozen=True)

    #: Why the write may not land; None when it may.
    refusal: str | None = None
    #: The stored sessions the write names but leaves as authored (``kept``) that are the record:
    #: dated before today, or with their matched activity. The write stores nothing for them, its
    #: derived values included. Empty on a refusal.
    record: frozenset[str] = frozenset()


def judge(
    touches: Iterable[SessionTouch | None], *, verb: str, today: dt.date, read_executed: ExecutedReader,
    kept: Mapping[str, dt.date] | None = None, hint: str = "",
) -> Verdict:
    """The guard over one write. ``touches`` are what it changes (:func:`touch`), and ``kept`` the
    stored sessions it names but leaves as authored (a touch of None), by their stored date.

    Refused, :attr:`Verdict.refusal`: the first session it touches on a day before ``today``;
    else the first stored session it changes or removes that already has its matched activity.
    Else :attr:`Verdict.record` names the kept sessions that are the record. One executed read
    at most, asked about every stored session the write changes or removes, whatever its date,
    and every kept one dated today or later (a kept one before today is the record by its date;
    a new session cannot have an activity). ``hint`` is a writer's own sentence on how to write
    around a change."""
    touched = [t for t in touches if t is not None]
    kept = kept or {}
    tail = f" {CORRECTION}{f' {hint}' if hint else ''} Nothing was written."
    for t in touched:
        past = [d for d in t.dates if d < today]
        if past:
            return Verdict(refusal=(
                f"{verb} refused (session {t.session_id}): it touches {min(past).isoformat()}, a day before "
                f"today ({today.isoformat()}). A past session is the record of what was planned, which is read "
                f"against what was done, and it is not rewritten.{tail}"
            ))
    candidates = {t.session_id: t.was_on for t in touched if t.action != "create" and t.was_on is not None}
    candidates |= {sid: on for sid, on in kept.items() if on >= today}
    done = set(read_executed(candidates)) & set(candidates) if candidates else set()
    for t in touched:
        if t.session_id in done:
            return Verdict(refusal=(
                f"{verb} refused (session {t.session_id}): it already has its matched activity, so it is the "
                f"record of what was planned against what was done, and it is not rewritten.{tail}"
            ))
    return Verdict(record=frozenset(sid for sid, on in kept.items() if on < today or sid in done))
