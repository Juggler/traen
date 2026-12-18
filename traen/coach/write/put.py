"""``put_sessions``: the session-level write (the MCP pivot; the path's rules: ``traen.coach.write``).

Its item, duplicate-guard and outcome types, and the write as its steps: the call parsed and
refused outside the locks, the first read of the store with every token against it, the items
placed and derived, the duplicate guard's first pass and the past/done guard; then one
transaction that takes the week locks, checks again what must hold at the write, and removes and
upserts.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from collections.abc import Iterable, Sequence
from functools import partial
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from traen.analytics.forecast.estimator import untimed_steps
from traen.coach import past_guard
from traen.coach.derived import WriteAnchors, baseline, derive_intensity_into
from traen.coach.write.revisions import (
    ensure_week,
    next_ordinal,
    session_content,
    session_content_of,
    tombstone_session,
    upsert_session,
)
from traen.coach.write.txn import (
    AnchorRead,
    AnchorReader,
    ExecutedReader,
    PlanWriteConflict,
    PlanWriteError,
    Stamp,
    executed_in,
    guard_past_or_done,
    lock_weeks,
    raise_if_stale,
    reason_links,
    refuse_unstorable_reason,
    write_anchors,
    write_txn,
)
from traen.coach.write.validate import (
    DatedSession,
    dated_session,
    derive_duration_checked,
    refuse_authored_intensity,
    refuse_structure_in_prose,
)
from traen.db.coach_models import PlanSession, new_write_id
from traen.db.scoped import get_plan_session
from traen.db.session import session_scope
from traen.plan.dates import iso_week_of, session_date, storage_pair
from traen.plan.ids import new_session_id
from traen.plan.key_sessions import entry_key
from traen.plan.prescriptions.strength import matches_legacy_default
from traen.plan.revision import NEW, normalize, session_token, session_token_for
from traen.plan.schema import PlannedSession
from traen.plan.validation import (
    require_fuelling_structured,
    require_intensity_targets_valid,
    require_strength_duration_realistic,
    require_test_protocol_markers,
)
from traen.schemas.plan_sessions import SessionPut, SessionRemoval
from traen.schemas.plan_vocabulary import is_session_id, key_session_link
from traen.timezone import athlete_today

#: A unique key another writer took first (``txn.write_txn``): a session two calls create at once.
CREATED_FIRST = (
    "CONFLICT: a session this write names was created by another writer while this write was in flight, so "
    "nothing was written. Recovery: re-read with plan_session(<id>), merge your change into what it returns, "
    "and write again with the base_revision that read hands back."
)


class SessionOutcome(BaseModel):
    """What ``put_sessions`` did with one session."""

    session_id: str
    #: Where the session is now; for a removal, the date it was on.
    date: dt.date
    #: ``created`` | ``updated`` | ``unchanged`` (the submission matched the store, or
    #: differed only in derived values) | ``existing`` (an id-less create matched a live
    #: session with this date, sport and title holding the same content: nothing was
    #: created, and that session is the answer) | ``removed``.
    status: Literal["created", "updated", "unchanged", "existing", "removed"]
    #: The session's token after the write — hand it to the next write of it instead of
    #: re-reading. ``new`` for a removal: the id is free again.
    base_revision: str
    #: The steps that count 0 min in the stored minutes (``estimator.untimed_steps``), so the
    #: session's minutes and load are short; None when every step is timed or an authored
    #: total covers them. A warning: the write landed.
    untimed_steps: list[str] | None = None


class SessionsResult(BaseModel):
    """The whole ``put_sessions`` write: the items' outcomes in the order sent, then the
    removals'."""

    sessions: list[SessionOutcome]
    #: False when nothing landed: every item matched what is stored.
    changed: bool
    #: The id stamped on every revision this write cut; None when it changed nothing.
    write_id: str | None = None
    #: As on :class:`PutResult`: the anchor read raised, and the write still landed.
    anchor_read_failed: str | None = None
    #: Every ISO week the call named a session in, earliest first: each item's date, each named
    #: session's stored date (a move's old week too) and each removal's. The tool's answer reads
    #: the dose of these (``traen.coach.dose``); left out of the dump.
    weeks: list[str] = Field(default_factory=list, exclude=True)
    #: Each session this write changed (created, updated or removed), as the write's transaction read
    #: it under the week locks before writing it: its revision-shaped content, placement included
    #: (``session_content_of``), or None for one it created. Empty when nothing changed. Left out of
    #: the dump.
    before: dict[str, dict | None] = Field(default_factory=dict, exclude=True)
    #: The same sessions as this write stored them, in the same shape, or None for one it removed:
    #: the tool's answer reads what the write changed as ``before`` against this, never against the
    #: store read later, which another writer may have changed since (``traen.coach.dose``, WORKLOG
    #: D201). Left out of the dump.
    after: dict[str, dict | None] = Field(default_factory=dict, exclude=True)


class _Item(BaseModel):
    """One ``put_sessions`` item on its way through the write."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    index: int
    session: DatedSession
    base_revision: str | None
    allow_duplicate: bool = False
    #: Where storage puts it (``traen.plan.dates.storage_pair``).
    iso_week: str = ""
    #: The live session an id-less create turned out to be (the duplicate guard).
    existing: str | None = None
    #: Its id was minted by this write.
    minted: bool = False

    @property
    def session_id(self) -> str | None:
        return self.session.model.id


def _title_key(title: str | None) -> str:
    """A title as the duplicate guard compares it: case, spacing and punctuation aside."""
    return " ".join(re.findall(r"[a-z0-9]+", (title or "").casefold()))


def _authored_content(content: dict) -> dict:
    """A revision-shaped content without its placement — id, week, ordinal and the
    stored ``day``, whose date the caller compares on its own."""
    return {k: v for k, v in content.items() if k not in ("id", "ordinal", "iso_week", "day")}


def duplicate_matches(
    live: Iterable[dict], day: dt.date, model: PlannedSession, content: dict, anchors: WriteAnchors | None,
) -> tuple[list[dict], list[dict]]:
    """``put_sessions``' duplicate guard for one id-less create of ``model`` on ``day``: the
    live sessions (revision-shaped) holding the same date, sport and title — case, spacing
    and punctuation aside — and those of them holding its ``content`` too (what the write
    stores for it, revision-shaped), each re-derived under ``anchors`` as this write would
    store it. The draft overlay (``traen.coach.draft``) decides with the same function, so a
    draft is judged as the write judges it."""
    key = (day, model.sport, _title_key(model.title))
    matches = [
        c for c in live if (past_guard.content_date(c), c.get("sport"), _title_key(c.get("title"))) == key
    ]
    mine = _authored_content(content)
    return matches, [c for c in matches if _authored_content(baseline(c, anchors)) == mine]


def duplicate_refusal(index: int, model: PlannedSession, day: dt.date, matches: Iterable[dict]) -> str:
    """What an id-less create holding other content than the live session it duplicates is
    refused for: one wording for ``put_sessions``' refusal and the draft audit's blocker."""
    return (
        f"items[{index}] (\"{model.title}\", {model.sport} on {day.isoformat()}) has no id, and live session "
        f"{', '.join(c['id'] for c in matches)} already holds that date, sport and title with other content. "
        "To change it, send it with its id and the base_revision plan_session returns; to add another, set "
        "allow_duplicate."
    )


def put_sessions(
    engine: Engine,
    items: Sequence[SessionPut],
    removals: Sequence[SessionRemoval] = (),
    *,
    author: str,
    reason: str,
    read_anchors: AnchorReader,
    read_executed: ExecutedReader,
    check_brief: Callable[[Session], None] | None = None,
    allow_past_or_done: bool = False,
) -> SessionsResult:
    """Create, replace, move and remove sessions in ONE transaction: all land or none do.

    Each item is one session's YAML with ``day`` its ISO date (:func:`dated_session`)
    and the session's own token (``base_revision``): ``plan_session``'s, or ``new`` to
    create. An item with no id creates a session and mints its id. A session goes where
    its date says — a date in another week is a move like any other, and the container
    week is created when it has none (:func:`ensure_week`); a session that keeps its
    date keeps its stored ``(iso_week, day)`` byte for byte (``traen.plan.dates``).
    Each removal names a session and its token. Nothing is removed unless named.

    Validated fail-closed, on the submitted sessions only: the schema, the authored
    effective intensity, the four submission guards (test-protocol markers, a fuelling
    dose in prose, strength duration realism, intensity targets), ``key_session`` (not
    authored here: a link may only be carried as stored), ``STRUCTURE_IN_PROSE``, every
    token against the store, and the past/done guard (``read_executed``), which runs once
    more under the week locks, since a session can be matched to an activity between the
    first read and the write.
    ``allow_past_or_done`` lifts the guard; no command or tool can pass it: only the test
    suite's seeds do, to write a history on record (``past-done-override``). Run, bike and
    swim minutes and the effective intensity are derived against ``read_anchors``, and a revision that
    creates a session or changes its prediction input records its prediction.

    A session id the ``reason`` names must be this athlete's, or an item's of this call
    (:func:`reason_links`); an unknown one refuses the call. Every revision the call cuts
    carries one write id, returned as ``write_id`` when the call changed something.

    ``check_brief`` is the brief gate's comparison (``traen.app.tools.plan_gate.brief_check``),
    injected since this module may not import the item store's write (``commitment-authorship``): it
    runs as the transaction's first statement and takes the athlete's item lock, so the lock order is
    that lock, then the week rows. Every tool caller passes it (``item-write-stamp``); None is for the
    test seeds and the core's own tests only.

    **Duplicates.** A retried call must not mint a second session, so an id-less create
    whose date, sport and title (case and punctuation aside) match a live session's is
    that session when its content is the same (``existing``, nothing written for it) and
    is refused, naming the session, when it differs — unless its item sets
    ``allow_duplicate``. Two such creates in one call are held to the same rule. The guard runs
    once more under the week locks over every such create, ``existing`` ones included, so a retry
    sent while the first call is in flight finds the session that call wrote, and a create whose
    session was edited or moved meanwhile is judged as a fresh call would judge it.

    Sessions only: no week-level fields.
    """
    verb = "put_sessions"
    refuse_unstorable_reason(reason, verb=verb)
    parsed, removal_ids = _parse_call(items, removals, verb=verb)

    # ── the store as it stands (an early, non-authoritative read of every token) ──
    submitted_ids = [it.session_id for it in parsed if it.session_id]
    rows, used, links = _read_store(engine, submitted_ids, removal_ids, reason=reason, verb=verb)
    _refuse_stale(parsed, removals, removal_ids, rows, verb=verb)
    stored = {sid: row[3] for sid, row in rows.items()}
    _refuse_authored_key_session(parsed, stored, verb=verb)
    _place_items(parsed, rows)
    anchor_read, untimed = _derive_items(parsed, read_anchors, verb=verb)
    _refuse_items_structure_in_prose(parsed)

    # A first pass, outside the locks: it decides which items are writes before the past/done
    # guard reads them, and refuses early. The write transaction judges again under the locks.
    _judge_creates(engine, parsed, removal_ids, submitted_ids, anchor_read, verb=verb)
    writes = [it for it in parsed if it.existing is None]
    _mint_ids(writes, used)
    with session_scope(engine) as s:  # the first pass's executed read
        # ── a past or done strength session keeps a legacy frozen load the author's copy omits ──
        for it in writes:
            keep_legacy_strength_tss(it.session_id, it.session, stored.get(it.session_id),
                                     anchor_read.on(it.session.date), partial(_content_of, it), verb=verb,
                                     read_executed=executed_in(s, read_executed, verb=verb))
        # ── the past/done guard ──
        touches, _kept = _touches(writes, stored, removal_ids, anchor_read)
        guard_past_or_done(touches, verb=verb, s=s, read_executed=read_executed, allow=allow_past_or_done)

    # ── one transaction ──
    with write_txn(engine, conflict=CREATED_FIRST) as s:
        if check_brief is not None:
            check_brief(s)  # first: the item lock comes before every week's
        stamp = Stamp(author=author, reason=reason, write_id=new_write_id(), reason_links=links)
        # Every week the write lands in or reads (an ``existing`` item's too), and every
        # week a named session lives in now, locked in one sorted pass.
        lock_weeks(s, {it.iso_week for it in parsed}, [*(it.session_id for it in writes), *removal_ids])
        _recheck_tokens(s, writes, removals, removal_ids)
        writes = _rejudge_creates(s, parsed, removal_ids, submitted_ids, anchor_read, used, verb=verb)
        # The named sessions are as the first pass read them (their tokens, just above), but a
        # session may have been matched to an activity since, and a create may be new here: the
        # past/done guard again, as the undo runs it, over the changes this write now makes (one more
        # activity-match read, on this transaction's connection), naming too the sessions sent back as
        # authored that are the record, which keep their stored values.
        touches, kept = _touches(writes, stored, removal_ids, anchor_read)
        record = guard_past_or_done(touches, verb=verb, s=s, read_executed=read_executed,
                                    allow=allow_past_or_done, kept=kept)
        for week in sorted({it.iso_week for it in writes}):
            ensure_week(s, week, stamp=stamp)
        changed, removed, statuses, before, after = _write_rows(s, writes, removal_ids, stamp, anchor_read, record)
        outcomes = _outcomes(s, parsed, statuses, untimed)

    named_days = [it.session.date for it in parsed] + [session_date(row[0], str(row[1])) for row in rows.values()]
    return SessionsResult(
        sessions=[*outcomes, *removed], changed=changed,
        write_id=stamp.write_id if changed else None, anchor_read_failed=anchor_read.failed,
        weeks=sorted({iso_week_of(day) for day in named_days}), before=before, after=after,
    )


def _parse_call(
    items: Sequence[SessionPut], removals: Sequence[SessionRemoval], *, verb: str,
) -> tuple[list[_Item], list[str]]:
    """The call parsed and refused fail-closed before any read: its items, and the ids it removes."""
    if not items and not removals:
        raise PlanWriteError(f"{verb}: nothing to write — pass items, remove, or both.")
    parsed = [
        _Item(index=i, session=dated_session(item.session_yaml, where=f"{verb} items[{i}]"),
              base_revision=normalize(item.base_revision), allow_duplicate=bool(item.allow_duplicate))
        for i, item in enumerate(items)
    ]
    removal_ids = [r.session_id.strip() for r in removals]
    for sid in removal_ids:
        if not is_session_id(sid):
            raise PlanWriteError(
                f'{verb} refused: remove names {sid!r}, which is not a session id ("s_" + 10 characters). '
                "Nothing was written."
            )
    named = [it.session_id for it in parsed if it.session_id] + removal_ids
    twice = sorted({sid for sid in named if named.count(sid) > 1})
    if twice:
        raise PlanWriteError(
            f"{verb} refused: {', '.join(twice)} named more than once — name each session once per call. "
            "Nothing was written."
        )
    for it in parsed:
        if not it.session_id and it.base_revision not in (None, NEW):
            raise PlanWriteError(
                f'{verb} refused: items[{it.index}] has no id, so it creates a session, and its base_revision must '
                'be "new" (to change a session, send it with its id). Nothing was written.'
            )
    refuse_authored_intensity([it.session.raw for it in parsed], verb=verb)
    for it in parsed:
        try:
            for guard in (require_test_protocol_markers, require_fuelling_structured,
                          require_strength_duration_realistic, require_intensity_targets_valid):
                guard([it.session.model], scope=f"{verb} items[{it.index}]")
        except ValueError as exc:
            raise PlanWriteError(str(exc)) from exc
    return parsed, removal_ids


def _read_store(
    engine: Engine, submitted_ids: list[str], removal_ids: list[str], *, reason: str, verb: str,
) -> tuple[dict[str, tuple], set[str], list[dict] | None]:
    """The first read, outside the locks: the named rows by id, every id in use, the reason's links."""
    with session_scope(engine) as s:
        rows = {
            row.id: (row.iso_week, row.day, row.revision, session_content_of(row))
            for row in s.execute(
                select(PlanSession).where(PlanSession.id.in_([*submitted_ids, *removal_ids]))
            ).scalars()
        } if submitted_ids or removal_ids else {}
        used = set(s.execute(select(PlanSession.id)).scalars())
        links = reason_links(s, reason, verb=verb, creating=submitted_ids)
    return rows, used, links


def _refuse_stale(
    parsed: list[_Item], removals: Sequence[SessionRemoval], removal_ids: list[str], rows: dict[str, tuple], *,
    verb: str,
) -> None:
    """Every token against the first read: a stale one, or a removal of no stored session, refuses."""
    for it in parsed:
        if it.session_id:
            stored_row = rows.get(it.session_id)
            raise_if_stale(
                it.base_revision, session_token(it.session_id, stored_row[2]) if stored_row else NEW,
                what=f"session {it.session_id}", reread=f"plan_session('{it.session_id}')",
            )
    for removal, sid in zip(removals, removal_ids, strict=True):
        raise_if_stale(
            normalize(removal.base_revision), session_token(sid, rows[sid][2]) if sid in rows else NEW,
            what=f"session {sid}", reread=f"plan_session('{sid}')",
        )
        if sid not in rows:
            raise PlanWriteError(f"{verb} refused: session {sid} does not exist, so there is nothing to remove. "
                                 "Nothing was written.")


def _refuse_authored_key_session(parsed: list[_Item], stored: dict[str, dict], *, verb: str) -> None:
    """``key_session`` is carried, never authored here: an item may hold only the link stored."""
    for it in parsed:
        link = key_session_link(_general_info(it.session.raw))
        if link is None:
            continue
        kept = key_session_link(_general_info(stored.get(it.session_id or "")))
        if kept is None or entry_key(kept) != entry_key(link):
            raise PlanWriteError(
                f"{verb} refused: items[{it.index}] sets general_info.key_session, which this write does not "
                "author — leave it out, or as plan_session returned it. Nothing was written."
            )


def _place_items(parsed: list[_Item], rows: dict[str, tuple]) -> None:
    """Placement: the date decides the week; a kept date keeps its stored pair."""
    for it in parsed:
        row = rows.get(it.session_id or "")
        it.iso_week, day = storage_pair(it.session.date, (row[0], row[1]) if row else None)
        it.session.raw["day"] = day
        it.session.model = it.session.model.model_copy(update={"day": day})


def _derive_items(
    parsed: list[_Item], read_anchors: AnchorReader, *, verb: str,
) -> tuple[AnchorRead, dict[int, list[str]]]:
    """The write's one anchor read, each item derived against its own day's set of it
    (``AnchorRead.on``), and each item's untimed steps."""
    anchor_read = write_anchors(read_anchors, [it.session.model for it in parsed])
    untimed: dict[int, list[str]] = {}
    for it in parsed:
        anchors = anchor_read.on(it.session.date)
        derive_duration_checked(it.session.model, it.session.raw.get("prescription"), anchors,
                                where=f"{verb} items[{it.index}]")
        derive_intensity_into(it.session.model, it.session.raw.get("prescription"), anchors)
        if anchors is not None and anchor_read.failed is None:  # a failed read is its own report
            untimed[it.index] = untimed_steps(it.session.model, *anchors)
    return anchor_read, untimed


def _refuse_items_structure_in_prose(parsed: list[_Item]) -> None:
    """``STRUCTURE_IN_PROSE`` over the items, by the week each lands in."""
    by_week: dict[str, list[PlannedSession]] = {}
    for it in parsed:
        by_week.setdefault(it.iso_week, []).append(it.session.model)
    refuse_structure_in_prose(by_week)


def _content_of(it: _Item) -> dict:
    """The item as this write would store it, revision-shaped (its ordinal aside)."""
    return {"id": it.session_id,
            **session_content(it.iso_week, 0, it.session.model, it.session.raw.get("prescription"))}


# ── the duplicate guard: an id-less create is not a second copy of a live session ──
def _live_in_weeks(s: Session, of: list[_Item], removal_ids: list[str], submitted_ids: list[str]) -> list[dict]:
    """The live sessions in the weeks ``of`` lands in, but those this call names."""
    return [
        session_content_of(row)
        for row in s.execute(
            select(PlanSession).where(PlanSession.iso_week.in_({it.iso_week for it in of}))
        ).scalars()
        if row.id not in removal_ids and row.id not in submitted_ids
    ]


def _judge_duplicate(it: _Item, live: list[dict], anchors: WriteAnchors | None, *, verb: str) -> None:
    """A create holding a live session's content is that session (``existing``); one holding
    its date, sport and title with other content is refused."""
    matches, same = duplicate_matches(live, it.session.date, it.session.model, _content_of(it), anchors)
    if matches and not same:
        raise PlanWriteError(
            f"{verb} refused: {duplicate_refusal(it.index, it.session.model, it.session.date, matches)} "
            "Nothing was written."
        )
    it.existing = same[0]["id"] if same else None


def _judge_creates(
    engine: Engine, parsed: list[_Item], removal_ids: list[str], submitted_ids: list[str],
    anchor_read: AnchorRead, *, verb: str,
) -> None:
    """The duplicate guard's first pass: each id-less create against the call's earlier ones and the store."""
    creates = [it for it in parsed if not it.session_id]
    if creates:
        with session_scope(engine) as s:
            live = _live_in_weeks(s, creates, removal_ids, submitted_ids)
        seen: list[_Item] = []
        for it in creates:
            key = (it.session.date, it.session.model.sport, _title_key(it.session.model.title))
            if not it.allow_duplicate:
                earlier = [o for o in seen if (o.session.date, o.session.model.sport,
                                               _title_key(o.session.model.title)) == key]
                if earlier:
                    raise PlanWriteError(
                        f"{verb} refused: items[{it.index}] repeats items[{earlier[0].index}] — the same date, sport "
                        "and title. To create both, set allow_duplicate on the second. Nothing was written."
                    )
                _judge_duplicate(it, live, anchor_read.on(it.session.date), verb=verb)
            seen.append(it)


def _mint_ids(writes: list[_Item], used: set[str]) -> None:
    """Each create that is a write gets an id no session holds, minted by this write."""
    for it in writes:
        if it.session_id:
            continue
        sid = new_session_id()
        while sid in used:
            sid = new_session_id()
        used.add(sid)
        it.session.model = it.session.model.model_copy(update={"id": sid})
        it.session.raw["id"] = sid
        it.minted = True


def _touches(
    writes: list[_Item], stored: dict[str, dict], removal_ids: list[str], anchor_read: AnchorRead,
) -> tuple[list[past_guard.SessionTouch | None], dict[str, dt.date]]:
    """What the write changes, for the past/done guard: every touch, and the stored sessions sent
    back as authored (no touch), by their stored date."""
    by_write = {
        it.session_id: past_guard.touch(
            it.session_id, baseline(stored.get(it.session_id), anchor_read.on(it.session.date)), _content_of(it),
        )
        for it in writes
    }
    touches = [*by_write.values(), *(past_guard.touch(sid, stored[sid], None) for sid in removal_ids)]
    kept = {sid: past_guard.content_date(stored[sid]) for sid, t in by_write.items() if t is None and sid in stored}
    return touches, kept


def _recheck_tokens(
    s: Session, writes: list[_Item], removals: Sequence[SessionRemoval], removal_ids: list[str],
) -> None:
    """Every named session's token again, under the week locks: a stale one refuses the write."""
    for it in writes:
        if not it.minted:
            raise_if_stale(it.base_revision, session_token_for(s, it.session_id),
                            what=f"session {it.session_id}", reread=f"plan_session('{it.session_id}')")
    for removal, sid in zip(removals, removal_ids, strict=True):
        raise_if_stale(normalize(removal.base_revision), session_token_for(s, sid),
                        what=f"session {sid}", reread=f"plan_session('{sid}')")


def _rejudge_creates(
    s: Session, parsed: list[_Item], removal_ids: list[str], submitted_ids: list[str],
    anchor_read: AnchorRead, used: set[str], *, verb: str,
) -> list[_Item]:
    """The duplicate guard again, under the week locks, over every id-less create but an
    ``allow_duplicate`` one, those the first pass judged ``existing`` included; returns the items to
    write, an id minted for each create that was ``existing``."""
    # Every week a create lands in is locked now: another call's copy committed since the first
    # pass (a client retry in flight) is judged here, and so is the session an ``existing`` item
    # matched, edited or moved since: one that no longer matches is a create, one that matches
    # with other content a duplicate refused.
    # An id-less create: its id minted by this write, or none yet (``existing``).
    rechecked = [it for it in parsed if (it.minted or not it.session_id) and not it.allow_duplicate]
    if rechecked:
        live = _live_in_weeks(s, rechecked, removal_ids, submitted_ids)
        for it in rechecked:
            _judge_duplicate(it, live, anchor_read.on(it.session.date), verb=verb)
    writes = [it for it in parsed if it.existing is None]
    _mint_ids(writes, used)
    return writes


def _write_rows(
    s: Session, writes: list[_Item], removal_ids: list[str], stamp: Stamp, anchor_read: AnchorRead,
    record: frozenset[str],
) -> tuple[bool, list[SessionOutcome], dict[int, str], dict[str, dict | None], dict[str, dict | None]]:
    """Tombstone each removal, then upsert each write in its place (a session of ``record`` keeps its
    stored values): changed, the removals, the statuses, and each changed session as read here,
    under the week locks, before it was written and as it was written (``SessionsResult.before`` and
    ``after``)."""
    changed = False
    removed: list[SessionOutcome] = []
    before: dict[str, dict | None] = {}
    after: dict[str, dict | None] = {}
    for sid in removal_ids:
        row = get_plan_session(s, sid)
        if row is None:  # the token check (_recheck_tokens) already refuses this; a removal needs its row
            raise PlanWriteConflict(
                f"CONFLICT: session {sid} was removed by another writer while this write was in flight, so "
                "nothing was written. Recovery: re-read with plan_week."
            )
        was_on = session_date(row.iso_week, str(row.day))
        before[sid], after[sid] = copy.deepcopy(session_content_of(row)), None
        tombstone_session(s, row, stamp)
        changed = True
        removed.append(SessionOutcome(session_id=sid, date=was_on, status="removed", base_revision=NEW))

    appended: dict[str, int] = {}
    statuses: dict[int, str] = {}
    for it in writes:
        row = get_plan_session(s, it.session_id)
        was = None if row is None else copy.deepcopy(session_content_of(row))
        ordinal = row.ordinal if row is not None and row.iso_week == it.iso_week else next_ordinal(
            s, it.iso_week, appended,
        )
        content = session_content(it.iso_week, ordinal, it.session.model, it.session.raw.get("prescription"))
        wrote = upsert_session(
            s, it.session_id, content, stamp, anchors=anchor_read.on(it.session.date),
            prediction=anchor_read.prediction(it.session.model, it.session.date),
            record=it.session_id in record,
        )
        changed |= wrote
        if wrote:
            before[it.session_id] = was
            after[it.session_id] = copy.deepcopy({"id": it.session_id, **content})
        statuses[it.index] = "created" if row is None else "updated" if wrote else "unchanged"
    return changed, removed, statuses, before, after


def _outcomes(
    s: Session, parsed: list[_Item], statuses: dict[int, str], untimed: dict[int, list[str]],
) -> list[SessionOutcome]:
    """Each item's outcome, in the order sent (an ``existing`` one as judged under the week locks)."""
    return [
        SessionOutcome(
            session_id=it.existing or it.session_id, date=it.session.date,
            status="existing" if it.existing else statuses[it.index],
            base_revision=session_token_for(s, it.existing or it.session_id),
            untimed_steps=untimed.get(it.index) or None,
        )
        for it in parsed
    ]


def keep_legacy_strength_tss(
    session_id: str | None, session: DatedSession, stored: dict | None, anchors: WriteAnchors | None,
    as_written: Callable[[], dict], *, verb: str, read_executed: past_guard.ExecutedReader,
) -> None:
    """Put a stored strength session's legacy frozen ``estimated_tss`` back into ``session`` (the
    item's parse, raw and model), in place, when the author's copy omits it, the rest of the copy
    is the session as stored, and the session is past or done: the record is then left as it is,
    not refused. ``stored`` is the session's revision-shaped content, ``as_written`` the item as
    the write would store it. The draft overlay calls it too (``traen.coach.draft``), so a draft
    reads the session as this write leaves it.

    Until issue 829 the write froze ``round(minutes / 60 × 40, 1)`` into a strength
    prescription that stated no load, so a faithful copy without it would otherwise read as a
    change to the record. A future session is left alone: a copy without the field drops to the
    read-time rate, and one that echoes the stored value (``plan_session`` serves it) keeps it as
    if authored, so such sessions stay at 40/h until a copy leaves it out."""
    if session.model.sport != "strength" or stored is None:
        return
    presc = session.raw.get("prescription")
    incoming = presc.get("general_info") if isinstance(presc, dict) else None
    kept_presc = stored.get("prescription")
    kept = kept_presc.get("general_info") if isinstance(kept_presc, dict) else None
    if not isinstance(incoming, dict) or not isinstance(kept, dict) or incoming.get("estimated_tss") is not None:
        return
    frozen, minutes = kept.get("estimated_tss"), kept.get("estimated_duration_minutes")
    if frozen is None or minutes is None:
        return
    if not matches_legacy_default(frozen, minutes):
        return
    before = baseline(stored, anchors)
    as_sent = as_written()
    restored = copy.deepcopy(as_sent)
    restored["prescription"]["general_info"]["estimated_tss"] = frozen
    touch = past_guard.touch(session_id, before, as_sent)
    if touch is None or past_guard.touch(session_id, before, restored) is not None:
        return
    if past_guard.judge([touch], verb=verb, today=athlete_today(), read_executed=read_executed).refusal is None:
        return
    incoming["estimated_tss"] = frozen
    session.model.prescription.general_info.estimated_tss = frozen


def _general_info(content: dict | None) -> dict | None:
    """A session content's ``prescription.general_info`` mapping, when it has one."""
    prescription = (content or {}).get("prescription")
    info = prescription.get("general_info") if isinstance(prescription, dict) else None
    return info if isinstance(info, dict) else None
