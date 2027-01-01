"""The item write: one call's items, checked whole, then written in one transaction (P2-FORMATS-SPEC §3).

``envelope_for`` is the one place an item's ``kind``, ``status``, ``is_open``, ``due_on`` and
``week_key`` columns come from; the caller never sends them. :func:`put_items` is the write.

**One fault refuses the whole call; nothing is written.** Every refusal is a
:class:`PlanItemsRefused` with a stable code (``traen.coach.items.checks.Code``); its message names
the item (its index in the call and its id), the repair, and ends "Nothing was written." The checks
run in this order:

1. On each item alone, before the transaction: its YAML (``load_item_yaml``; a YAML error, an
   anchor, alias or merge key and a string that cannot be stored are ``FORMAT``), the measures off
   the list and an episode with no fact on the RAW content
   (``checks.raw_faults``), the format (``parse_item``: ``FORMAT``), its texts
   (``checks.required_texts``), a phase's weeks (``checks.phase_bounds``) and an episode's closing
   day against its onset (``checks.closing_order``).
2. Inside one transaction, under a per-athlete advisory lock taken as its first statement, so two
   writes of one athlete never interleave (phase overlap and a week's uniqueness read the state the
   write lands on): the brief's marks when the caller hands them (``STALE_BRIEF``: the athlete's item
   revisions counted, ``read.revision_count``, then their input mark,
   ``traen.interactions.input_log.input_mark``, a moved one raised as ``input_log.InputMoved`` with
   the new input and the marks read here); per item, its id and token (``STALE_ITEM``,
   ``UNKNOWN_ID``), its refs (``checks.refs_exist``), its episode's fact and a schedule written as a rule or
   a fact (``checks.schedule_elsewhere``), then against its stored content ``SEALED``, ``VERDICT_REWRITTEN``
   and the frozen-past guard (``frozen.refusal``, ``FROZEN_PAST``); over the state after the whole call, one
   week item per ISO week (``STALE_ITEM``) and no two set phases sharing a day (``PHASE_OVERLAP``); the
   ``confirm`` ids and the ids the reason names (``UNKNOWN_ID``).

**The day is the athlete's, read here** (``athlete_today()``): the write takes no ``today`` and no
override, so no caller can hand the guard an earlier day.

**Accepted without a write:** an update equal to the stored item (``unchanged``), and a repeated
create, a ``new`` item whose kind and canonical content (``schemas.plan_items.canonical``) equal a
current item's: it answers that item as ``existing``.

**Injected, never imported:** the measures stamp and the threshold read come from the caller
(``traen.analytics.plan_measures.stamp`` and ``print_measure``), as the session write takes its
executed read. That module's closure reaches the commitments, which this package must not
(``commitment-authorship`` follows ``traen/coach/write/``, which imports this package's checks).
"""

from __future__ import annotations

import json
import re
import secrets
import string
from collections.abc import Sequence
from datetime import date
from typing import Literal, NamedTuple, Protocol, get_args

import structlog
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traen.coach.items import checks, frozen
from traen.coach.items.checks import Fault, ItemWarning
from traen.db.coach_models import WRITE_ID, PlanSession, new_write_id
from traen.db.identity import ATHLETE_ID_DEFAULT
from traen.db.page_cache_models import AthleteDataVersion
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.scoped import bound_lock_wait
from traen.db.session import session_scope
from traen.interactions.input_log import InputMoved, input_mark, input_news
from traen.memo import analytics_memo, carry_in, carry_out, memo_active
from traen.plan.dates import iso_week_of, session_date, week_span
from traen.plan.items_read import StoredItems, assessment_holders, coach_page, revision_count, set_phases, time_holder
from traen.plan.revision import NEW, item_token, normalize, stale_reason
from traen.refusal import CodedRefused
from traen.schemas.anchor_names import AnchorName
from traen.schemas.plan_items import (
    CONFIRM_MAX,
    ECHO_MAX_CHARS,
    ITEM_YAML_MAX_CHARS,
    ITEMS_MAX,
    MEASURE_NAMES,
    OPEN_STATUSES,
    PHASE_MAX_DAYS,
    REASON_MAX_CHARS,
    RETIRED_KINDS,
    ItemFormat,
    ItemPut,
    ThresholdMeasure,
    canonical,
    clip,
    is_item_id,
    item_texts,
    load_item_yaml,
    parse_item,
)
from traen.schemas.plan_vocabulary import is_session_id
from traen.schemas.storable import CANNOT_BE_STORED, storable
from traen.timezone import athlete_today

logger = structlog.get_logger(__name__)

# ── the envelope ─────────────────────────────────────────────────────────────


class Envelope(BaseModel):
    """The columns an item's format decides. ``due_on`` is what the due list and the overdue bucket
    sort by; it is set only while the item is open, and only from a date (never "not stated" or
    "standing"). ``week_key`` is set on a week item only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    status: str
    is_open: bool
    due_on: date | None
    week_key: str | None


def _a_date(value: object) -> date | None:
    return value if isinstance(value, date) else None


def envelope_for(item: ItemFormat) -> Envelope:
    """The derived columns of one item.

    ``is_open``: the status is one of the kind's open statuses (``OPEN_STATUSES``). ``due_on``, while
    open: an event's ``on`` and any other goal's ``review_on``; an ask's ``due_on``; a rule's
    ``review_on``, a hypothesis's ``check_on`` and an episode's ``next_check_on`` when each is a date.
    NULL for every other kind and whenever the item is closed. ``week_key``: a week item's ``week``.
    """
    kind, status = item.kind, item.status
    is_open = status in OPEN_STATUSES[kind]
    due_on: date | None = None
    week_key: str | None = None
    if kind == "week":
        week_key = item.week
    elif kind == "goal":
        due_on = item.review_on if item.ongoing else item.on
    elif kind == "ask":
        due_on = item.due_on
    elif kind == "rule":
        due_on = _a_date(item.review_on)
    elif kind == "hypothesis":
        due_on = _a_date(item.check_on)
    elif kind == "episode":
        due_on = _a_date(item.next_check_on)
    return Envelope(
        kind=kind, status=status, is_open=is_open, due_on=due_on if is_open else None, week_key=week_key
    )


# ── refusals, results and the injected reads ─────────────────────────────────


class PlanItemsRefused(CodedRefused):
    """An item write (or undo, or revert) refused whole: nothing was written. ``code`` is stable.

    The message is for the athlete's own Claude: it may quote what the caller sent (clipped,
    ``schemas.plan_items.clip``; an id only when it has an id's shape). An adapter logs the code,
    never the message."""


#: The repair each refusal names, after what is wrong.
REPAIRS: dict[str, str] = {
    "FORMAT": "Correct the field as the error says.",
    "NO_BRIEF": "Call plan_brief() and write with the brief_token it returns.",
    "STALE_BRIEF": "Call plan_brief() and write with the brief_token it returns.",
    "STALE_ITEM": "Re-read with plan_items(ids=[…]), merge your change into what it returns, and write with "
                  "the base_revision it hands back.",
    "UNKNOWN_ID": "Correct the id, or leave it out: plan_items(kind=…) lists the items, plan_week(…) the "
                  "sessions.",
    "MEASURE_NOT_ON_LIST": f"Name a measure on the list: {', '.join(MEASURE_NAMES)}.",
    "PHASE_WEEKS": f"Start the phase on a Monday and end it on a Sunday, at most {PHASE_MAX_DAYS} days in all.",
    "PHASE_OVERLAP": "Move this phase's dates, or end or withdraw the other phase first.",
    "SEALED": "Write a new fact and set superseded_by on the old fact to it (an undated closing's day, learned "
              "later, is a new fact alone), write a new hypothesis and link the old one, or write another session's "
              "assessment as an item of its own.",
    "VERDICT_NO_EVIDENCE": 'Add the evidence (a hypothesis or a goal: its outcome); it may say "not stated". A skill '
                           "also names the athlete's own word: write it as a fact first, then its id in rests_on. An "
                           "assessment of a session nobody recorded or described says cannot_tell.",
    "VERDICT_REWRITTEN": "Write a new hypothesis.",
    "EPISODE_NO_FACT": "Write the fact first, then name its id in rests_on.",
    "REQUIRED_TEXT": 'State the text; it may say "not stated".',
    "FROZEN_PAST": "",
    "TEXT_CAP": "Shorten the text to its cap.",
    "UNDO_CHAIN": "Restore the items one at a time to the revision you want instead.",
    "SCHEDULE_ELSEWHERE": "Write it as a schedule item: time (the most each weekday holds), fixed (a session tied to a "
                          "weekday) or dates (a trip, a closure).",
}


def shown_id(value: object) -> str:
    """An id as a refusal may echo it: as sent when it has the shape of an item, write or session id,
    else "the id" (the caller's text is never quoted at length)."""
    shaped = is_item_id(value) or is_session_id(value) or (isinstance(value, str) and WRITE_ID.fullmatch(value))
    return value if shaped else "the id"


def refuse(fault: Fault, *, index: int | None = None, item_id: str | None = None) -> PlanItemsRefused:
    """The refusal of ``fault``, naming the item (``index`` in the call, ``item_id``) or the call."""
    item_id = shown_id(item_id) if item_id is not None else None
    if index is not None:
        where = f"item {index} ({item_id or 'new'})"
    else:
        where = f"item {item_id}" if item_id else "the call"
    repair = REPAIRS.get(fault.code, "")
    text = f"{where}: {fault.message.rstrip('. ')}." + (f" {repair}" if repair else "") + " Nothing was written."
    return PlanItemsRefused(fault.code, text)


class MeasureStamp(Protocol):
    """``traen.analytics.plan_measures.stamp``: the measures stamp of one revision."""

    def __call__(self, session: Session, item: ItemFormat, *, today: date, items: StoredItems) -> dict | None: ...


class MeasurePrint(Protocol):
    """``traen.analytics.plan_measures.print_measure``: one measure printed for a day."""

    def __call__(self, session: Session, ref: ThresholdMeasure, *, on: date) -> BaseModel: ...


ItemState = Literal["created", "updated", "unchanged", "existing"]


class ItemOutcome(BaseModel):
    """What the write did with one item of the call. ``measures`` is the stamp it stored (None when
    it cut no revision, or the item names no measure)."""

    index: int
    id: str
    kind: str
    status: ItemState
    base_revision: str
    measures: dict | None = None


class Dependant(BaseModel):
    """An item or session written against a parent whose dates this write changed: a week in the
    old or new span, a phase's sessions from today on (P2 §3)."""

    parent: str
    kind: Literal["week", "session"]
    id: str
    on: date | None = None


class ItemsResult(BaseModel):
    """One item write. ``write_id`` is None when it changed nothing; ``stamp`` is the athlete's item
    revision count after it, what a fresh brief token signs."""

    write_id: str | None = None
    items: list[ItemOutcome] = Field(default_factory=list)
    confirmed: list[str] = Field(default_factory=list)
    dependants: list[Dependant] = Field(default_factory=list)
    warnings: list[ItemWarning] = Field(default_factory=list)
    stamp: int


# ── shared by the write, the undo and the revert ─────────────────────────────


def lock_items(session: Session) -> None:
    """Serialise this athlete's item writes until the transaction ends: a transaction-scoped
    advisory lock keyed on the athlete (the ``app.athlete_id`` setting every transaction carries),
    as ``declare_threshold``'s. Taken before anything else of the transaction; released at commit or
    rollback. No lock of that transaction is waited for longer than ``db.scoped.LOCK_WAIT``
    (:func:`~traen.db.scoped.bound_lock_wait`), which the adapters answer as ``BUSY``."""
    bound_lock_wait(session)
    key = func.hashtextextended(func.concat("traen.plan_items:", func.current_setting("app.athlete_id")), 0)
    session.execute(select(func.pg_advisory_xact_lock(key)))


_ID_ALPHABET = string.ascii_lowercase + string.digits


def new_item_id() -> str:
    """A fresh item id: ``i_`` + 12 of ``[a-z0-9]`` from ``secrets`` (``ck_plan_item_id``)."""
    return "i_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(12))


def check_reason(reason: str) -> None:
    """A write's, an undo's or a revert's reason: stated, storable, and at most ``REASON_MAX_CHARS``.
    Checked before any SQL."""
    if not storable(reason):
        raise refuse(Fault(code="FORMAT", message=f"the reason holds {CANNOT_BE_STORED}"))
    if not reason.strip():
        raise refuse(Fault(code="REQUIRED_TEXT", message="the reason is empty"))
    if len(reason) > REASON_MAX_CHARS:
        raise refuse(Fault(code="FORMAT", message=(
            f"the reason is {len(reason)} characters, over the cap of {REASON_MAX_CHARS}")))


def no_longer_reads(what: str, exc: ValidationError) -> str:
    """Why stored content no longer parses, by the fields that fail (their names only, never their text):
    a value a format has since dropped, such as a rule's ``set_by: planner`` (WORKLOG D259)."""
    fields = sorted({str(error["loc"][-1]) for error in exc.errors() if error.get("loc")})
    return (f"{what} no longer reads as its format (fields: {', '.join(fields) or 'none named'}); write the item "
            "as it should read now")


def parsed_row(row: PlanItem) -> ItemFormat:
    """A stored item read back through its format; ``FORMAT`` (:func:`no_longer_reads`) when it no longer
    parses, or with what replaces its kind when that kind is retired (``RETIRED_KINDS``)."""
    if row.kind in RETIRED_KINDS:
        raise refuse(Fault(code="FORMAT", message=RETIRED_KINDS[row.kind]), item_id=row.id)
    try:
        return parse_item({**row.content, "id": row.id, "kind": row.kind, "status": row.status})
    except ValidationError as exc:
        raise refuse(Fault(code="FORMAT", message=no_longer_reads("the stored item", exc)), item_id=row.id) from None


def canonical_of(content: dict) -> dict:
    """Stored content (an item's or a revision's) in its canonical form, read again through its format so a
    field the format gained since compares as its default; as stored when it no longer parses. The form
    every comparison of stored content takes, the undo's too."""
    try:
        return canonical(parse_item(content))
    except ValidationError:
        return dict(content)


def stored_content(row: PlanItem) -> dict:
    """A stored item's canonical content (:func:`canonical_of`), its kind and status read off its row."""
    return canonical_of({**row.content, "kind": row.kind, "status": row.status})


def reason_links(session: Session, reason: str) -> list[dict] | None:
    """The item and session ids ``reason`` names, as ``reason_links`` stores them (``{"kind": "item"
    | "session", "id": …}``, in order of first appearance), or None when it names none. Resolved by
    ``checks.reason_refs``, which the session write shares; an unknown one refuses the call
    (``UNKNOWN_ID``): an item of this athlete, a session live or with a revision (an item the call
    creates has no id the caller could know)."""
    refs = checks.reason_refs(session, reason)
    unknown = refs.unknown_items + refs.unknown_sessions
    if unknown:
        raise refuse(Fault(code="UNKNOWN_ID", message=(
            f"the reason names {', '.join(unknown)}, which {'is' if len(unknown) == 1 else 'are'} "
            "no item or session of this plan")))
    return refs.links


class Landing(BaseModel):
    """One item revision to cut: its id, its parsed content, whether its row exists, and its index in the call
    (None for an undo's or a revert's, and for an item the call only confirms)."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    item_id: str
    item: ItemFormat
    exists: bool
    index: int | None = None


def land(
    session: Session, landings: Sequence[Landing], *, author: str, reason: str, links: list[dict] | None,
    stamp_measures: MeasureStamp, today: date, reverts_write_id: str | None = None,
) -> tuple[str, dict[str, tuple[int, dict | None]]]:
    """Write each landing's row and one revision of it, under one fresh write id. Every caller has made its
    own checks but one: what an assessment may say of its session rests on the facts its stamp reads, so it is
    checked here, on the stamp stored (``checks.assessment_fault``), and refuses the write whole, whichever
    path it came by. The rows first, flushed, so the stamp reads the write's own state (``StoredItems`` over
    this session); then each revision with its stamp. ``ts`` and ``updated_at`` are one read of the
    database's clock. Returns the write id and, per item, its new revision and stamp."""
    write_id = new_write_id()
    # One read of the database's clock, after the lock: the writes of one athlete are serialised by
    # the lock, so their times order as they landed (the undo's "newest undo" reads them).
    now = session.execute(select(func.clock_timestamp())).scalar_one()
    revisions: dict[str, int] = {}
    for landing in landings:
        envelope = envelope_for(landing.item)
        content = canonical(landing.item)
        columns = dict(status=envelope.status, is_open=envelope.is_open, due_on=envelope.due_on,
                       week_key=envelope.week_key, content=content, updated_at=now)
        if landing.exists:
            revisions[landing.item_id] = session.execute(
                update(PlanItem).where(PlanItem.id == landing.item_id)
                .values(revision=PlanItem.revision + 1, **columns).returning(PlanItem.revision)
            ).scalar_one()
        else:
            session.execute(pg_insert(PlanItem).values(
                id=landing.item_id, kind=envelope.kind, revision=1, created_at=now, **columns))
            revisions[landing.item_id] = 1
    session.flush()
    source = StoredItems(session)
    out: dict[str, tuple[int, dict | None]] = {}
    for landing in landings:
        measures = stamp_measures(session, landing.item, today=today, items=source)
        fault = checks.assessment_fault(landing.item, measures)
        if fault is not None:
            raise refuse(fault, index=landing.index, item_id=landing.item_id if landing.exists else None)
        session.add(PlanItemRevision(
            item_id=landing.item_id, revision=revisions[landing.item_id], content=canonical(landing.item),
            author=author, reason=reason, write_id=write_id, reverts_write_id=reverts_write_id,
            reason_links=links, measures=measures, ts=now,
        ))
        out[landing.item_id] = (revisions[landing.item_id], measures)
    session.flush()
    return write_id, out


def week_holders(session: Session) -> dict[str, str]:
    """``{week_key: item id}`` over the athlete's stored week items (a withdrawn one keeps its key)."""
    return dict(session.execute(
        select(PlanItem.week_key, PlanItem.id).where(PlanItem.week_key.is_not(None))).all())


class Placed(BaseModel):
    """One item as a write (or an undo) will leave it: its index in the call (None for an undo's),
    its id, its content."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    index: int | None = None
    item_id: str
    item: ItemFormat


def after_call_fault(session: Session, placed: Sequence[Placed]) -> tuple[Fault, Placed] | None:
    """The first fault of the state after every item in ``placed`` lands, with its item: one week item
    per ISO week (``STALE_ITEM``, a withdrawn week keeps its key), no week that another item of the
    same call frees (``FORMAT``: the rows land one by one under the week's unique key, so an exchange
    cannot), no two set phases sharing a day (``PHASE_OVERLAP``), one written assessment per session
    (``STALE_ITEM``; a withdrawn one frees it) and one standing time per day (``STALE_ITEM``; an ended one
    frees it). Read under the athlete's lock, so the stored state cannot move in between."""
    weeks = week_holders(session)
    moving = {p.item_id for p in placed if p.item.kind == "week"}
    for p in placed:
        held_by = weeks.get(p.item.week) if p.item.kind == "week" else None
        if held_by is not None and held_by != p.item_id and held_by in moving:
            return Fault(code="FORMAT", message=(
                f"week {p.item.week} is item {held_by}'s until this call returns; move that item in a call of its "
                "own first, or exchange the two items' contents instead of their weeks")), p
    weeks = {key: holder for key, holder in weeks.items() if holder not in moving}
    for p in placed:
        if p.item.kind != "week":
            continue
        holder = weeks.get(p.item.week)
        if holder is not None and holder != p.item_id:
            return Fault(code="STALE_ITEM", message=(
                f"week {p.item.week} is already item {holder}; read it with plan_items(ids=[\"{holder}\"]) and "
                "write that item with its base_revision")), p
        weeks[p.item.week] = p.item_id
    phases = {phase.id: checks.PhaseSpan(id=phase.id, starts_on=phase.starts_on, ends_on=phase.ends_on)
              for phase in set_phases(session)}
    for p in placed:
        if p.item.kind == "phase":
            phases.pop(p.item_id, None)
            if p.item.status == "set":
                phases[p.item_id] = checks.PhaseSpan(id=p.item_id, starts_on=p.item.starts_on, ends_on=p.item.ends_on)
    for p in placed:
        if p.item.kind == "phase" and p.item.status == "set":
            fault = checks.phase_overlap(phases[p.item_id], phases.values())
            if fault is not None:
                return fault, p
    judging = [p for p in placed if p.item.kind == "assessment" and p.item.status == "written"]
    judged = assessment_holders(session, [p.item.session for p in judging])
    for p in judging:
        holder = judged.setdefault(p.item.session, p.item_id)
        if holder != p.item_id:
            return Fault(code="STALE_ITEM", message=(
                f"session {p.item.session} already has assessment {holder}; read it with "
                f"plan_items(ids=[\"{holder}\"]) and write that item with its base_revision")), p
    timing = next((p for p in placed if _holds_time(p.item)), None)
    holder = time_holder(session) if timing is not None else None
    if holder is not None and holder not in {p.item_id for p in placed}:
        return Fault(code="STALE_ITEM", message=(
            f"the athlete's time per day is already item {holder}; read it with plan_items(ids=[\"{holder}\"]) and "
            "write that item with its base_revision")), timing
    paged = next((p for p in placed if _is_page(p.item)), None)
    page = coach_page(session) if paged is not None else None
    if page is not None and page.id not in {p.item_id for p in placed}:
        return Fault(code="STALE_ITEM", message=(
            f"the coach's page is already note {page.id}; read it with plan_items(ids=[\"{page.id}\"]) and write that "
            "item with its base_revision")), paged
    return None


def _holds_time(item: ItemFormat) -> bool:
    return item.kind == "schedule" and item.schedule_type == "time" and item.status == "standing"


def _is_page(item: ItemFormat) -> bool:
    return item.kind == "note" and bool(item.card) and item.status == "open"


# ── the write ────────────────────────────────────────────────────────────────


class _Prepared(BaseModel):
    """One item of the call after the checks that need no database."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    index: int
    item: ItemFormat
    base: str
    item_id: str | None = None
    before: dict | None = None
    state: ItemState | None = None


#: At most this many of a format error's lines are named, and a line is cut at this length: a refusal
#: never echoes the caller's text at length.
_FORMAT_ERRORS_SHOWN = 5
_FORMAT_LINE_MAX = 300


def _format_error(exc: ValidationError) -> str:
    """The format's errors as ``path: reason`` lines, each path part and each quoted input clipped
    (``clip``), at most five lines; the input itself is never added."""
    lines = []
    errors = exc.errors(include_url=False, include_input=True)
    for error in errors[:_FORMAT_ERRORS_SHOWN]:
        where = ".".join(clip(part) for part in error["loc"]) or "the item"
        message = error["msg"]
        value = error.get("input")
        if isinstance(value, str) and len(value) > ECHO_MAX_CHARS:
            message = message.replace(value, clip(value))
        message = _clip_quoted(message)  # a tag or a value the format quotes from the input
        lines.append(f"{where}: {message}"[:_FORMAT_LINE_MAX])
    if len(errors) > _FORMAT_ERRORS_SHOWN:
        lines.append(f"{len(errors) - _FORMAT_ERRORS_SHOWN} more")
    return "; ".join(lines)


_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")
#: A YAML problem is cut to this length (an ellipsis marks the cut): the parser's own words fit, the
#: caller's text does not.
_YAML_PROBLEM_MAX = 200


def _clip_quoted(text: str) -> str:
    """``text`` with every single- or double-quoted run clipped (``clip``): what a parser or the format
    quotes is the caller's key, value or tag."""
    return _QUOTED.sub(lambda m: repr(clip(m.group(1) if m.group(1) is not None else m.group(2))), text)


def _yaml_problem(exc: yaml.YAMLError) -> str:
    """What is wrong with a YAML text, without the caller's text: the parser's problem with any quoted
    key or value clipped, the whole cut to a short length."""
    problem = _clip_quoted(getattr(exc, "problem", None) or "not readable YAML")
    return problem if len(problem) <= _YAML_PROBLEM_MAX else problem[:_YAML_PROBLEM_MAX - 1] + "…"


def _prepare(index: int, put: ItemPut) -> _Prepared:
    """The checks one item takes alone: its size, YAML, the raw content's measures and fact, the
    format, the texts, a phase's weeks."""
    if len(put.item_yaml) > ITEM_YAML_MAX_CHARS:
        raise refuse(Fault(code="FORMAT", message=(
            f"item_yaml is {len(put.item_yaml)} characters, over the cap of {ITEM_YAML_MAX_CHARS}")), index=index)
    try:
        raw = load_item_yaml(put.item_yaml)
    except yaml.YAMLError as exc:
        raise refuse(Fault(code="FORMAT", message=f"item_yaml: {_yaml_problem(exc)}"), index=index) from None
    except RecursionError:
        raise refuse(Fault(code="FORMAT", message="item_yaml is nested too deeply"), index=index) from None
    except (ValueError, OverflowError):  # PyYAML's scanner, on an escape or a version past its range
        raise refuse(Fault(code="FORMAT", message="item_yaml: an escape or a directive is out of range"),
                     index=index) from None
    if not isinstance(raw, dict):
        raise refuse(Fault(code="FORMAT", message="item_yaml is not a mapping of fields"), index=index)
    item_id = raw.get("id") if isinstance(raw.get("id"), str) else None
    fault = checks.raw_faults(raw)
    if fault is not None:
        raise refuse(fault, index=index, item_id=item_id)
    try:
        item = parse_item(raw)
    except RecursionError:
        raise refuse(Fault(code="FORMAT", message="the item is nested too deeply"), index=index,
                     item_id=item_id) from None
    except ValidationError as exc:
        raise refuse(Fault(code="FORMAT", message=_format_error(exc)), index=index, item_id=item_id) from None
    for check in (checks.required_texts, checks.phase_bounds, checks.closing_order):
        fault = check(item)
        if fault is not None:
            raise refuse(fault, index=index, item_id=item.id)
    return _Prepared(index=index, item=item, base=normalize(put.base_revision) or "", item_id=item.id)


def _canonical_key(content: dict) -> str:
    return json.dumps(content, sort_keys=True, separators=(",", ":"))


def _span(content: dict, kind: str) -> tuple[date, date] | None:
    """The days a goal or phase puts on the plan; None for a goal that is no event (its ``on`` is when it was
    reached, which no week was written for)."""
    if kind == "goal":
        if content.get("goal_type", "event") != "event":
            return None
        day = date.fromisoformat(content["on"])
        return day, day
    return date.fromisoformat(content["starts_on"]), date.fromisoformat(content["ends_on"])


def _dependants(session: Session, prepared: Sequence[_Prepared], today: date) -> list[Dependant]:
    """For each goal whose ``on`` and each phase whose ``starts_on`` or ``ends_on`` this write
    changes: the open week items in the old and new spans (a withdrawn week only keeps its key), and
    for a phase the sessions in either span from today on. Nothing is stored for the mark (the brief
    derives it)."""
    moved: list[tuple[_Prepared, list[tuple[date, date]]]] = []
    for p in prepared:
        if p.before is None or p.state != "updated" or p.item.kind not in ("goal", "phase"):
            continue
        before, after = _span(p.before, p.item.kind), _span(canonical(p.item), p.item.kind)
        if before != after:
            moved.append((p, [span for span in (before, after) if span is not None]))
    if not moved:
        return []
    weeks = [(week_id, *week_span(week_key)) for week_key, week_id in session.execute(
        select(PlanItem.week_key, PlanItem.id).where(PlanItem.week_key.is_not(None), PlanItem.is_open.is_(True))
        .order_by(PlanItem.week_key)).all()]
    sessions = _sessions_from(session, today) if any(p.item.kind == "phase" for p, _ in moved) else {}
    out: list[Dependant] = []
    for p, spans in moved:
        out += [Dependant(parent=p.item_id, kind="week", id=week_id) for week_id, monday, sunday in weeks
                if any(monday <= end and start <= sunday for start, end in spans)]
        if p.item.kind == "phase":
            out += [Dependant(parent=p.item_id, kind="session", id=session_id, on=day)
                    for session_id, day in sessions.items() if any(start <= day <= end for start, end in spans)]
    return out


def _sessions_from(session: Session, today: date) -> dict[str, date]:
    """The stored sessions dated from ``today`` on, by id, each with its day, read from today's week on.

    ``day`` is free text in storage, so a row no date can be read from is left out with a warning:
    it can name no span, and one such row must never refuse the athlete's edit of a phase."""
    rows = session.execute(select(PlanSession.id, PlanSession.iso_week, PlanSession.day).where(
        PlanSession.iso_week >= iso_week_of(today), PlanSession.day.is_not(None)).order_by(PlanSession.id)).all()
    out: dict[str, date] = {}
    for row in rows:
        try:
            day = session_date(row.iso_week, row.day)
        except ValueError:
            logger.warning("plan_items.session_day_unreadable", session_id=row.id)
            continue
        if day >= today:
            out[row.id] = day
    return out


def _anchors_shown(session: Session, print_measure: MeasurePrint, today: date) -> list[checks.AnchorShown]:
    """Every anchor the selection pipeline has a value for today, as displayed: what
    ``RESTATES_THRESHOLD`` compares a text's numbers with."""
    out: list[checks.AnchorShown] = []
    for anchor in get_args(AnchorName):
        shown = print_measure(session, ThresholdMeasure(measure="threshold", anchor=anchor), on=today)
        data = shown.model_dump()
        if data["available"] and data["display_value"] and data["display_unit"]:
            out.append(checks.AnchorShown(anchor=anchor, display_value=data["display_value"],
                                          display_unit=data["display_unit"]))
    return out


def _open_texts(session: Session, skip: set[str]) -> dict[str, str]:
    """``{text: item id}`` over the athlete's stored open items, but those in ``skip``."""
    out: dict[str, str] = {}
    for row in session.execute(select(PlanItem).where(PlanItem.is_open.is_(True)).order_by(PlanItem.id)).scalars():
        if row.id in skip:
            continue
        try:
            stored = parse_item({**row.content, "id": row.id, "kind": row.kind, "status": row.status})
        except ValidationError:
            continue
        for _path, text in item_texts(stored):
            out.setdefault(text.strip(), row.id)
    return out


def _warnings(session: Session, written: Sequence[_Prepared], print_measure: MeasurePrint,
              today: date) -> list[ItemWarning]:
    if not written:
        return []
    texts = [text for p in written for _path, text in item_texts(p.item)]
    anchors = _anchors_shown(session, print_measure, today) if any(
        ch.isdigit() for text in texts for ch in text) else []
    others = _open_texts(session, {p.item_id for p in written})
    for p in written:
        if p.item.status in OPEN_STATUSES[p.item.kind]:
            for _path, text in item_texts(p.item):
                others.setdefault(text.strip(), p.item_id)
    out: list[ItemWarning] = []
    for p in written:
        item = p.item.model_copy(update={"id": p.item_id})
        found = (checks.restates_threshold(item, anchors) + checks.interval_patterns(item)
                 + checks.duplicate_texts(item, others) + checks.schedule_in_a_restriction(item, p.before))
        out += [w.model_copy(update={"index": p.index, "id": p.item_id}) for w in found]
    return out


class _Ahead(NamedTuple):
    """The stamps read before the lock: the athlete's data version and day they read at, and the values
    they computed that hold no row (``traen.memo.carry_out``)."""

    mark: int
    today: date
    values: dict


def _data_mark(session: Session) -> int:
    """The athlete's data version (``traen.pages.cache``): the commit of any write to a table a page reads
    moves it, so two equal reads mean that no such write committed between them."""
    version = select(AthleteDataVersion.version).where(AthleteDataVersion.athlete_id == ATHLETE_ID_DEFAULT)
    return session.execute(select(func.coalesce(version.scalar_subquery(), 0))).scalar_one()


def _stamps_ahead(engine: Engine, prepared: Sequence[_Prepared], confirm: Sequence[str],
                  stamp_measures: MeasureStamp) -> _Ahead | None:
    """The call's stamps computed before the lock, in a session and memo of their own, for the values they
    carry: a review's numbers over a long phase take up to seconds each, which the lock held (50 reviews of
    a two-year phase held it for minutes). None when one raised: the write meets it under the lock as before."""
    try:
        with analytics_memo(), session_scope(engine) as s:
            mark, today = _data_mark(s), athlete_today()  # the mark first: what follows is at least as new
            items = [p.item for p in prepared] + [parsed_row(row) for row in s.execute(
                select(PlanItem).where(PlanItem.id.in_(confirm))).scalars()]
            source = StoredItems(s)
            for item in items:
                stamp_measures(s, item, today=today, items=source)
            return _Ahead(mark, today, carry_out())
    except Exception as exc:  # noqa: BLE001 - a head start only; the type, never a message that may quote content
        logger.warning("item_stamps_ahead_failed", error_type=type(exc).__name__)
        return None


def put_items(
    engine: Engine,
    items: Sequence[ItemPut],
    *,
    reason: str,
    author: str,
    stamp_measures: MeasureStamp,
    print_measure: MeasurePrint,
    confirm: Sequence[str] = (),
    expected_stamp: int | None = None,
    expected_inputs: int | None = None,
) -> ItemsResult:
    """Write one call's items: each created (``base_revision`` ``new``, no ``id``) or replaced whole
    (its ``id`` and the token the store's full read returned), every check in the module docstring
    passed first, all or nothing.

    ``confirm`` names items to stamp with a revision of unchanged content and this call's reason
    (a dependant re-confirmed after its parent moved). ``expected_stamp`` and ``expected_inputs``
    are the brief token's marks, which the adapter has verified for signature, age and athlete; they
    are compared here, after the lock, with the athlete's revision count and then their input mark;
    a moved input mark is answered with ``InputMoved``: as many of the latest inputs as it moved by
    and both marks as read here, for the adapter to sign a fresh token from
    (``traen.app.tools.plan_gate.input_moved``). Every tool caller passes the two
    (``traen.app.tools.plan_store.put_plan_items``); None, which skips a comparison, is for the test
    seeds and the core's own tests only. ``author`` is the calling surface
    (``write_author()`` in the adapter); ``stamp_measures`` and ``print_measure`` are injected (the
    module docstring). Returns per item what was done and the stamp stored, the dependants of a
    moved parent, the warnings, and the revision count after the write.

    ``engine`` is an adapter-owned engine (never built or disposed here); the athlete is the one the
    caller's context scopes (row-level security). Under the caller's memo (the adapter's), the stamps are
    read once before the lock as well, and what they carry serves under it (:func:`_stamps_ahead`)."""
    check_reason(reason)
    if not items and not confirm:
        raise refuse(Fault(code="FORMAT", message="the call names no item and confirms none"))
    if len(items) > ITEMS_MAX:
        raise refuse(Fault(code="FORMAT", message=f"the call holds {len(items)} items, over the cap of {ITEMS_MAX}"))
    if len(confirm) > CONFIRM_MAX:
        raise refuse(Fault(code="FORMAT", message=f"confirm names {len(confirm)} ids, over the cap of {CONFIRM_MAX}"))
    if not all(storable(item_id) for item_id in confirm):
        raise refuse(Fault(code="FORMAT", message=f"confirm holds {CANNOT_BE_STORED}"))
    prepared = [_prepare(index, put) for index, put in enumerate(items)]
    ids = [p.item_id for p in prepared if p.item_id is not None]
    repeated = sorted({item_id for item_id in ids if ids.count(item_id) > 1})
    if repeated:
        raise refuse(Fault(code="FORMAT", message=f"{', '.join(repeated)} appears more than once in the call"))
    # Every week item of the call, created or moved, so a clash inside the call is never answered as a stored
    # week's (after_call_fault's STALE_ITEM names a committed holder only).
    weeks = [p.item.week for p in prepared if p.item.kind == "week"]
    twice = sorted({week for week in weeks if weeks.count(week) > 1})
    if twice:
        raise refuse(Fault(code="FORMAT", message=(
            f"two week items for {', '.join(twice)} in one call; one week item per ISO week")))
    judged = [p.item.session for p in prepared if p.item.kind == "assessment" and p.item.status == "written"]
    twice = sorted({ref for ref in judged if judged.count(ref) > 1})
    if twice:
        raise refuse(Fault(code="FORMAT", message=(
            f"two assessments of {', '.join(twice)} in one call; one per session")))
    if sum(_holds_time(p.item) for p in prepared) > 1:
        raise refuse(Fault(code="FORMAT", message="two schedule items of schedule_type time in one call; one stands"))
    if sum(_is_page(p.item) for p in prepared) > 1:
        raise refuse(Fault(code="FORMAT", message="two open notes with card in one call; the coach has one page"))

    ahead = _stamps_ahead(engine, prepared, confirm, stamp_measures) if memo_active() else None
    with session_scope(engine) as s:
        lock_items(s)
        today = athlete_today()
        # What the stamps read ahead serves under the lock only while no write a page reads has committed since
        # (the mark, read here): it is then the data as it stood at a moment this write held the lock. The
        # item store a stamp reads (a review's span, the verdicts due in it) is read again, under the lock.
        if ahead is not None and (ahead.today, ahead.mark) == (today, _data_mark(s)):
            carry_in(ahead.values)
        if expected_stamp is not None:
            current = revision_count(s)
            if current != expected_stamp:
                raise refuse(Fault(code="STALE_BRIEF", message=(
                    f"the plan's items changed since the brief was built ({expected_stamp} item revisions "
                    f"then, {current} now)")))
        if expected_inputs is not None:
            inputs = input_mark(s)
            if inputs != expected_inputs:
                # The adapter answers it with the input and a fresh token (plan_gate.input_moved).
                raise InputMoved(revision_count(s), inputs, input_news(s, inputs - expected_inputs))
        rows = {row.id: row for row in s.execute(select(PlanItem).where(PlanItem.id.in_(ids))).scalars()} if ids else {}
        updating = set(ids)

        # ── each item against what is stored ──
        stored_by_kind: dict[str, dict[str, str]] = {}
        created_keys: dict[tuple[str, str], str] = {}
        for p in prepared:
            item = p.item
            if item.id is None:
                if p.base != NEW:
                    raise refuse(Fault(code="FORMAT", message=(
                        "a create carries no id and base_revision new; an update carries the item's id and "
                        "the base_revision plan_items returned")), index=p.index)
                if item.kind not in stored_by_kind:
                    stored_by_kind[item.kind] = {
                        _canonical_key(stored_content(row)): row.id
                        for row in s.execute(
                            select(PlanItem).where(PlanItem.kind == item.kind).order_by(PlanItem.id)).scalars()
                        if row.id not in updating  # matched against what is stored, not what this call replaces
                    }
                key = _canonical_key(canonical(item))
                match = stored_by_kind[item.kind].get(key) or created_keys.get((item.kind, key))
                if match is not None:
                    p.item_id, p.state = match, "existing"
                    continue
                p.item_id, p.state = new_item_id(), "created"
                created_keys[(item.kind, key)] = p.item_id
            else:
                row = rows.get(item.id)
                if row is None:
                    raise refuse(Fault(code="UNKNOWN_ID", message=f"{item.id} names no item of this plan"),
                                 index=p.index, item_id=item.id)
                stale = stale_reason(clip(p.base), item_token(item.id, row.revision), what=f"item {item.id}",
                                     reread=f'plan_items(ids=["{item.id}"])')
                if stale:
                    raise PlanItemsRefused("STALE_ITEM", f"item {p.index} ({item.id}): {stale} Nothing was written.")
                if row.kind != item.kind:
                    raise refuse(Fault(code="FORMAT", message=f"an item's kind is fixed: {item.id} is a {row.kind}"),
                                 index=p.index, item_id=item.id)
                p.before = stored_content(row)
                after = canonical(item)
                if p.before.get("after_the_fact") != after.get("after_the_fact"):
                    raise refuse(Fault(code="FORMAT", message=(
                        "after_the_fact is set when an item is created and never changes")),
                                 index=p.index, item_id=item.id)
                p.state = "unchanged" if p.before == after else "updated"

        writing = [p for p in prepared if p.state in ("created", "updated")]
        for p in writing:
            unknown = checks.refs_exist(s, p.item)
            if unknown:
                raise refuse(Fault(code="UNKNOWN_ID", message=(
                    f"{', '.join(unknown)} {'names' if len(unknown) == 1 else 'name'} nothing of this plan")),
                             index=p.index, item_id=p.item.id)
            fault = (checks.episode_fact(s, p.item) or checks.goal_fact(s, p.item)
                     or checks.reached_by_today(p.item, today=today)
                     or checks.born_before_today(p.item, today=today)
                     or checks.schedule_elsewhere(p.item, p.before))
            if fault is None and p.before is not None:
                after = canonical(p.item)
                fault = (checks.sealed(p.before, after, kind=p.item.kind)
                         or checks.closing_dated(p.before, after, kind=p.item.kind)
                         or checks.verdict_rewritten(p.before, after, kind=p.item.kind))
            if fault is None and not frozen.corrects_undone_week(p.before, canonical(p.item), kind=p.item.kind):
                message = frozen.refusal(p.before, canonical(p.item), kind=p.item.kind, today=today)
                fault = Fault(code="FROZEN_PAST", message=message) if message else None
            if fault is None and p.before is None and p.item.after_the_fact:
                message = frozen.after_the_fact_refusal(canonical(p.item), kind=p.item.kind, today=today)
                fault = Fault(code="FORMAT", message=message) if message else None
            if fault is not None:
                raise refuse(fault, index=p.index, item_id=p.item.id)

        # ── over the state after the whole call ──
        found = after_call_fault(s, [Placed(index=p.index, item_id=p.item_id, item=p.item) for p in writing])
        if found is not None:
            fault, where = found
            raise refuse(fault, index=where.index, item_id=where.item.id)

        # ── the call: confirm, reason ──
        confirmed = list(dict.fromkeys(confirm))
        confirm_rows = {row.id: row for row in s.execute(
            select(PlanItem).where(PlanItem.id.in_(confirmed))).scalars()} if confirmed else {}
        unknown = sorted(set(confirmed) - confirm_rows.keys())
        if unknown:
            raise refuse(Fault(code="UNKNOWN_ID", message=(
                f"confirm names {', '.join(shown_id(i) for i in unknown)}, no item of this plan")))
        links = reason_links(s, reason)

        dependants = _dependants(s, prepared, today)
        warnings = _warnings(s, writing, print_measure, today)
        confirming = [item_id for item_id in confirmed if item_id not in {p.item_id for p in writing}]
        landings = [Landing(item_id=p.item_id, item=p.item, exists=p.state == "updated", index=p.index)
                    for p in writing]
        landings += [Landing(item_id=item_id, exists=True, item=parsed_row(confirm_rows[item_id]))
                     for item_id in confirming]
        write_id: str | None = None
        stamped: dict[str, tuple[int, dict | None]] = {}
        if landings:
            write_id, stamped = land(s, landings, author=author, reason=reason, links=links,
                                     stamp_measures=stamp_measures, today=today)
        revisions = dict(s.execute(select(PlanItem.id, PlanItem.revision).where(
            PlanItem.id.in_([p.item_id for p in prepared]))).all()) if prepared else {}
        outcomes = [
            ItemOutcome(index=p.index, id=p.item_id, kind=p.item.kind, status=p.state,
                        base_revision=item_token(p.item_id, revisions[p.item_id]),
                        measures=stamped.get(p.item_id, (0, None))[1] if p.state in ("created", "updated") else None)
            for p in prepared
        ]
        return ItemsResult(write_id=write_id, items=outcomes, confirmed=confirming, dependants=dependants,
                           warnings=warnings, stamp=revision_count(s))

