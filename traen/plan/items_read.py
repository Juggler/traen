"""The item store's reads: counts by status, the items the measure printers need, the weeks and phases
Today and the Calendar show, what the Plan page shows (its items, their stamps and recent revisions, and
the Plan tab's flag), each item's token and the athlete's revision count.

Every read runs as the athlete the session is scoped to (row-level security); nothing here filters
by athlete. The tool that issues item tokens is ``plan_items`` (``traen/app/tools/plan_store.py``);
its token is :func:`item_token_for`'s.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import and_, exists, func, or_, select, tuple_
from sqlalchemy.orm import Session

from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.plan.revision import NEW, item_token
from traen.schemas.plan_items import (
    NOT_STATED,
    DueVerdict,
    EpisodeFormat,
    FactFormat,
    GoalFormat,
    ItemFormat,
    PhaseFormat,
    ReviewFormat,
    WeekFormat,
    parse_item,
)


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
    (``plan_item_counts``) carries none (WORKLOG D134). Test 6's count of gates closed
    ``not_assessable`` is ``status_counts(s)["gate"]["not_assessable"]``."""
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
    """The open goals (planned, whatever their day), by day (``on``) then id: the session write's
    answer names the next one and the next A goal (``traen.coach.dose``)."""
    rows = session.execute(select(PlanItem).where(PlanItem.kind == "goal", PlanItem.is_open.is_(True))).scalars()
    return sorted((g for g in _parsed(rows) if isinstance(g, GoalFormat)), key=lambda g: (g.on, g.id or ""))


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


class StoredItems:
    """The store as the measure printers read it (``traen.analytics.plan_measures.ItemSource``):
    handed to the stamp by the item write and to the printers by the brief, over the caller's
    session, so a write sees its own uncommitted items. ``skipped`` counts the stored rows a read
    passed over because their content no longer parses as their kind's format."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self.skipped = 0

    def item(self, item_id: str) -> ItemFormat | None:
        """One item's current content, or None when this athlete has no such item."""
        row = self._session.execute(select(PlanItem).where(PlanItem.id == item_id)).scalar_one_or_none()
        return _format(row) if row is not None else None

    def due_between(self, start: dt.date, end: dt.date) -> list[DueVerdict]:
        """The gates and hypotheses whose own due day, from the content (a gate's ``due_on``, a
        hypothesis's ``check_on`` when it is a date), lies in ``start`` … ``end``, whatever their
        status: the ``due_on`` column is cleared when an item closes, so it cannot answer for a
        verdict already given. The day is filtered in SQL on the content's ISO text (``not stated``
        sorts outside any span of dates); a row whose content does not parse is skipped and counted
        in ``skipped``, never raised. Oldest first, then by id."""
        lo, hi = start.isoformat(), end.isoformat()
        gate_due, check_on = PlanItem.content["due_on"].astext, PlanItem.content["check_on"].astext
        rows = self._session.execute(select(PlanItem).where(or_(
            and_(PlanItem.kind == "gate", gate_due >= lo, gate_due <= hi),
            and_(PlanItem.kind == "hypothesis", check_on >= lo, check_on <= hi),
        ))).scalars()
        out: list[DueVerdict] = []
        for row in rows:
            try:
                item = _format(row)
            except ValidationError:
                self.skipped += 1
                continue
            due = item.due_on if item.kind == "gate" else item.check_on
            if isinstance(due, dt.date) and start <= due <= end:
                out.append(DueVerdict(id=row.id, kind=item.kind, status=item.status, due=due))
        return sorted(out, key=lambda v: (v.due, v.id))


#: The kinds whose presence shows the Plan tab: the plan above the sessions (P3-SPEC, decision 1).
PLAN_TAB_KINDS = ("goal", "phase", "week", "gate", "rule")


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
    item: ItemFormat


class PageItems(BaseModel):
    """Every item of ``kinds`` (:func:`items_of_kinds`), and how many stored rows of them no longer
    parse as their kind's format (passed over, never raised)."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    rows: list[ItemRow]
    unreadable: int


def items_of_kinds(session: Session, kinds: tuple[str, ...]) -> PageItems:
    """The items of ``kinds``, every status, by id: the Plan page's one read of the store's
    content. A kind left out is never read, so its text cannot reach a page."""
    rows: list[ItemRow] = []
    unreadable = 0
    for row in session.execute(select(PlanItem).where(PlanItem.kind.in_(kinds)).order_by(PlanItem.id)).scalars():
        try:
            item = _format(row)
        except (ValidationError, TypeError):
            unreadable += 1
            continue
        rows.append(ItemRow(id=row.id, kind=row.kind, status=row.status, is_open=row.is_open,
                            due_on=row.due_on, item=item))
    return PageItems(rows=rows, unreadable=unreadable)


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
    """One item revision as the Plan page's change list reads it, with the content of the revision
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


def closed_sports(session: Session, start: dt.date, end: dt.date) -> dict[dt.date, list[str]]:
    """The sports a standing fact's ``window`` closes, per day of ``start`` … ``end`` (both ends
    counted; a window with no ``ends_on`` runs on): the union over every window covering the day,
    sorted. A day no window closes anything on is absent. What the commitment filter reads
    (``traen.analytics.commitment_view``)."""
    out: dict[dt.date, set[str]] = {}
    for fact in _standing_facts(session):
        window = fact.window
        if window is None or not window.sports_closed:
            continue
        day, last = max(window.starts_on, start), min(window.ends_on or end, end)
        while day <= last:
            out.setdefault(day, set()).update(window.sports_closed)
            day += dt.timedelta(days=1)
    return {day: sorted(sports) for day, sports in sorted(out.items())}


class EpisodeView(BaseModel):
    """One episode as the Profile shows it: its site, onset (a day as ISO text, or the text as
    stored), type, status and current state."""

    model_config = ConfigDict(frozen=True)

    id: str
    site: str
    onset: str
    episode_type: str
    status: str
    current_state: str


#: The Profile's order: the live record first.
_EPISODE_ORDER = {"active": 0, "monitoring": 1, "resolved": 2}


def profile_episodes(session: Session) -> list[EpisodeView]:
    """The athlete's episodes but the withdrawn, active first, then monitoring, then resolved, each
    by id: the Profile's injuries. An onset given as text stays that text; none is widened to a
    day (science pre-review of package 5, Must 4)."""
    rows = session.execute(
        select(PlanItem).where(PlanItem.kind == "episode", PlanItem.status != "withdrawn").order_by(PlanItem.id)
    ).scalars()
    episodes = [e for e in _parsed(rows) if isinstance(e, EpisodeFormat)]
    episodes.sort(key=lambda e: (_EPISODE_ORDER.get(e.status, 3), e.id or ""))
    return [
        EpisodeView(id=e.id or "", site=e.site,
                    onset=e.onset.isoformat() if isinstance(e.onset, dt.date) else (e.onset or NOT_STATED),
                    episode_type=e.episode_type, status=e.status, current_state=e.current_state)
        for e in episodes
    ]
