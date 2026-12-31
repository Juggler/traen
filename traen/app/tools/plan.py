"""Plan tools — the dated session reads, the session write, and the advisory analyses.

The published plan surface is sessions by DATE: ``plan_week`` reads a date range, ``plan_session``
one session, and ``put_sessions`` writes sessions — each dated by an ISO date, each
with its own token — in one transaction, behind the brief gate (``traen.app.tools.plan_gate``);
``plan_history`` and ``plan_revert`` serve both trails, the sessions' and the plan items'
(``traen.coach.items``): one's revisions, a restore of one, or the undo of a whole write; ``plan_audit`` audits the
weeks holding a date range, with a draft (``PlanDraft``, put_sessions' payload without its
tokens) laid over them. Storage keeps ``(iso_week, day)``; the core converts at the boundary
(``traen.plan.dates``).
Writes go through the core pipeline the CLI uses (validation, STRUCTURE_IN_PROSE and the
past/done guard run server-side, fail-closed), all scoped to the caller's athlete through
``traen.app.tools.entry``.

**Every write is compare-and-write, per session.** A session is submitted whole, so a
write authored from a stale read would revert whatever landed in between: each item
carries the ``base_revision`` its read returned (``plan_session``,
``plan_week(full=true)``), read in one transaction with the content. The compact table
issues no token. See ``traen.plan.revision``.
"""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Annotated

import structlog
from pydantic import Field

from traen.app.surface import write_author
from traen.app.tools.entry import athlete_scope, scoped_session, tool_entry
from traen.app.tools.plan_gate import BriefToken, PlanId, brief_check, refused, refused_when_busy, require_current_brief
from traen.notifications.dispatch import (
    NAVIGATE_CALENDAR,
    navigate_week,
    notify_later,
    notify_plan_change,
    notify_plan_items_change,
)
from traen.plan.dates import monday_of, sunday_of
from traen.refusal import Refused
from traen.schemas.plan_sessions import PlanDraft, SessionPut, SessionRemoval

if TYPE_CHECKING:
    from traen.plan.session_read import SessionDocument

log = structlog.get_logger(__name__)

#: The session outcomes of a put_sessions write that changed the plan; ``unchanged`` and
#: ``existing`` (a retried create that matched a live session) changed nothing.
_SESSION_CHANGES = frozenset({"created", "updated", "removed"})


def _announce_sessions(athlete_id, result, reason: str) -> None:
    """Tell the athlete's phone that a ``put_sessions`` write CHANGED their plan.

    After the write's transaction committed, and off the call's thread
    (``notify_later``): the push never fails or slows the write that landed. A write
    in which every item matched the store (``changed`` false) says nothing. The tap
    lands on the week of the earliest session the write changed; the athlete's Claude's
    own reason is the line (the dispatcher coalesces a burst of writes into one buzz).
    """
    if not result.changed:
        return
    _announce(athlete_id, [o for o in result.sessions if o.status in _SESSION_CHANGES], reason)


def _announce(athlete_id, changed_sessions, reason: str) -> None:
    """One push for one write that changed ``changed_sessions`` (each with ``session_id`` and
    ``date``): put_sessions' and a whole-write undo's alike."""
    touched = sorted(changed_sessions, key=lambda o: (o.date, o.session_id))
    first = touched[0] if touched else None
    what = f"{len(touched)} sessions" if len(touched) > 1 else "A session"
    notify_later(athlete_id, notify_plan_change, what, reason, source_id=first and first.session_id,
                 navigate=navigate_week(first.date) if first else NAVIGATE_CALENDAR)


# ── reads ────────────────────────────────────────────────────────────────────


def _as_date(value: dt.date | str | None, *, what: str) -> dt.date | None:
    """A date parameter as a date: the schema hands one over, a direct caller may pass
    the ISO string."""
    from traen.plan.dates import parse_iso_date

    return None if value is None else parse_iso_date(value, what=what)


def _date_range(start: dt.date | str | None, end: dt.date | str | None) -> tuple[dt.date, dt.date]:
    """``start``…``end``, defaulting to the athlete's current ISO week (Monday to Sunday):
    a lone ``start`` runs to its week's Sunday, a lone ``end`` from its week's Monday.
    Inside the athlete's scope, so "this week" is their calendar's."""
    from traen.timezone import athlete_today

    first, last = _as_date(start, what="start"), _as_date(end, what="end")
    if first is None and last is None:
        today = athlete_today()
        first, last = monday_of(today), sunday_of(today)
    elif first is None:
        first = monday_of(last)
    elif last is None:
        last = sunday_of(first)
    return first, last


#: The compact read's table: the session's date and weekday, then the names the other plan
#: tools use for its fields (``session_id``; ``workout_type`` as the session's YAML has it).
PLAN_WEEK_COLUMNS = ["date", "weekday", "session_id", "sport", "title", "minutes", "workout_type"]


def _write_item(document: SessionDocument) -> dict:
    """A read session as exactly the put_sessions item that writes it back (WP37): built
    through ``SessionPut`` itself, so a read item cannot hold a field the write refuses. Its
    id and date are in the YAML (``id``, ``day``); the core's ``SessionDocument`` keeps
    them for ``plan_revert``."""
    item = SessionPut(session_yaml=document.session_yaml, base_revision=document.base_revision)
    return item.model_dump(mode="json", exclude_unset=True)


# Each week's since_authored is what its drift adds up to since it was first written, with
# the reason for each change: the one record of WHY a session is as it is, which a new
# conversation needs before it cuts again (three small cuts compound into a week-level
# change). The weeks and the plan's extent replace the old inventory read (plan_weeks).
# Both forms answer one JSON object (the toolkit evaluation's item 11, 2026-10-17): the
# compact form's sessions are one TSV table (the agent-output convention,
# ``traen.output.tsv_table``), the full form's are put_sessions items (``_write_item``),
# so a read item sent back whole is a write. A week is listed when it holds a session or
# a revision trail; empty lists and a zero without_minutes are left out.
def plan_week(
    start: Annotated[dt.date | None, Field(description="First date (YYYY-MM-DD). Default: this week's Monday.")] = None,
    end: Annotated[
        dt.date | None, Field(description="Last date. Default: the Sunday of start's week. At most 92 days.")
    ] = None,
    full: Annotated[bool, Field(description="true: each session's YAML and base_revision (at most 14 days).")] = False,
) -> dict:
    """Planned sessions, start to end: {start, end, first_planned, last_planned (the plan's
    span), weeks (each ISO week's session_count, minutes, since_authored: what changed since
    first written, and why), sessions (a table: date, weekday, session_id, sport, title,
    minutes, workout_type)}. full=true: only {start, end, sessions}, as put_sessions items
    {session_yaml, base_revision}."""
    from traen.db.session import get_engine
    from traen.output import tsv_table
    from traen.plan.session_read import dated_session_documents, planned_range

    with athlete_scope():
        first, last = _date_range(start, end)
        if full:
            documents = dated_session_documents(get_engine(), first, last)
            return {**documents.model_dump(mode="json", exclude={"sessions"}),
                    "sessions": [_write_item(document) for document in documents.sessions]}
        view = planned_range(get_engine(), first, last)
    out = view.model_dump(mode="json", exclude={"rows"}, exclude_defaults=True)
    out["sessions"] = tsv_table(
        [{**row.model_dump(mode="json"), "minutes": None if row.minutes is None else f"{row.minutes:g}"}
         for row in view.rows],
        columns=PLAN_WEEK_COLUMNS,
    )
    if not view.rows:
        out["note"] = "nothing is planned at all" if view.first_planned is None else "no sessions planned in this range"
    return out


_SESSION_ID_DESC = 'Session id ("s_" + 10 characters), from plan_week.'

#: The longest ``reason`` a plan write takes, in characters. The reason is stored word for
#: word with every revision the write cuts and is the push's line (clipped there), so it is
#: a sentence or a short paragraph; the published schema carries the bound (``maxLength``).
MAX_REASON_CHARS = 2_000


def plan_session(session_id: Annotated[str, Field(description=_SESSION_ID_DESC)]) -> dict:
    """One session as a put_sessions item {session_yaml, base_revision}; the YAML holds
    its id and `day`, its ISO date. Edit the YAML and send the item back."""
    from traen.db.session import get_engine
    from traen.plan.session_read import dated_session_document

    with athlete_scope():
        return _write_item(dated_session_document(get_engine(), session_id))


# The audit over dates (the MCP pivot, WP3b; ``traen.analytics.audit.dated``): the ISO
# weeks holding start to end, read from the stored sessions with a draft laid over them as
# put_sessions would leave them. Every number the week audit computed stays. Of the
# doctrine's threshold flags only LONG_RUN_SPIKE does, advisory (D4), beside three that
# judge a session against its own structure or anchor: WORKOUT_TYPE_MISMATCH,
# HR_TARGET_UNSUITABLE and STALE_ANCHOR_TARGETS. None is a gate. plan_validate's session
# checks joined it: an error is a submission blocker, the rest are `warnings`. What the
# season plan carried (phases, availability, races, key-session links, acceptances) left
# with it. The sections count different exposures and each says which in
# `exposure_scope`: the ramp is authored_and_commitments (its 28-day executed baseline
# already holds every commute), the other sections authored_only, but recovery's training
# days in a row, recorded_then_authored (`max_consecutive_training_days_scope`, D223).
def plan_audit(
    start: Annotated[
        dt.date | None, Field(description="First date (YYYY-MM-DD). Default: this week, or the draft's weeks.")
    ] = None,
    end: Annotated[dt.date | None, Field(description="Last date. Default: start's week. At most 4 ISO weeks.")] = None,
    draft: Annotated[
        PlanDraft | None, Field(description="Sessions to audit as put_sessions would leave them; nothing is written.")
    ] = None,
) -> dict:
    """Audits the planned sessions of the ISO weeks holding start to end against the
    athlete's history: per-sport volume vs last week and the 28-day average, longest run vs
    the last 30 days, each session's prescription, hard sessions, recovery counts, and the
    days outside the athlete's own week. Each section names what it counts in exposure_scope.
    flags and warnings are advisory; submission_blockers are content put_sessions would refuse."""
    from traen.coach.audit_read import build_dated_audit
    from traen.timezone import athlete_today

    with tool_entry(memo="bounded") as session:
        # The athlete's calendar day, resolved inside their scope: never the host's
        # (issue #206), and never the audited weeks' (issue #226).
        report = build_dated_audit(
            session, start=_as_date(start, what="start"), end=_as_date(end, what="end"),
            evidence_date=athlete_today(), draft=None if draft is None else PlanDraft.model_validate(draft),
        )
    return report.model_dump(mode="json", exclude_none=True)


# ── writes (the core pipeline; gates run fail-closed) ────────────────────────


# The session write the tools plan with (the MCP pivot): it replaced put_week,
# put_session and delete_session. It carries no governance — no authority check,
# evidence, expectation, decisions or acceptances. A write that changed the plan tells the
# athlete's phone, after the commit and off the call's thread (`_announce_sessions`); one
# that changed nothing sends nothing. Nothing is removed
# by omission, a container week is created on demand, and the past/done guard is the
# core's, which no tool may override.
# A retried id-less create returns the identical live session as `existing` instead of
# minting a second one; one with the same date, sport and title but other content is
# refused unless its item sets allow_duplicate. A write that changed something returns its
# write id, the one stamped on every revision it cut, so the athlete's Claude can name the
# write later (plan_history shows it per revision). A session id named in the reason must
# exist, and so must an item id (the core refuses an unknown one, naming it, and keeps a known one
# as a link); the reason is stored word for word. The brief gate runs first, here in the adapter
# (P4 A.2): a missing or stale token is refused before any of the write's own checks, and its
# marks are compared again under the item lock in the write's transaction (plan_gate, "Where the
# marks are compared"). The push and the revision trail are outside the fence, so the reason's description
# tells the writer to cite ids and never quote an item (wiki/security.md).
# The answer opens with the training dose of every ISO week the call named (traen.coach.dose,
# WORKLOG D198): code computes it after the commit, outside the lock, also when nothing changed, so
# the model reads what its write did to the week while it can still revise (agent-patterns E-A104,
# E-A106: no step of the write asked about the dose). The dose opens with what this write changed,
# the store before it against the store after it (D201): an identical block on every write gets
# skimmed, so the differences come first, printed. Facts only (E-A61); a failed read answers one
# line and the write stands. A repeat of an unchanged write cuts no revision and sends no push.
def put_sessions(
    *,
    items: Annotated[list[SessionPut] | None, Field(description="Sessions to create or replace.")] = None,
    remove: Annotated[list[SessionRemoval] | None, Field(description="Sessions to remove.")] = None,
    brief: BriefToken = None,
    reason: Annotated[
        str, Field(max_length=MAX_REASON_CHARS,
                   description="Why; stored and pushed. Cite session or item ids (each must exist); "
                               "never quote an item.")
    ],
) -> dict:
    """Write planned sessions, all or nothing. A session with no id is created; one with an id replaces the
    stored session, and a new `day` moves it. Only `remove` deletes: a session you leave out stays as it is.
    The answer opens with `dose`: what this write changed, the 28-day state, and each week you touched as it
    now stands (its 30-day longest is backed by studies of runs only). Then come each session's status and
    new base_revision, and a write_id if anything changed. A refused call writes nothing and says why:
    NO_BRIEF or STALE_BRIEF (read plan_brief), a stale base_revision (read the session again), a fault in
    the session (see read_authoring_contract), a past or done session, or a duplicate."""
    from traen.analytics.executed_sessions import executed_session_ids_in
    from traen.analytics.zones_view import anchor_reader
    from traen.build_info import build_commit
    from traen.coach.write import put_sessions as _put_sessions
    from traen.db.session import get_engine

    # The handler hands over validated models; a direct caller may pass the JSON shapes.
    puts = [SessionPut.model_validate(item) for item in items or []]
    removals = [SessionRemoval.model_validate(item) for item in remove or []]
    author = write_author()
    engine = get_engine()
    with athlete_scope() as athlete_id:
        expected = require_current_brief("put_sessions", brief, athlete_id)
        with refused_when_busy("put_sessions"):
            result = _put_sessions(
                engine, puts, removals, author=author, reason=reason,
                check_brief=brief_check("put_sessions", expected, athlete_id),
                read_anchors=anchor_reader(engine, build=build_commit()), read_executed=executed_session_ids_in,
            )
        _announce_sessions(athlete_id, result, reason)
        dose = _dose(result.weeks, result.before, result.after)
    return {**dose, **result.model_dump(mode="json", exclude_none=True)}


def _dose(iso_weeks: list[str], before: dict[str, dict | None], after: dict[str, dict | None]) -> dict:
    """``{"dose": …}`` for the weeks a ``put_sessions`` call named (``traen.coach.dose``), read in the
    caller's athlete scope after the write's transaction committed, outside its lock, opening with what
    the write changed, ``before`` against ``after`` (``SessionsResult``); ``{"dose_unreadable": …}``,
    one line, when the read raises, logged by its type and never its text. The write stands either way."""
    from traen.coach.dose import DOSE_UNREADABLE, read_dose
    from traen.timezone import athlete_today

    try:
        with scoped_session(memo="bounded") as session:
            dose = read_dose(session, iso_weeks, today=athlete_today(), before=before, after=after)
    except Exception as exc:  # noqa: BLE001 — the write committed; a failed read never undoes or hides it
        # The type alone, no traceback: a validation error's text can quote a stored goal or phase title.
        log.warning("put_sessions dose read failed", error_type=type(exc).__name__)
        return {"dose_unreadable": DOSE_UNREADABLE}
    return {"dose": dose.model_dump(mode="json", exclude_none=True)}


#: The one sentence a plan_history call that names none, or more than one, is refused with.
_HISTORY_FORMS = "plan_history takes exactly one of session_id, item_id or iso_week."


# An object, not a bare list (the toolkit evaluation's item 11): it names what it is the history
# of, as plan_session, put_sessions and plan_revert name theirs. A default (no reason, not removed)
# is left out of each session revision; write_id is shown even when null, so a revision from before
# write ids reads as such rather than as a field the reader missed. An ISO week names that week's
# week item (the week key the store keeps unique), not the sessions in it, which plan_week's
# since_authored sums up (WORKLOG D150). The session form never reads an item table, so the
# read-only role, which the fence keeps from them, still reads a session's history.
def plan_history(
    session_id: Annotated[PlanId | None, Field(description=_SESSION_ID_DESC)] = None,
    *,
    item_id: Annotated[PlanId | None, Field(description="Or a plan item's id (i_…).")] = None,
    iso_week: Annotated[
        str | None, Field(pattern=r"^[0-9]{4}-W[0-9]{2}$", description="Or YYYY-Www: that week's week item.")
    ] = None,
) -> dict:
    """The revisions of one session, one plan item or one ISO week's week item (give exactly one),
    oldest first: {session_id, or item_id and kind; revisions: [{revision, date (a session's) or
    status (an item's), author, reason, ts, write_id (the write that cut it; null on older
    revisions), removed on a removal}]}. plan_revert restores any of them, or undoes a write_id."""
    from traen.coach.items.write import shown_id
    from traen.coach.write import SessionHistory, session_revisions
    from traen.db.session import get_engine
    from traen.plan import items_read

    if sum(value is not None for value in (session_id, item_id, iso_week)) != 1:
        raise Refused(_HISTORY_FORMS)
    if session_id is not None:
        engine = get_engine()
        with athlete_scope():
            revisions = session_revisions(engine, session_id)
        if not revisions:
            raise Refused(f"no revisions recorded for session {session_id!r} — check the id")
        return SessionHistory(session_id=session_id, revisions=revisions).model_dump(
            mode="json", exclude_defaults=True)
    with tool_entry() as session:
        if iso_week is not None:
            item_id = items_read.week_item_id(session, iso_week)
            if item_id is None:
                raise Refused(f'no week item for {iso_week} — plan_items(kind="week") lists them')
        history = items_read.item_history(session, item_id)
    if history is None:
        raise Refused(f"no revisions recorded for item {shown_id(item_id)} — check the id")
    out = history.model_dump(mode="json")
    return {"iso_week": iso_week, **out} if iso_week is not None else out


#: The one sentence a call that mixes plan_revert's forms, or gives none, is refused with.
_REVERT_FORMS = ("plan_revert takes either session_id and to_revision (restore one session), item_id and "
                 "to_revision (restore one plan item) or write_id alone (undo a whole write). Nothing was written.")


# Two forms, one tool (the scout's recommendation 1, E-A96/E-A97): both restore, and the form is
# read off the flat optional fields; mixing them, or giving none, is refused in one sentence. Both
# serve both trails (P4 A.4): an id names which, and a write id is resolved to the trail that holds
# it (one write cuts one trail's revisions, its id minted in that transaction); an id that names
# nothing, another athlete's included, gets the session trail's one wording.
# A session revert re-applies content from the session's own trail, so it takes no token; it is
# held to the past/done guard like writing that content would be. A whole-write undo
# (``coach.write.undo_write``) inverts every session change of one write in one transaction, under
# the same guard (no override) and the session checks a write runs (D168); a session no longer as that
# write left it refuses it. An item's revert and undo are checked by the item rules alone
# (``coach.items.undo``). Every form waits for its locks no longer than ``db.scoped.LOCK_WAIT``, and a
# wait that runs out answers BUSY (``refused_when_busy``), as put_sessions does. Neither is gated by the
# brief, so neither hands out a brief token, and an item's hands out no base_revision: that token comes
# from a full read (``plan_items``). All return
# the new write's id when they changed something. A repeat of any form changes nothing
# (a session or item already restored cuts no revision; a write already undone answers the undo in
# force), so the tool stays idempotent. A change tells the athlete's phone once per call, after the
# commit, off the call's thread: a session's as put_sessions does (landing on the earliest changed
# session's week), an item's with the fixed body; one that changed nothing sends nothing.
def plan_revert(
    session_id: Annotated[PlanId | None, Field(description="Session id.")] = None,
    to_revision: Annotated[int | None, Field(ge=1, description="Revision to restore, from plan_history.")] = None,
    *,
    item_id: Annotated[PlanId | None, Field(description="Plan item id.")] = None,
    write_id: Annotated[PlanId | None, Field(description="A write to undo.")] = None,
    reason: Annotated[str, Field(max_length=MAX_REASON_CHARS, description="Why; cite ids, never quote an item.")],
) -> dict:
    """Restore a revision of a session or plan item (session_id or item_id, with to_revision), or
    undo a whole write (write_id alone; refused if changed since). History is kept. Refused: a
    past or done session, a change the item rules refuse. Returns changed, and write_id if
    changed. A repeat changes nothing."""
    from traen.analytics.executed_sessions import executed_session_ids_in
    from traen.analytics.zones_view import anchor_reader
    from traen.build_info import build_commit
    from traen.coach.items.undo import is_item_write
    from traen.coach.write import revert, undo_write
    from traen.db.session import get_engine
    from traen.plan.session_read import dated_session_document

    if write_id is not None:
        if session_id is not None or item_id is not None or to_revision is not None:
            raise Refused(_REVERT_FORMS)
    elif (session_id is None) == (item_id is None) or to_revision is None:
        raise Refused(_REVERT_FORMS)
    if item_id is not None:
        return _revert_item(item_id, to_revision, reason)
    engine = get_engine()
    if write_id is not None:
        with athlete_scope() as athlete_id:
            with scoped_session() as session:
                of_items = is_item_write(session, write_id)
            if of_items:
                return _undo_items(athlete_id, write_id, reason)
            with refused_when_busy("plan_revert"):
                undone = undo_write(
                    engine, write_id, author=write_author(), reason=reason,
                    read_anchors=anchor_reader(engine, build=build_commit()), read_executed=executed_session_ids_in,
                )
        if undone.changed:
            _announce(athlete_id, [o for o in undone.sessions if o.status != "unchanged"], reason)
        out = undone.model_dump(mode="json", exclude_none=True)
        if not out["sessions"]:
            del out["sessions"]
        return out
    with athlete_scope() as athlete_id:
        with refused_when_busy("plan_revert"):
            result = revert(
                engine, session_id, to_revision=to_revision, author=write_author(), reason=reason,
                read_anchors=anchor_reader(engine, build=build_commit()), read_executed=executed_session_ids_in,
            )
        restored = dated_session_document(engine, session_id)
    if result.changed:
        notify_later(athlete_id, notify_plan_change, "A session", reason, source_id=session_id,
                     navigate=navigate_week(restored.date))
    out = {"session_id": session_id, "date": restored.date.isoformat(), "base_revision": result.base_revision,
           "changed": result.changed}
    if result.write_id:
        out["write_id"] = result.write_id
    if result.anchor_read_failed:
        out["anchor_read_failed"] = result.anchor_read_failed
    return out


def _revert_item(item_id: str, to_revision: int, reason: str) -> dict:
    """``plan_revert``'s item form: the core's revert, its refusal with its code, the fixed push."""
    from traen.analytics.plan_measures import stamp
    from traen.coach.items.undo import revert_item
    from traen.coach.items.write import PlanItemsRefused
    from traen.db.session import get_engine

    author = write_author()
    with athlete_scope() as athlete_id:
        try:
            with refused_when_busy("plan_revert"):
                result = revert_item(get_engine(), item_id, to_revision, author=author, reason=reason,
                                     stamp_measures=stamp)
        except PlanItemsRefused as exc:
            raise refused("plan_revert", exc.code, exc.message) from None
    out = {"item_id": result.id, "to_revision": result.to_revision, "changed": result.changed}
    if result.changed:
        notify_later(athlete_id, notify_plan_items_change, result.write_id)
        out["write_id"] = result.write_id
    return out


def _undo_items(athlete_id, write_id: str, reason: str) -> dict:
    """``plan_revert``'s write_id form for a write of items, inside that athlete's scope."""
    from traen.analytics.plan_measures import stamp
    from traen.coach.items.undo import undo_item_write
    from traen.coach.items.write import PlanItemsRefused
    from traen.db.session import get_engine

    try:
        with refused_when_busy("plan_revert"):
            undone = undo_item_write(get_engine(), write_id, author=write_author(), reason=reason, stamp_measures=stamp)
    except PlanItemsRefused as exc:
        raise refused("plan_revert", exc.code, exc.message) from None
    if undone.changed:
        notify_later(athlete_id, notify_plan_items_change, undone.write_id)
    out = undone.model_dump(mode="json", exclude_none=True,
                            exclude={"stamp": True, "items": {"__all__": {"base_revision"}}})
    if not out["items"]:
        del out["items"]
    return out
