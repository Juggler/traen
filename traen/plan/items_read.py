"""The item store's reads: counts by status, the items the measure printers need, the weeks and phases
Today and the Calendar show, what the Plan page and Memory show (the items, their stamps and recent
revisions, and the Plan tab's flag), each item's token and the athlete's revision count, the athlete's own week
(:func:`own_week`, :func:`closed_sports`, :func:`days_without_time`), and the days a recorded illness covers
(:func:`illness_spans`, :func:`ill_days`, :func:`illness_window`).

Every read runs as the athlete the session is scoped to (row-level security); nothing here filters
by athlete. The tool that issues item tokens is ``plan_items`` (``traen/app/tools/plan_store.py``);
its token is :func:`item_token_for`'s.

The store is fenced from the read-only role (``traen.db.readonly_grants.FENCED_TABLES``): a reader
that also runs there (an operator's ``traen tool`` read, ``db export-snapshot``) asks
:func:`items_readable` first, since a refused query aborts the whole Postgres transaction.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import and_, exists, func, or_, select, tuple_
from sqlalchemy.orm import Session

from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.memo import memoized, tenant_key
from traen.plan.my_week import OwnWeek, closed_on, in_order, without_time
from traen.plan.own_changes import ItemVersion
from traen.plan.revision import NEW, item_token
from traen.schemas.plan_items import (
    NOT_STATED,
    AssessmentFormat,
    DueVerdict,
    EpisodeFormat,
    FactFormat,
    FactWindow,
    GoalFormat,
    ItemFormat,
    PhaseFormat,
    ReviewFormat,
    RuleFormat,
    ScheduleFormat,
    WeekFormat,
    parse_item,
)
from traen.timezone import athlete_day


def item_token_for(session: Session, item_id: str) -> str:
    """The item's current token (``i:<id>@<revision>``), or ``new`` when this athlete has no such
    item: what a write's ``base_revision`` is compared against."""
    revision = session.execute(select(PlanItem.revision).where(PlanItem.id == item_id)).scalar_one_or_none()
    return NEW if revision is None else item_token(item_id, revision)


def revision_count(session: Session) -> int:
    """The athlete's count of item revisions: the brief token's ``stamp``. The table is append-only
    (the app role holds no UPDATE or DELETE on it), so the count only grows, and any item write moves
    it."""
    return session.execute(select(func.count()).select_from(PlanItemRevision)).scalar_one()


class ItemRevisionLine(BaseModel):
    """One revision of one item as ``plan_history`` lists it: never its content."""

    model_config = ConfigDict(frozen=True)

    revision: int
    status: str
    author: str
    reason: str
    #: UTC, with its offset, as a session revision's.
    ts: str
    write_id: str


class ItemHistory(BaseModel):
    """One item's revisions, oldest first."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    kind: str
    revisions: list[ItemRevisionLine]


def item_history(session: Session, item_id: str) -> ItemHistory | None:
    """Every revision of one item, oldest first, or None when this athlete has no such item."""
    kind = session.execute(select(PlanItem.kind).where(PlanItem.id == item_id)).scalar_one_or_none()
    if kind is None:
        return None
    rows = session.execute(
        select(PlanItemRevision.revision, PlanItemRevision.content["status"].astext, PlanItemRevision.author,
               PlanItemRevision.reason, PlanItemRevision.ts, PlanItemRevision.write_id)
        .where(PlanItemRevision.item_id == item_id).order_by(PlanItemRevision.revision)
    ).all()
    return ItemHistory(item_id=item_id, kind=kind, revisions=[
        ItemRevisionLine(revision=revision, status=status or "", author=author, reason=reason,
                         ts=ts.replace(tzinfo=dt.UTC).isoformat(), write_id=write_id)
        for revision, status, author, reason, ts, write_id in rows
    ])


def week_item_id(session: Session, iso_week: str) -> str | None:
    """The week item of ``iso_week`` (one per week, a withdrawn one keeps its key), or None."""
    return session.execute(select(PlanItem.id).where(PlanItem.week_key == iso_week)).scalar_one_or_none()


def status_counts(session: Session) -> dict[str, dict[str, int]]:
    """``{kind: {status: count}}`` over the athlete's items, every status included.

    The read for the athlete (his own Claude, or his command-line read), never for the operator:
    a status says what an item is about, so the read-only role's counts view
    (``plan_item_counts``) carries none (WORKLOG D134)."""
    out: dict[str, dict[str, int]] = {}
    rows = session.execute(
        select(PlanItem.kind, PlanItem.status, func.count()).group_by(PlanItem.kind, PlanItem.status)
    )
    for kind, status, count in rows:
        out.setdefault(kind, {})[status] = count
    return {kind: dict(sorted(by_status.items())) for kind, by_status in sorted(out.items())}


def _format(row: PlanItem) -> ItemFormat:
    return parse_item({**row.content, "id": row.id, "kind": row.kind, "status": row.status})


def _parsed(rows) -> list[ItemFormat]:
    """The rows that still parse as their kind's format; a row that no longer does is passed over,
    never raised, since the screens that read these open the app."""
    out: list[ItemFormat] = []
    for row in rows:
        try:
            out.append(_format(row))
        except (ValidationError, TypeError):
            continue
    return out


def set_weeks(session: Session, iso_weeks: list[str] | None = None) -> dict[str, WeekFormat]:
    """The ``week`` items of ``iso_weeks`` (None: of every week) that are ``set`` (a withdrawn one says
    nothing about its week), by ISO week: what Today and the Calendar show as a week's role, intent
    and hours. The Calendar reads every one in one statement, its navigation index and its roles;
    Today reads every one only to tell an athlete with no stored week whether any plan exists. An
    item whose content no longer parses is absent from every one of these answers alike."""
    if iso_weeks is not None and not iso_weeks:
        return {}
    query = select(PlanItem).where(PlanItem.kind == "week", PlanItem.status == "set")
    if iso_weeks is not None:
        query = query.where(PlanItem.week_key.in_(sorted(set(iso_weeks))))
    rows = session.execute(query).scalars()
    return {item.week: item for item in _parsed(rows) if isinstance(item, WeekFormat)}


def set_phases(session: Session) -> list[PhaseFormat]:
    """The ``set`` phases, earliest start first: the span a week's role sits in."""
    rows = session.execute(select(PlanItem).where(PlanItem.kind == "phase", PlanItem.status == "set")).scalars()
    return sorted((p for p in _parsed(rows) if isinstance(p, PhaseFormat)), key=lambda p: (p.starts_on, p.id or ""))


def phase_holding(phases: Iterable[PhaseFormat], day: dt.date) -> PhaseFormat | None:
    """The phase of ``phases`` whose ``starts_on`` … ``ends_on`` holds ``day``: the current phase the brief
    prints, the dose names and the brief's weeks run to. Of two that overlap, the earlier start, then the id,
    in whatever order they are given."""
    holding = [p for p in phases if p.starts_on <= day <= p.ends_on]
    return min(holding, key=lambda p: (p.starts_on, p.id or ""), default=None)


def open_goals(session: Session) -> list[GoalFormat]:
    """The open goals (planned, whatever their day), the events by day (``on``), then the ongoing ones by the
    day they are next judged (``review_on``), then by id: the session write's answer names the next one and
    the next A goal (``traen.coach.dose``)."""
    rows = session.execute(select(PlanItem).where(PlanItem.kind == "goal", PlanItem.is_open.is_(True))).scalars()
    return sorted((g for g in _parsed(rows) if isinstance(g, GoalFormat)), key=goal_order)


def goal_order(goal: GoalFormat) -> tuple[bool, dt.date, str]:
    """Where an open goal stands among the others: the events by day, then the ongoing ones by review."""
    return goal.ongoing, (goal.review_on if goal.ongoing else goal.on) or dt.date.max, goal.id or ""


def goal_stamps(session: Session, goal_ids: list[str]) -> dict[str, list[dict]]:
    """Every measures stamp of each of ``goal_ids``, oldest first: what a goal's measures stood at when it began
    (``traen.plan.goal_progress.began``) and at each write since."""
    if not goal_ids:
        return {}
    out: dict[str, list[dict]] = {}
    for item_id, stamp in session.execute(
        select(PlanItemRevision.item_id, PlanItemRevision.measures)
        .where(PlanItemRevision.item_id.in_(sorted(set(goal_ids))), PlanItemRevision.measures.is_not(None))
        .order_by(PlanItemRevision.item_id, PlanItemRevision.revision)):
        if isinstance(stamp, dict):
            out.setdefault(item_id, []).append(stamp)
    return out


def item_versions(session: Session, item_ids: Iterable[str]) -> dict[str, list[ItemVersion]]:
    """Every revision of each of ``item_ids``, the newest first: who last changed what is the athlete's own in it and
    what it was (``traen.plan.own_changes``), and what a goal's measures stood at (:func:`goal_stamps`)."""
    ids = sorted(set(item_ids))
    if not ids:
        return {}
    out: dict[str, list[ItemVersion]] = {}
    for item_id, revision, author, ts, content, measures in session.execute(
        select(PlanItemRevision.item_id, PlanItemRevision.revision, PlanItemRevision.author, PlanItemRevision.ts,
               PlanItemRevision.content, PlanItemRevision.measures)
        .where(PlanItemRevision.item_id.in_(ids))
        .order_by(PlanItemRevision.item_id, PlanItemRevision.revision.desc())):
        out.setdefault(item_id, []).append(
            ItemVersion(revision, author, ts, _object(content) or {}, _object(measures)))
    return out


def reviews_between(session: Session, start: dt.date, end: dt.date) -> list[ReviewFormat]:
    """The written reviews whose day (``on``) lies in ``start`` … ``end``, oldest first: the session
    write's answer counts their deviations by cause (``traen.coach.dose``). The day is filtered in SQL
    on the content's ISO text, as :meth:`StoredItems.due_between` filters; a row that no longer parses
    is passed over."""
    on = PlanItem.content["on"].astext
    rows = session.execute(select(PlanItem).where(
        PlanItem.kind == "review", PlanItem.status == "written", on >= start.isoformat(), on <= end.isoformat(),
    )).scalars()
    return sorted((r for r in _parsed(rows) if isinstance(r, ReviewFormat) and start <= r.on <= end),
                  key=lambda r: (r.on, r.id or ""))


def assessment_holders(session: Session, session_ids: Iterable[str]) -> dict[str, str]:
    """``{planned session's id: the id of its written assessment}`` for those of ``session_ids`` that have one:
    the item write keeps it to one per session (``traen.coach.items.write.after_call_fault``)."""
    ids = sorted(set(session_ids))
    if not ids:
        return {}
    judged = PlanItem.content["session"].astext
    return {session_id: item_id for session_id, item_id in session.execute(select(judged, PlanItem.id).where(
        PlanItem.kind == "assessment", PlanItem.status == "written", judged.in_(ids)))}


def time_holder(session: Session) -> str | None:
    """The id of the standing ``schedule`` item that holds the athlete's time per day, or None: the item write keeps
    it to one (``traen.coach.items.write.after_call_fault``)."""
    return session.execute(select(PlanItem.id).where(
        PlanItem.kind == "schedule", PlanItem.status == "standing",
        PlanItem.content["schedule_type"].astext == "time").order_by(PlanItem.id)).scalars().first()


def coach_page(session: Session) -> ItemRow | None:
    """The coach's page about the athlete: the open ``note`` marked ``card``, or None. The item write keeps it to one
    (``traen.coach.items.write.after_call_fault``); the athlete card shows it (``traen.chat.card``)."""
    rows = session.scalars(select(PlanItem).where(
        PlanItem.kind == "note", PlanItem.status == "open", PlanItem.content["card"].astext == "true")
        .order_by(PlanItem.id))
    return next((row for row in _page_items(rows).rows if row.item.card), None)


class StoredAssessment(BaseModel):
    """A session's written assessment as stored: its content, when it was last written or confirmed (naive UTC),
    and what its stamp kept of the session then (``traen.analytics.plan_measures.AssessedSession``)."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    item: AssessmentFormat
    written_at: dt.datetime
    judged: dict


def assessments_of(session: Session, session_ids: Iterable[str]) -> dict[str, StoredAssessment]:
    """The written assessment of each of ``session_ids`` that has one, by the session it judges (``session``),
    each with its latest revision's time and stamp. A row that no longer parses is passed over."""
    holders = assessment_holders(session, session_ids)
    if not holders:
        return {}
    rows = session.execute(
        select(PlanItem, PlanItemRevision.ts, PlanItemRevision.measures)
        .join(PlanItemRevision, and_(PlanItemRevision.item_id == PlanItem.id,
                                     PlanItemRevision.revision == PlanItem.revision))
        .where(PlanItem.id.in_(sorted(holders.values())))).all()
    out: dict[str, StoredAssessment] = {}
    for row, ts, measures in rows:
        for item in _parsed([row]):
            out[item.session] = StoredAssessment(item=item, written_at=ts,
                                                 judged=(_object(measures) or {}).get("assessment") or {})
    return out


class StoredItems:
    """The store as the measure printers read it (``traen.analytics.plan_measures.ItemSource``):
    handed to the stamp by the item write and to the printers by the brief, over the caller's
    session, so a write sees its own uncommitted items. ``skipped`` counts the stored rows a read
    passed over because their content no longer parses as their kind's format."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self.skipped = 0

    def item(self, item_id: str) -> ItemFormat | None:
        """One item's current content, or None when this athlete has no such item or it no longer
        parses (a retired kind's included; counted in ``skipped``)."""
        row = self._session.execute(select(PlanItem).where(PlanItem.id == item_id)).scalar_one_or_none()
        if row is None:
            return None
        try:
            return _format(row)
        except (ValidationError, TypeError):
            self.skipped += 1
            return None

    def unreviewed_from(self, goal_id: str, *, before: dt.date) -> dt.date | None:
        """The first day no review of ``goal_id`` has looked at, as a review dated ``before`` finds it: the day
        after the last written one, else the day the goal was set; None when this athlete has no such item."""
        on = PlanItem.content["on"].astext
        last = self._session.execute(select(func.max(on)).where(
            PlanItem.kind == "review", PlanItem.status == "written", PlanItem.content["about"].astext == goal_id,
            on < before.isoformat())).scalar_one_or_none()
        if last is not None:
            return dt.date.fromisoformat(last) + dt.timedelta(days=1)
        created = self._session.execute(select(PlanItem.created_at).where(PlanItem.id == goal_id)).scalar_one_or_none()
        return athlete_day(created) if created is not None else None

    def due_between(self, start: dt.date, end: dt.date) -> list[DueVerdict]:
        """The hypotheses whose ``check_on``, when a date, lies in ``start`` … ``end``, whatever their
        status: the ``due_on`` column is cleared when an item closes, so it cannot answer for a
        verdict already given. The day is filtered in SQL on the content's ISO text (``not stated``
        sorts outside any span of dates); a row whose content does not parse is skipped and counted
        in ``skipped``, never raised. Oldest first, then by id."""
        check_on = PlanItem.content["check_on"].astext
        rows = self._session.execute(select(PlanItem).where(
            PlanItem.kind == "hypothesis", check_on >= start.isoformat(), check_on <= end.isoformat(),
        )).scalars()
        out: list[DueVerdict] = []
        for row in rows:
            try:
                item = _format(row)
            except ValidationError:
                self.skipped += 1
                continue
            due = item.check_on
            if isinstance(due, dt.date) and start <= due <= end:
                out.append(DueVerdict(id=row.id, kind=item.kind, status=item.status, due=due))
        return sorted(out, key=lambda v: (v.due, v.id))


#: The kinds whose presence shows the Plan tab: the plan above the sessions (P3-SPEC, decision 1).
PLAN_TAB_KINDS = ("goal", "phase", "week", "rule")


def has_plan_items(session: Session) -> bool:
    """Whether the athlete holds any item of a kind in :data:`PLAN_TAB_KINDS`, in any status: what
    shows the dashboard's Plan tab (``TodayPayload.has_plan``, the Plan page's own flag). One
    ``EXISTS``; the content is not read."""
    return bool(session.execute(
        select(exists().where(PlanItem.kind.in_(PLAN_TAB_KINDS)))
    ).scalar())


class ItemRow(BaseModel):
    """One stored item as the Plan page reads it: its derived columns and its parsed content."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    id: str
    kind: str
    status: str
    is_open: bool
    due_on: dt.date | None
    revision: int
    created_at: dt.datetime
    #: When it was last written (naive UTC, as ``created_at``).
    written_at: dt.datetime
    item: ItemFormat


class PageItems(BaseModel):
    """The items read (:func:`items_of_kinds`), and the kind and status of each stored row among them that no
    longer parses as its kind's format (passed over, never raised)."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    rows: list[ItemRow]
    unreadable: list[tuple[str, str]]


class OwnItems(PageItems):
    """What the athlete changes on their Profile: their goals, the entries of their week and those of their profile,
    those that stand and those they can bring back. And the closures of the standing facts stored before that week held
    them: no new one is written (``traen.coach.items.checks.wrong_kind``)."""

    windows: list[FactWindow]


def own_items(session: Session) -> OwnItems:
    """The athlete's :class:`OwnItems`, by id: one statement for every part of a page that asks (``traen.memo``)."""
    def read() -> OwnItems:
        theirs = and_(PlanItem.kind.in_(("goal", "schedule", "profile")),
                      PlanItem.status.in_(("dropped", "ended", "planned", "standing")))
        closing = and_(PlanItem.kind == "fact", PlanItem.status == "standing",
                       func.jsonb_typeof(PlanItem.content["window"]) == "object")
        rows = session.scalars(select(PlanItem).where(or_(theirs, closing)).order_by(PlanItem.id)).all()
        facts = [f for f in _parsed(row for row in rows if row.kind == "fact") if isinstance(f, FactFormat)]
        items = _page_items(row for row in rows if row.kind != "fact")
        return OwnItems(rows=items.rows, unreadable=items.unreadable, windows=[f.window for f in facts if f.window])

    return memoized(("own_items", tenant_key()), read)


def items_of_kinds(session: Session, kinds: tuple[str, ...], *, statuses: tuple[str, ...] | None = None) -> PageItems:
    """The items of ``kinds``, by id, of every status or of ``statuses`` alone: the Plan page's one read
    of the store's content. A kind left out is never read, so its text cannot reach a page."""
    wanted = select(PlanItem).where(PlanItem.kind.in_(kinds)).order_by(PlanItem.id)
    if statuses is not None:
        wanted = wanted.where(PlanItem.status.in_(statuses))
    return _page_items(session.scalars(wanted))


def _page_items(found: Iterable[PlanItem]) -> PageItems:
    rows: list[ItemRow] = []
    unreadable: list[tuple[str, str]] = []
    for row in found:
        try:
            item = _format(row)
        except (ValidationError, TypeError):
            unreadable.append((row.kind, row.status))
            continue
        rows.append(ItemRow(id=row.id, kind=row.kind, status=row.status, is_open=row.is_open,
                            due_on=row.due_on, revision=row.revision, created_at=row.created_at,
                            written_at=row.updated_at, item=item))
    return PageItems(rows=rows, unreadable=unreadable)


class StoredItem(BaseModel):
    """One stored item as Memory reads it: its derived columns, its content as stored (never parsed, so a
    retired kind's row and one whose content no format takes any more are read like the rest) and the
    revision that made it so."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: str
    status: str
    is_open: bool
    revision: int
    content: dict
    author: str | None
    reason: str | None
    ts: dt.datetime | None


def every_item(session: Session) -> list[StoredItem]:
    """Every item the athlete's store holds, whatever its kind and status, by id, each with its latest
    revision's author, reason and time: one statement, for the screen that leaves nothing out
    (``traen.app.memory``)."""
    rows = session.execute(
        select(PlanItem, PlanItemRevision.author, PlanItemRevision.reason, PlanItemRevision.ts)
        .outerjoin(PlanItemRevision, and_(PlanItemRevision.item_id == PlanItem.id,
                                          PlanItemRevision.revision == PlanItem.revision))
        .order_by(PlanItem.id)).all()
    return [StoredItem(id=item.id, kind=item.kind, status=item.status, is_open=item.is_open, revision=item.revision,
                       content=_object(item.content) or {}, author=author, reason=reason, ts=ts)
            for item, author, reason, ts in rows]


def cited_items(session: Session, ids: list[str], shown: tuple[str, ...]) -> dict[str, tuple[str, dict]]:
    """Each of ``ids``' kind, with its content for a kind in ``shown`` and an empty one otherwise: what
    a page names an item its reasons cite by (``pages.dashboard.cited``). A hidden kind's content is
    never read, so its text cannot reach a page."""
    if not ids:
        return {}
    kinds = dict(session.execute(select(PlanItem.id, PlanItem.kind).where(PlanItem.id.in_(sorted(ids)))).all())
    readable = sorted(i for i, kind in kinds.items() if kind in shown)
    content = dict(session.execute(
        select(PlanItem.id, PlanItem.content).where(PlanItem.id.in_(readable))).all()) if readable else {}
    return {i: (kind, _object(content.get(i)) or {}) for i, kind in kinds.items()}


class EpisodeDue(BaseModel):
    """An episode as the Plan page's due list reads it: its type and its derived due day, never
    its text (the site, the onset, the current state are the Profile's)."""

    model_config = ConfigDict(frozen=True)

    id: str
    is_open: bool
    due_on: dt.date | None
    episode_type: str | None


def episode_dues(session: Session) -> list[EpisodeDue]:
    """Every episode's id, open state, due day (``plan_items.due_on``) and type, by id: one statement
    that selects those columns and the content's ``episode_type`` alone."""
    rows = session.execute(
        select(PlanItem.id, PlanItem.is_open, PlanItem.due_on, PlanItem.content["episode_type"].astext)
        .where(PlanItem.kind == "episode").order_by(PlanItem.id)).all()
    return [EpisodeDue(id=i, is_open=o, due_on=d, episode_type=t) for i, o, d, t in rows]


class DueItem(BaseModel):
    """An open item whose day a coach set has come: its columns, never its text."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: str
    due_on: dt.date
    updated_at: dt.datetime


def due_items(session: Session, kinds: tuple[str, ...], *, first: dt.date, last: dt.date) -> list[DueItem]:
    """The open items of ``kinds`` whose due day lies in ``first`` … ``last``, by day then id: columns alone."""
    rows = session.execute(
        select(PlanItem.id, PlanItem.kind, PlanItem.due_on, PlanItem.updated_at)
        .where(PlanItem.kind.in_(kinds), PlanItem.is_open.is_(True), PlanItem.due_on.between(first, last))
        .order_by(PlanItem.due_on, PlanItem.id)).all()
    return [DueItem(id=i, kind=k, due_on=d, updated_at=u) for i, k, d, u in rows]


def latest_stamps(session: Session, item_ids: list[str]) -> dict[str, dict]:
    """Each of ``item_ids``' latest measures stamp (``plan_item_revisions.measures``), by item id:
    what its measures stood at when it was last written with one."""
    if not item_ids:
        return {}
    rows = session.execute(
        select(PlanItemRevision.item_id, PlanItemRevision.measures)
        .where(PlanItemRevision.item_id.in_(sorted(set(item_ids))), PlanItemRevision.measures.is_not(None))
        .distinct(PlanItemRevision.item_id)
        .order_by(PlanItemRevision.item_id, PlanItemRevision.revision.desc())
    ).all()
    return {item_id: measures for item_id, measures in rows if isinstance(measures, dict)}


class RevisionRow(BaseModel):
    """One item revision as Memory's change list reads it, with the content of the revision
    before it (None for a revision 1, or one whose predecessor is not stored)."""

    model_config = ConfigDict(frozen=True)

    item_id: str
    kind: str
    #: The item's status now: a withdrawn item's history still lists, marked.
    item_status: str
    revision: int
    content: dict
    before: dict | None
    author: str
    reason: str
    ts: dt.datetime


def recent_revisions(session: Session, kinds: tuple[str, ...], *, limit: int) -> tuple[list[RevisionRow], int]:
    """The ``limit`` newest revisions of items of ``kinds`` (newest first, then by item id), each
    with its predecessor's content, and the count of every such revision. Two statements and a
    count; a kind left out is never read. A stored content that is no JSON object reads as empty."""
    of_kinds = (select(PlanItemRevision, PlanItem.kind, PlanItem.status)
                .join(PlanItem, PlanItem.id == PlanItemRevision.item_id)
                .where(PlanItem.kind.in_(kinds)))
    total = session.execute(select(func.count()).select_from(of_kinds.subquery())).scalar_one()
    newest = session.execute(
        of_kinds.order_by(PlanItemRevision.ts.desc(), PlanItemRevision.item_id, PlanItemRevision.revision.desc())
        .limit(limit)).all()
    wanted = [(rev.item_id, rev.revision - 1) for rev, _, _ in newest if rev.revision > 1]
    before: dict[tuple[str, int], dict] = {}
    if wanted:
        before = {(item_id, revision): content for item_id, revision, content in session.execute(
            select(PlanItemRevision.item_id, PlanItemRevision.revision, PlanItemRevision.content)
            .where(tuple_(PlanItemRevision.item_id, PlanItemRevision.revision).in_(wanted))).all()}
    rows = [
        RevisionRow(item_id=rev.item_id, kind=kind, item_status=status, revision=rev.revision,
                    content=rev.content if isinstance(rev.content, dict) else {},
                    before=_object(before.get((rev.item_id, rev.revision - 1))), author=rev.author,
                    reason=rev.reason, ts=rev.ts)
        for rev, kind, status in newest
    ]
    return rows, total


def _object(value: object) -> dict | None:
    return value if isinstance(value, dict) else None


# ── the athlete's own word, as the Profile and the commitment filter read it (package 5) ──


class DeclaredValue(BaseModel):
    """One profile value the athlete declared (a standing fact's ``declares``): its value and the
    fact's ``said_on``, None when the fact says "not stated"."""

    model_config = ConfigDict(frozen=True)

    name: str
    value: dt.date | int | float | str
    said_on: dt.date | None
    fact_id: str


def _standing_facts(session: Session) -> list[FactFormat]:
    rows = session.execute(
        select(PlanItem).where(PlanItem.kind == "fact", PlanItem.status == "standing")
        .order_by(PlanItem.created_at, PlanItem.id)
    ).scalars()
    return [f for f in _parsed(rows) if isinstance(f, FactFormat)]


def declared_values(session: Session) -> dict[str, DeclaredValue]:
    """Per declared name, the standing fact whose ``declares`` names it with the latest ``said_on``
    (an undated one only where no dated one names it; a tie goes to the fact created later), by name. A
    superseded or withdrawn fact says nothing now; a fact without ``declares`` is not read."""
    out: dict[str, DeclaredValue] = {}

    def rank(v: DeclaredValue) -> tuple[bool, dt.date]:
        return (v.said_on is not None, v.said_on or dt.date.min)

    # The facts come oldest-created first, so ``>=`` hands a same-day tie to the later one (an id is
    # random: a same-day correction must not lose by chance).

    for fact in _standing_facts(session):
        declared = fact.declares
        if declared is None:
            continue
        said_on = fact.said_on if isinstance(fact.said_on, dt.date) else None
        value = DeclaredValue(name=declared.name, value=declared.value, said_on=said_on, fact_id=fact.id or "")
        held = out.get(value.name)
        if held is None or rank(value) >= rank(held):
            out[value.name] = value
    return out


def own_week(session: Session, start: dt.date, end: dt.date) -> OwnWeek:
    """What the athlete can do when, for a reader of the planned days of ``start`` … ``end``
    (``traen.plan.my_week.days_outside``): their week's entries as they stand, in the order they read them, and the
    sports closed on each day."""
    read = own_items(session)
    return OwnWeek(_standing_entries(read), _closed_sports(read, start, end))


def closed_sports(session: Session, start: dt.date, end: dt.date) -> dict[dt.date, list[str]]:
    """The sports closed to the athlete, per day of ``start`` … ``end`` (both ends counted), sorted: by a stretch of
    days in their schedule, or by an older fact (:class:`OwnItems`). A day nothing is closed on is absent."""
    return _closed_sports(own_items(session), start, end)


def days_without_time(session: Session, start: dt.date, end: dt.date) -> set[dt.date]:
    """The days of ``start`` … ``end`` (both ends counted) that a stretch of days in the athlete's schedule left with
    no time at all (``traen.plan.my_week.without_time``)."""
    return without_time(_entries_as_held(own_items(session)), start, end)


def _standing_entries(read: OwnItems) -> list[ScheduleFormat]:
    return sorted((row.item for row in read.rows if row.kind == "schedule" and row.is_open), key=in_order)


def _entries_as_held(read: OwnItems) -> list[ScheduleFormat]:
    """The entries that stand, and each stretch of days since ended, up to the day before it was last written: what a
    reader that looks back answers from, so ending a trip that is under way does not open the days before. One added
    and ended on one day was a mistake put right, and never held."""
    ended = []
    for row in read.rows:
        if row.kind == "schedule" and row.status == "ended" and row.item.starts_on is not None:
            written = athlete_day(row.written_at)
            if row.revision > 1 and athlete_day(row.created_at) == written:
                continue
            last = written - dt.timedelta(days=1)
            if row.item.starts_on <= last:
                ended.append(row.item.model_copy(update={"ends_on": min(last, row.item.ends_on or last)}))
    return [*_standing_entries(read), *ended]


def _closed_sports(read: OwnItems, start: dt.date, end: dt.date) -> dict[dt.date, list[str]]:
    closed = closed_on([*_entries_as_held(read), *read.windows], start, end)
    return {day: sorted(sports) for day, sports in sorted(closed.items())}


class EpisodeView(BaseModel):
    """One episode as the Profile shows it: its site, onset (a day as ISO text, or the text as
    stored), its end (``closed_on``, the last day with symptoms: a day as ISO text, or "not stated";
    None while open), type, status, current state and the rules in force that name it."""

    model_config = ConfigDict(frozen=True)

    id: str
    site: str
    onset: str
    closed_on: str | None = None
    episode_type: str
    status: str
    current_state: str
    rules: list[RuleFormat]


#: The Profile's order: the live record first.
_EPISODE_ORDER = {"active": 0, "monitoring": 1, "resolved": 2}


def profile_episodes(session: Session) -> list[EpisodeView]:
    """The athlete's episodes but the withdrawn, active first, then monitoring, then resolved, each
    by id: the Profile's injuries and illnesses, each with its rules, the first written first. An onset
    given as text stays that text; none is widened to a day (science pre-review of package 5, Must 4)."""
    rows = session.scalars(select(PlanItem).where(or_(
        and_(PlanItem.kind == "episode", PlanItem.status != "withdrawn"),
        and_(PlanItem.kind == "rule", PlanItem.status == "in_force"),
    )).order_by(PlanItem.created_at, PlanItem.id))
    items = list(_parsed(rows))
    rules = [r for r in items if isinstance(r, RuleFormat)]
    episodes = [e for e in items if isinstance(e, EpisodeFormat)]
    episodes.sort(key=lambda e: (_EPISODE_ORDER.get(e.status, 3), e.id or ""))
    return [
        EpisodeView(id=e.id or "", site=e.site,
                    onset=e.onset.isoformat() if isinstance(e.onset, dt.date) else (e.onset or NOT_STATED),
                    closed_on=e.closed_on.isoformat() if isinstance(e.closed_on, dt.date) else e.closed_on,
                    episode_type=e.episode_type, status=e.status, current_state=e.current_state,
                    rules=[r for r in rules if r.episode == e.id])
        for e in episodes
    ]


# ── illness: the one reader of which days an illness covers (WORKLOG D221) ──


def items_readable(session: Session) -> bool:
    """Whether this connection's role may read the item store: False on the read-only role, whose
    fence (``readonly_grants.FENCED_TABLES``) refuses ``plan_items``. Asked before a read that also
    runs on that role, so the read leaves the store out instead of failing: a refused query (42501)
    aborts the whole transaction, every read after it included. One catalogue call, no row read."""
    return bool(session.execute(select(func.has_table_privilege(PlanItem.__tablename__, "SELECT"))).scalar())


#: What a read returns in place of the illnesses, the sessions' assessments or the days outside the athlete's own week,
#: when this connection's role cannot read the item store (:func:`items_readable`): it says they were left out, never
#: that there were none.
STORE_NOT_READ = "not read: this connection's role cannot read the plan store"

#: The statuses of an illness that is still open: with no dated ``closed_on``, it runs through today.
_OPEN_ILLNESS = frozenset({"active", "monitoring"})


@dataclass(frozen=True, slots=True)
class IllnessSpan:
    """One recorded illness (an ``episode`` of ``episode_type`` illness, never a withdrawn one) as
    every reader of its days takes it (:func:`illness_spans`). No text but ``site``, which only a
    screen's list shows."""

    id: str
    #: The dated onset: the first day counted. None when the onset is in words ("date not stated").
    first_day: dt.date | None
    #: The dated ``closed_on``: the last day with symptoms, counted. None while the illness is open,
    #: and on a resolved one whose ``closed_on`` says "not stated".
    last_day: dt.date | None
    #: active, monitoring or resolved.
    status: str
    site: str
    #: True when the onset is the words used, not a day.
    onset_in_words: bool

    @property
    def is_open(self) -> bool:
        """Active or monitoring with no dated ``closed_on``: it counts through the athlete's today."""
        return self.last_day is None and self.status in _OPEN_ILLNESS

    def counted(self, today: dt.date) -> tuple[dt.date, dt.date] | None:
        """The days it counts by the rule (:func:`illness_spans`), first and last both included,
        never past ``today``; None when it counts none: an onset in words, or an onset after today."""
        if self.first_day is None:
            return None
        if self.last_day is not None:
            last = max(self.last_day, self.first_day)  # a closing before the onset: the onset day alone
        elif self.is_open:
            last = today
        else:  # resolved, its last day not stated: the onset day alone
            last = self.first_day
        last = min(last, today)
        return (self.first_day, last) if last >= self.first_day else None

    def overlaps(self, start: dt.date, end: dt.date, today: dt.date) -> bool:
        """Whether it falls in ``start`` … ``end``: a counted day there, or, when it counts none,
        its dated onset there. An onset in words falls in no range."""
        if self.first_day is None:
            return False
        first, last = self.counted(today) or (self.first_day, self.first_day)
        return first <= end and last >= start

    def agent_view(self) -> dict:
        """The illness as a tool returns it: its id, first day and last day, no text. The last day
        is ``open`` while it runs through today, "not stated" when the closing has no day; an onset
        in words is "not stated" too."""
        if self.last_day is not None:
            last = self.last_day.isoformat()
        else:
            last = "open" if self.is_open else NOT_STATED
        first = self.first_day.isoformat() if self.first_day is not None else NOT_STATED
        return {"id": self.id, "first_day": first, "last_day": last}


def illness_spans(
    session: Session, *, today: dt.date, start: dt.date | None = None, end: dt.date | None = None,
) -> list[IllnessSpan]:
    """The athlete's recorded illnesses, the withdrawn left out, by first day (an onset in words
    last) then id: every one, or with ``start`` and ``end`` those that fall in that range
    (:meth:`IllnessSpan.overlaps`). The one reader of an illness episode's dates
    (``confined-names``): its ``episode_type``, ``status``, ``onset`` and ``closed_on``.

    The counting rule (applied by :meth:`IllnessSpan.counted`): each day from a dated ``onset``
    through a dated ``closed_on``, the last day with symptoms, both included; with no dated
    ``closed_on`` and the illness active or monitoring, through ``today``. An onset in words counts no
    day. A resolved illness whose ``closed_on`` says "not stated" counts its onset day alone: the
    athlete was ill that day, so its onset counts it in incidence and its day in days ill; so does a
    dated ``closed_on`` before the onset, which the write refuses (``checks.closing_order``) and a row
    stored before that check may hold. Incidence counts an illness once, by its onset; its days count
    where they fall (Bahr 2020, E-S199). A row whose content no longer parses is passed over."""
    rows = session.execute(
        select(PlanItem).where(PlanItem.kind == "episode", PlanItem.status != "withdrawn").order_by(PlanItem.id)
    ).scalars()
    spans: list[IllnessSpan] = []
    for episode in _parsed(rows):
        if not isinstance(episode, EpisodeFormat) or episode.episode_type != "illness":
            continue
        if episode.status == "withdrawn":
            continue
        dated = isinstance(episode.onset, dt.date)
        closed = episode.closed_on if isinstance(episode.closed_on, dt.date) else None
        spans.append(IllnessSpan(
            id=episode.id or "", first_day=episode.onset if dated else None, last_day=closed,
            status=episode.status, site=episode.site, onset_in_words=not dated,
        ))
    if start is not None and end is not None:
        spans = [span for span in spans if span.overlaps(start, end, today)]
    return sorted(spans, key=lambda span: (span.first_day is None, span.first_day or dt.date.max, span.id))


def ill_days(spans: list[IllnessSpan], start: dt.date, end: dt.date, *, today: dt.date) -> dict[dt.date, str]:
    """Each day of ``start`` … ``end`` that a recorded illness covers, with that illness's id, each
    day once: where two illnesses overlap, the day holds the newest onset's (then the greater id).
    A day no illness covers is absent. Pure: the spans are :func:`illness_spans`'."""
    out: dict[dt.date, str] = {}
    for span in sorted(spans, key=lambda s: (s.first_day or dt.date.min, s.id)):
        counted = span.counted(today)
        if counted is None:
            continue
        day, last = max(counted[0], start), min(counted[1], end)
        while day <= last:
            out[day] = span.id
            day += dt.timedelta(days=1)
    return dict(sorted(out.items()))


def explained_days(session: Session, start: dt.date, end: dt.date, *, today: dt.date) -> set[dt.date]:
    """The days of ``start`` … ``end`` on which a recorded illness or injury says why nothing was trained, for the
    reader that asks about an empty day (``traen.coach.events``); never a count of days ill or injured.

    An active illness explains every day from its onset. Any other episode explains the days up to the one it was
    last written, when a coach knew of them, and never past a dated ``closed_on``: most overuse problems do not stop
    training (E-S341), so a session still planned after that is meant to be done. An onset in words explains from
    ``start`` on. A withdrawn episode explains nothing."""
    rows = session.execute(
        select(PlanItem).where(PlanItem.kind == "episode", PlanItem.status != "withdrawn").order_by(PlanItem.id)
    ).scalars().all()
    written = {row.id: athlete_day(row.updated_at) for row in rows}
    days: set[dt.date] = set()
    for episode in _parsed(rows):
        if not isinstance(episode, EpisodeFormat):
            continue
        ill_now = episode.episode_type == "illness" and episode.status == "active"
        last = min(end, today if ill_now else written[episode.id or ""])
        if isinstance(episode.closed_on, dt.date):
            last = min(last, episode.closed_on)
        day = max(episode.onset, start) if isinstance(episode.onset, dt.date) else start
        while day <= last:
            days.add(day)
            day += dt.timedelta(days=1)
    return days


@dataclass(frozen=True, slots=True)
class IllnessWindow:
    """The recorded illnesses of one range, as a reader of the wellness or the week takes them."""

    #: The illnesses that fall in the range (:meth:`IllnessSpan.overlaps`).
    spans: tuple[IllnessSpan, ...]
    #: Each day of the range a recorded illness covers, with its id (:func:`ill_days`).
    days: Mapping[dt.date, str]

    def listed(self, start: dt.date, end: dt.date, today: dt.date) -> list[dict]:
        """The illnesses that fall in ``start`` … ``end`` (inside the window's range), as a tool
        returns them (:meth:`IllnessSpan.agent_view`)."""
        return [span.agent_view() for span in self.spans if span.overlaps(start, end, today)]


def illness_window(session: Session, start: dt.date, end: dt.date, *, today: dt.date) -> IllnessWindow | None:
    """The illnesses that fall in ``start`` … ``end`` and the ill days of that range, or None when
    this connection's role cannot read the item store (:func:`items_readable`): the caller then
    leaves illness out and says so, never fails."""
    if not items_readable(session):
        return None
    spans = illness_spans(session, today=today, start=start, end=end)
    return IllnessWindow(spans=tuple(spans), days=ill_days(spans, start, end, today=today))
