"""A draft laid over the stored plan: the sessions a ``put_sessions`` call would leave on
record, read without writing anything (the MCP pivot, WP3b).

``plan_audit`` and ``training_forecast`` take a :class:`~traen.schemas.plan_sessions.PlanDraft`,
which is ``put_sessions``' payload without its tokens, and read the plan as it would stand
after that write:

- each item is parsed exactly as the write parses it (:func:`traen.coach.write.dated_session`:
  one session, ``day`` its ISO date) and placed where the write would store it
  (:func:`traen.plan.dates.storage_pair`), so a session that keeps its date keeps its stored
  ``(iso_week, day)``, and a new date is a move;
- an item naming a stored id replaces that session wherever it was, and an item with no id,
  or an id not on record, is a new session — unless the write's duplicate guard
  (:func:`traen.coach.write.duplicate_matches`) finds an id-less item in a live session
  with its date, sport and title: holding the same content it IS that session (the write
  answers ``existing`` and creates nothing), so it is not laid over a second time; holding
  other content it is laid over as drafted, carrying the write's refusal (``refused``);
- an id-less item with the date, sport and title of an earlier id-less item of the draft is
  laid over as drafted, carrying the refusal the write gives a repeat within one call: a draft
  cannot set ``allow_duplicate``, so the repeat is always refused;
- each id in ``remove`` is left out;
- the run, bike and swim minutes of each item are derived from its structure against the
  read's anchors for the item's date, as the write derives them (``traen.coach.derived``);
- an item that sends a stored session back as authored, when that session is the record
  (dated before today, or done), is read as stored, because the write keeps it: the plan's
  numbers for it (minutes, effective intensity, load) are the stored ones. The judgement is
  ``traen.coach.past_guard``'s, after the write's own step that puts back a legacy strength
  load the copy omits (:func:`traen.coach.write.keep_legacy_strength_tss`). The audit's
  per-item checks still judge the item as sent (``OverlaidSession.as_sent``), as the write's
  guards judge the submitted copy.

Nothing is written and no token is read: a draft says what is proposed, and the write
decides what lands. The draft is refused only for what makes it meaningless — an item that
does not parse, an id named twice, a removal of a session not on record. What the WRITE would
refuse about the drafted content is the audit's to report (``submission_blockers``).

Pure apart from the one read of the stored sessions, in the session the caller hands in, and
the executed read (``read_executed``, an enrichment here: ``traen.analytics.executed_sessions``)
in that session too, asked only about a session sent back as authored that is dated today or later.

The other way round, :func:`with_contents` reads a plan around a write that committed: the stored
plan with the sessions that write changed set to the contents it read, or to those it stored. The
write's answer reads what the write changed from the two (``traen.coach.audit_read``,
``build_write_audits``).
"""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Mapping
from functools import partial

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from traen.analytics.prediction.snapshot import DayInputs
from traen.coach import past_guard
from traen.coach.derived import WriteAnchors, baseline, derive_duration_into, derive_intensity_into
from traen.coach.write import (
    DatedSession,
    ExecutedReader,
    PlanWriteError,
    dated_session,
    derive_duration_checked,
    duplicate_matches,
    duplicate_refusal,
    keep_legacy_strength_tss,
    session_content,
    session_content_of,
)
from traen.db.coach_models import PlanSession
from traen.plan.dates import iso_week_of, session_date, storage_pair
from traen.plan.file_io import PlanLoadError
from traen.plan.overlay import OverlaidSession, PlanOverlay
from traen.plan.schema import PlannedSession
from traen.plan.session_row import SESSION_COLUMNS, session_of
from traen.refusal import Refused
from traen.schemas.plan_sessions import PlanDraft
from traen.schemas.plan_vocabulary import is_session_id
from traen.timezone import athlete_today

#: A drafted session that is new to its week lands after every stored one, as the write
#: appends it.
_APPENDED = 10_000


class DraftRefused(Refused):
    """A draft that cannot be laid over the plan: the message names the item and why."""

    code = "DRAFT_REFUSED"


def _stored_date(row: PlanSession) -> dt.date | None:
    """A row's calendar date; None for a stored ``day`` no date can be read from."""
    try:
        return session_date(row.iso_week, str(row.day))
    except ValueError:
        return None


def stored_session(row: PlanSession) -> PlannedSession:
    return PlannedSession.model_validate(session_of(row))


def _as_written(dated: DatedSession, iso_week: str, day: str, anchors: WriteAnchors | None) -> dict:
    """An item as ``put_sessions`` would store it, revision-shaped with no id: what its
    duplicate guard holds against a live session, and what its past/done guard compares with
    the stored session an item names. The write's own steps, on copies:
    the session placed, its run, bike or swim minutes and its effective intensity derived
    under the read's anchors."""
    raw = copy.deepcopy(dated.raw)
    prescription = raw.get("prescription")
    model = dated.model.model_copy(update={"day": day}, deep=True)
    derive_duration_into(model, prescription, anchors)
    derive_intensity_into(model, prescription, anchors)
    return {"id": None, **session_content(iso_week, 0, model, prescription)}


def _named_ids(draft: PlanDraft, items: list) -> list[str]:
    """Every id the draft names, refusing one named twice or a removal that is not an id."""
    removals = [sid.strip() for sid in draft.remove or []]
    for sid in removals:
        if not is_session_id(sid):
            raise DraftRefused(f'draft.remove names {sid!r}, which is not a session id ("s_" + 10 characters)')
    named = [dated.model.id for dated in items if dated.model.id] + removals
    twice = sorted({sid for sid in named if named.count(sid) > 1})
    if twice:
        raise DraftRefused(f"the draft names {', '.join(twice)} more than once — name each session once")
    return removals


def overlay(
    s: Session,
    draft: PlanDraft | None,
    *,
    first: dt.date,
    last: dt.date | None,
    anchors: WriteAnchors | DayInputs | None,
    read_executed: ExecutedReader,
) -> PlanOverlay:
    """The plan from ``first`` to ``last`` (``None``: everything after ``first``) with
    ``draft`` laid over the stored sessions. ``anchors`` are the read's ``(profile,
    zone_sets)``, which a drafted session's minutes are derived against, and which its
    duplicate guard re-derives a live session under, as the write's own anchor read; a
    reader's :class:`DayInputs` gives each item the set of its own date, as the write's
    ``AnchorRead.on`` does.
    ``read_executed``, read in ``s``, names the done sessions among those sent back as authored.

    Raises :class:`DraftRefused` for an item that does not parse or a draft that names an
    id twice or removes a session that is not on record."""
    draft = draft or PlanDraft()
    executed = partial(read_executed, s)
    items = []
    for index, text in enumerate(draft.items or []):
        try:
            items.append(dated_session(text, where=f"draft items[{index}]"))
        except (PlanWriteError, PlanLoadError) as exc:
            raise DraftRefused(str(exc)) from exc
    removals = _named_ids(draft, items)
    drafted_ids = [dated.model.id for dated in items if dated.model.id]
    # The weeks an id-less item lands in: the duplicate guard reads their live sessions,
    # inside the span or not.
    create_weeks = {iso_week_of(dated.date) for dated in items if not dated.model.id}

    span = PlanSession.iso_week >= iso_week_of(first)
    if last is not None:
        span = span & (PlanSession.iso_week <= iso_week_of(last))
    named = [*drafted_ids, *removals]
    scope = or_(span, PlanSession.id.in_(named)) if named else span
    if create_weeks:
        scope = or_(scope, PlanSession.iso_week.in_(create_weeks))
    rows = list(s.execute(
        select(PlanSession).where(scope).order_by(PlanSession.iso_week, PlanSession.ordinal, PlanSession.id)
    ).scalars())
    by_id = {row.id: row for row in rows}
    missing = [sid for sid in removals if sid not in by_id]
    if missing:
        raise DraftRefused(f"draft.remove names {', '.join(missing)}, which is not on record — see plan_week")

    def in_span(day: dt.date) -> bool:
        return day >= first and (last is None or day <= last)

    replaced = {*drafted_ids, *removals}
    sessions = [
        OverlaidSession(session=stored_session(row), iso_week=row.iso_week, date=day, ordinal=row.ordinal)
        for row in rows
        if row.id not in replaced and (day := _stored_date(row)) is not None and in_span(day)
    ]
    # What the write's duplicate guard holds an id-less item against: the live sessions of
    # the weeks such items land in, less every session the draft names.
    live = [session_content_of(row) for row in rows if row.iso_week in create_weeks and row.id not in replaced]

    placed: list[OverlaidSession] = []
    moved_from: dict[str, dt.date] = {}
    # The stored sessions an item sends back as authored (no touch, as the write's guard reads
    # it), by their stored date: the past/done guard names those that are the record.
    as_authored: dict[str, dt.date] = {}
    # The id-less items before this one, as written: the write refuses a create that repeats
    # one of them, and a draft cannot say ``allow_duplicate``.
    creates: list[tuple[int, dict]] = []
    for index, dated in enumerate(items):
        on_day = anchors.on(dated.date) if isinstance(anchors, DayInputs) else anchors
        row = by_id.get(dated.model.id or "")
        iso_week, day = storage_pair(dated.date, (row.iso_week, str(row.day)) if row is not None else None)
        stored = session_content_of(row) if row is not None else None
        keep_legacy_strength_tss(row.id if row is not None else None, dated, stored, on_day,
                                 partial(_as_written, dated, iso_week, day, on_day),
                                 verb="the draft", read_executed=executed)
        model = dated.model.model_copy(update={"day": day}, deep=True)
        try:
            derive_duration_checked(model, None, on_day, where=f"draft items[{index}]")
        except PlanWriteError as exc:
            raise DraftRefused(str(exc)) from exc
        stays = row is not None and row.iso_week == iso_week
        if row is not None and (was := _stored_date(row)) is not None:
            if was != dated.date:
                moved_from[row.id] = was
            if past_guard.touch(row.id, baseline(stored, on_day), _as_written(dated, iso_week, day, on_day)) is None:
                as_authored[row.id] = was
        existing = refused = None
        if not dated.model.id:
            written = _as_written(dated, iso_week, day, on_day)
            earlier = [content for _index, content in creates]
            repeats, _same = duplicate_matches(earlier, dated.date, dated.model, written, on_day)
            if repeats:
                repeated = creates[earlier.index(repeats[0])][0]
                refused = (f"items[{index}] repeats items[{repeated}] — the same date, sport and title. "
                           "put_sessions refuses the call unless the second sets allow_duplicate.")
            else:
                matches, same = duplicate_matches(live, dated.date, dated.model, written, on_day)
                if same:
                    existing = same[0]["id"]
                elif matches:
                    refused = duplicate_refusal(index, dated.model, dated.date, matches)
            creates.append((index, written))
        placed.append(OverlaidSession(
            session=model, iso_week=iso_week, date=dated.date, ordinal=row.ordinal if stays else _APPENDED + index,
            drafted=True, item=index, existing=existing, refused=refused,
        ))
    # The write stores nothing for a session of the record sent back as authored, its derived
    # values included, so the plan it leaves holds that session as stored; the copy as sent is
    # what the write's guards judge.
    record = past_guard.judge(
        [], verb="the draft", today=athlete_today(), read_executed=executed, kept=as_authored,
    ).record
    placed = [
        o.model_copy(update={"session": stored_session(by_id[o.session.id]), "as_sent": o.session})
        if o.session.id in record else o
        for o in placed
    ]
    removed = {sid: day for sid in removals if (day := _stored_date(by_id[sid])) is not None}

    sessions += [o for o in placed if in_span(o.date) and o.existing is None]
    sessions.sort(key=lambda o: (o.date, o.ordinal))
    return PlanOverlay(first=first, last=last, sessions=sessions, drafted=placed, removed=removed,
                       moved_from=moved_from)


def with_contents(plan: PlanOverlay, contents: Mapping[str, dict | None]) -> PlanOverlay:
    """``plan``, read from the store after a session write committed, with each session of
    ``contents`` set to that content (revision-shaped, its placement included), or left out where it
    is None.

    Given a write's ``SessionsResult.before`` (each session it changed as its transaction read it
    under the week locks; None for one it created), it is the plan as it stood before the write;
    given its ``after`` (each as the write stored it; None for one it removed), the plan as the write
    left it, whatever another writer did to those sessions since. Every other session is ``plan``'s
    own, so another writer's change to any of them is on both sides and is not the write's. Within
    ``plan``'s span only, as the overlay reads it. Pure."""

    def in_span(day: dt.date) -> bool:
        return day >= plan.first and (plan.last is None or day <= plan.last)

    back = [
        OverlaidSession(
            session=PlannedSession.model_validate({"id": sid, **{field: content[field] for field in SESSION_COLUMNS}}),
            iso_week=content["iso_week"], date=day, ordinal=content["ordinal"],
        )
        for sid, content in contents.items()
        if content is not None and in_span(day := past_guard.content_date(content))
    ]
    sessions = [o for o in plan.sessions if o.session.id not in contents] + back
    sessions.sort(key=lambda o: (o.date, o.ordinal))
    return PlanOverlay(first=plan.first, last=plan.last, sessions=sessions, drafted=[], removed={}, moved_from={})
