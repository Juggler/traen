"""The shoe-pick job (WP45, D108): a sweep in the app's background puts a shoe on each planned run of the coming days.

**When it runs.** At start-up and every ``SWEEP_INTERVAL_S`` after, inside the app process
(``traen.app.server``'s lifespan: ``SHOE_PICKS.start_sweeper()`` / ``SHOE_PICKS.shutdown()``), never in the plan
write path: ``put_sessions`` and ``plan_revert`` and their guards are untouched, and a written or changed plan is
picked within one interval. For each athlete, in that athlete's scope and on that athlete's own calendar
(:func:`runs_in_window`): every planned RUN dated from the athlete's today through the next ``WINDOW_DAYS`` days
that is not yet done (matched to an activity, as the week summary reads it: a done run's shoe is never
re-picked), has no pick or a pick made by the job from other content (``session_content_hash``), and that the
athlete has not chosen themselves:

- with no active shoe but ``other`` ones and no open pin, nothing happens;
- otherwise, one :class:`~traen.db.shoe_models.ShoePickJob` is queued per session and content, with one shoe
  as with many (WP46: the stored kind is always the kind read; ``only_shoe`` is no longer written). A session
  is asked about once per content and prompt revision, whatever the answer, so a refused or invalid answer
  costs one call, not one a sweep; a changed session, or a changed prompt, is asked again.

**The job.** A worker in the same sweep claims each queued job (``traen.job_queue``, as the swim job's), reads
the session again (gone, changed, or chosen by the athlete meanwhile: ``skipped``), sends the planned run to the
model (``traen.llm.shoe_pick.name_rule_row``: the run and the table, nothing about the shoes) and, from the row it
names, takes the shoe with ``traen.shoes.rules.pick_shoe`` over the athlete's active shoes (the ``test`` row: the
shoe of the last test of its protocol, ``store.last_test_shoe``). The pick is stored on ``session_shoes`` with
``chosen_by="job"``, the row, the content hash and who named the kind (``kind_source`` ``model``), by an upsert
that never touches a row the athlete chose. A failure to reach the model is retried, at most ``MAX_ATTEMPTS``
claims, and queued again after ``RETRY_AFTER`` (an outage must not cost the window its picks until the plan
changes); a worker that died holding a job leaves it ``running`` with a heartbeat that goes stale after
``STALE_S``, and the next sweep adopts it. A row with no shoe of its order leaves no pick.

**A test is the plan's word, in code** (KIND-RULES R7; the science post-review of #810): a session whose
workout type is ``test`` takes ``test`` in the sweep itself, never queued and with no model call (stored as the
plan's kind; its line carries no plan sentence), and the model's ``test`` for any other session is an invalid
answer (:func:`model_may_name`, :func:`stored_kind`). A test with no shoe to keep is looked at again each sweep
and writes nothing.

**When the model gives no kind** (WP46 PR 3; science pre-review addendum 1): a refused, cut-off or invalid
answer, or the model still unreachable after its retries (``NO_KIND``). The kind is read from the plan's workout
type by the fixed rule (:func:`plan_kind`: ``general`` for a run with no run workout type; ``test`` still goes
to the test rule), the shoe from the table, and the pick is stored with ``kind_source`` ``plan``, not confirmed;
the line beside it says so (``rules.with_kind_source``). It never replaces a pick the model made for the same
content. When the model later answers for that content (after ``RETRY_AFTER``, or a new prompt revision), its
pick replaces the plan's. A plan kind with no shoe of its order is tried again as a ``no_shoe`` run is (below).
Every run where the model's kind and the plan's differ is logged, in structure only.

**The athlete's kind** (WP46 PR 3, part 2; :func:`set_session_kind`): a kind the athlete set is stored on the
pick with ``kind_source`` ``athlete`` for the session's present content, with no call. While that content stands
the sweep never writes another kind over it: it is not queued, not re-asked at a new prompt revision, not
taken by the test rule, and a job in flight is skipped (``_current``; :func:`store_job_pick` refuses too); a
change of shoes, pins or rules re-picks the shoe from it. A changed session is asked again.

**A changed prompt asks again** (``traen.llm.shoe_pick.PROMPT_REVISION``). A job records the revision it was
settled at (``ShoePickJob.prompt_revision``; not for a job that never reached the model, which has its own
clock). One settled at an older revision, or before the revision was recorded, counts as not asked: the sweep
queues that same row again (the unique key on session and content stays as it is) for a run of the window that
is not done and whose pick is neither the athlete's nor confirmed. The shoe-write re-pick (``repick_only``)
queues nothing.

**A change of the athlete's shoes, pins or of the rules re-picks with no call.** Each job pick stores the
fingerprint it was made from (:func:`shoes_fingerprint`: the rules' version, the active shoes' ids, types and
first-choice marks, and the athlete's open pins, WP46 PR 2). A pick goes through ``rules.shoe_for_kind``: the
athlete's pin of the kind, else the order. A pin may name an ``other`` shoe, so a sweep runs while a pin is open
even with only ``other`` shoes, and a pin set or ended after a ``no_shoe`` job tries that run again as a shoe
change does. When it changes and the session's content has not, the sweep re-runs ``pick_shoe`` on the
stored row; until then the pick is not shown. A re-pick that finds no shoe stores ``store.found_none`` of the
fingerprint: the pick stays not shown, and the same shoes under the same rules are not tried again. A WP45
``only_shoe`` pick names no row: it is re-made from the row the model named for that content if it was ever
asked, else the model is asked. A run whose job named a row but found no shoe of its order (``no_shoe``) has no
pick to re-make (or only a job pick made for its earlier content, stale and not shown): when a shoe changes
after that job settled (``Shoe.updated_at`` past the job's ``finished_at``), the sweep runs the job's row
again with no call and stores a pick if one is found; the job row keeps its ``no_shoe`` outcome (the record
of the call) and its ``finished_at`` moves to the try, so the same shoes are never tried twice. The first
sweep after the process starts (a deploy is the only way the rules change) tries every such run once more,
whatever its shoes, and writes nothing unless it finds a shoe. Once a pick exists, the fingerprint rule above
governs it. Confirmed picks, the athlete's own picks and runs already done are never touched.

**Never overwritten, never deleted.** The athlete's own choice always wins. A session that moves out of the
window keeps the pick it has. A job pick made from other content than the session's current content is kept
but no longer applies (``traen.shoes.store.shown_session_picks``): the session reads as having no pick until the
job has picked again.

Single process, like the swim job: one uvicorn worker, one sweeper; a second process would cost a duplicate call
at worst, since every claim is exactly-once and a worker whose job another adopted stores no pick (:func:`_land`).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import secrets
import uuid
from functools import partial

import anyio
import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from traen import job_queue
from traen.analytics.executed_sessions import executed_session_ids
from traen.config import get_settings
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.errors import loggable_traceback, safe_text
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe, ShoePickJob, ShoePin
from traen.detach import detached_context
from traen.enums import ShoeType
from traen.job_queue import QUEUED
from traen.llm.shoe_pick import (
    INVALID,
    PROMPT_REVISION,
    REFUSED,
    TRUNCATED,
    UNAVAILABLE,
    ShoePickError,
    ShoePickUnavailableError,
    name_rule_row,
    planned_run_of,
)
from traen.plan.dates import iso_week_of, session_date
from traen.plan.schema import PlannedSession
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD
from traen.shoes.rules import PINNABLE, RuleRow, plain_rule_row, shoe_for_kind
from traen.shoes.store import (
    NO_SUCH_KIND,
    ShoeRefusal,
    active_candidates,
    found_none,
    last_test_shoe,
    open_pins,
    read_pins,
    session_content_hash,
    shoes_fingerprint,
)
from traen.timezone import athlete_today

logger = structlog.get_logger(__name__)

#: The athlete's today and the next seven days.
WINDOW_DAYS = 7
SWEEP_INTERVAL_S = 10 * 60.0
#: Claims per job: reached only by a job whose call keeps failing to reach the model.
MAX_ATTEMPTS = 3
#: One call's wall-clock ceiling, and how long a ``running`` row's heartbeat may be silent before another worker
#: takes it: well past the ceiling, so a live worker is never adopted.
ATTEMPT_CEILING_S = 60.0
STALE_S = 180
#: How long a job that never reached the model (``unavailable``, ``gave_up``) rests before the sweep queues it
#: again: an outage, or a key fixed after a deploy, must not leave the window without picks until the plan
#: changes. At most ``MAX_ATTEMPTS`` calls per session an hour, then. A refused, cut-off or invalid answer is the
#: model's, and is never asked again for the same content.
RETRY_AFTER = dt.timedelta(hours=1)

DONE, FAILED = "done", "failed"
PICKED, NO_SHOE, SKIPPED, GAVE_UP = "picked", "no_shoe", "skipped", "gave_up"
#: The outcomes on which the model gave no kind and the pick came from the plan's workout type: its answer
#: failed, or it stayed unreachable after its retries.
NO_KIND = (REFUSED, TRUNCATED, INVALID, UNAVAILABLE)
#: The outcomes of a job that never reached the model: retried on their own clock (``RETRY_AFTER``), and never
#: stamped with a prompt revision.
UNREACHED = (UNAVAILABLE, GAVE_UP)
#: Who named a pick's kind (``SessionShoe.kind_source``).
FROM_MODEL, FROM_PLAN, FROM_ATHLETE = "model", "plan", "athlete"

#: The sentences a refused kind answers with (:func:`set_session_kind`), scanned with the table's words
#: (``tests/traen/test_shoe_wording.py``).
DONE_KIND = "A run already done or past keeps its kind."
TEST_KIND = "A test is found by the plan's own test fields, so it cannot be set by hand."
NO_SHOE_FOR_KIND = "No shoe of yours is in traen's order for that kind of run."


class EnqueueReport(BaseModel):
    """One athlete's sweep: jobs queued, picks re-made with no call."""

    queued: int = 0
    #: Job picks re-made with no call, because the athlete's shoes or the rules changed.
    repicked: int = 0


class SweepReport(BaseModel):
    """One sweep over every athlete."""

    queued: int = 0
    worked: int = 0


# ── the window and the queue: pure functions over a scoped Session ───────────


def planned_session(row: PlanSession) -> PlannedSession | None:
    """The stored session as the schema reads it, its effective intensity kept (``plain_rule_row`` and the
    prompt read it); without it if the stored field no longer validates; None if the session does not."""
    content = {"id": row.id, "day": row.day, "sport": row.sport, "title": row.title, "purpose": row.purpose,
               "prescription": row.prescription}
    try:
        return PlannedSession.model_validate(content)
    except ValidationError:
        general = (row.prescription or {}).get("general_info")
        if not isinstance(general, dict) or EFFECTIVE_INTENSITY_FIELD not in general:
            return None
    stripped = {**row.prescription,
                "general_info": {k: v for k, v in general.items() if k != EFFECTIVE_INTENSITY_FIELD}}
    try:
        return PlannedSession.model_validate({**content, "prescription": stripped})
    except ValidationError:
        return None


def _day_of(row: PlanSession) -> dt.date | None:
    try:
        return session_date(row.iso_week, row.day) if row.day else None
    except ValueError:
        return None


def _done(db: Session, sessions: list[PlanSession]) -> set[str]:
    """The ids among ``sessions`` already matched to an activity, by the week summary's matcher (either id
    form): the views' read of done (``traen.analytics.executed_sessions``), where a week that does not load
    matches nothing."""
    dated = {row.id: day for row in sessions if (day := _day_of(row)) is not None}
    return executed_session_ids(db, dated) if dated else set()


def runs_in_window(db: Session) -> list[PlanSession]:
    """The planned runs dated from the athlete's today through the next ``WINDOW_DAYS`` days, on the athlete's
    own calendar (the scope's zone), less those already done: a done run's shoe is never re-picked, or its
    kilometres would move to a shoe chosen after the fact (sport-science post-review)."""
    today = athlete_today()
    days = {today + dt.timedelta(days=n) for n in range(WINDOW_DAYS + 1)}
    rows = db.execute(
        select(PlanSession).where(PlanSession.iso_week.in_({iso_week_of(d) for d in days}),
                                  PlanSession.sport == "run")
    ).scalars()
    window = [row for row in rows if _day_of(row) in days]
    done = _done(db, window)
    return [row for row in window if row.id not in done]


def _any_pickable(db: Session, pins: list[ShoePin]) -> bool:
    """Whether any shoe can be picked: an active shoe but ``other``, or an open pin (a pin may name an ``other``
    shoe, and pins name only active shoes: retiring ends them)."""
    if open_pins(pins):
        return True
    return db.execute(
        select(Shoe.id).where(Shoe.retired_at.is_(None), Shoe.shoe_type != ShoeType.OTHER).limit(1)
    ).first() is not None


def _last_pick_basis_change(db: Session, pins: list[ShoePin]):
    """When the shoes or the pins last changed: a ``no_shoe`` run is tried again once this passes its job."""
    moments = [db.execute(select(func.max(Shoe.updated_at))).scalar()]
    moments += [pin.ended_at or pin.set_at for pin in pins]
    moments = [moment for moment in moments if moment is not None]
    return max(moments) if moments else None


def store_job_pick(db: Session, session_id: str, shoe_id: uuid.UUID, row: RuleRow, content_hash: str, *,
                   shoes_hash: str, kind_source: str | None = FROM_MODEL) -> None:
    """The job's pick on ``session_shoes``, inserted or updated in place, never over a row the athlete chose
    (the upsert's ``WHERE``, so a choice made a moment earlier wins). ``shoes_hash`` is
    :func:`shoes_fingerprint` of the shoes it was picked from; ``kind_source`` who named ``row`` (the model, or
    the plan's workout type), carried through every re-pick so the line beside the pick keeps saying so."""
    values = {"shoe_id": shoe_id, "chosen_by": "job", "rule_row": row.value, "content_hash": content_hash,
              "shoes_hash": shoes_hash, "kind_source": kind_source, "chosen_at": func.now()}
    # Never over the athlete's shoe, nor over the athlete's kind for the same content with another kind's
    # source (WP46 PR 3, part 2): only a re-pick from the athlete's own kind may write there.
    where = SessionShoe.chosen_by == "job"
    if kind_source != FROM_ATHLETE:
        where &= (SessionShoe.kind_source.is_distinct_from(FROM_ATHLETE)
                  | (SessionShoe.content_hash != content_hash))
    db.execute(
        insert(SessionShoe).values(session_id=session_id, **values)
        .on_conflict_do_update(index_elements=["athlete_id", "session_id"], set_=values, where=where)
    )


def _pick_for(db: Session, session: PlanSession, row: RuleRow, candidates, pins: dict):
    """``rules.shoe_for_kind`` for this session's row, the function the card's table goes through too: the
    athlete's pin of the kind, else the order; the ``test`` row with the shoe of its protocol's last test."""
    last_test = None
    if row is RuleRow.TEST:
        protocol = ((session.prescription or {}).get("general_info") or {}).get("test_protocol_id")
        day = _day_of(session)
        if protocol and day is not None:
            last_test = last_test_shoe(db, protocol, before=day)
    return shoe_for_kind(row, candidates, pins, last_test_shoe_id=last_test)


def plan_kind(planned: PlannedSession | None) -> RuleRow | None:
    """The kind the plan's own fields give a run, by the fixed rule (``rules.plain_rule_row``: ``general`` for a
    run with no run workout type; a ``test`` stays ``test`` and goes to the test rule): what the job takes when
    the model gives no kind, and what a disagreement is logged against."""
    return plain_rule_row(planned) if planned is not None else None


def _filed_as_test(session: PlanSession) -> bool:
    """Whether the plan files ``session`` as a test (its stored ``workout_type``), read without validating it."""
    return ((session.prescription or {}).get("general_info") or {}).get("workout_type") == "test"


def model_may_name(row: RuleRow, planned: RuleRow | None) -> bool:
    """Whether the model's ``row`` may stand (KIND-RULES R7, held in code): ``test`` only for a session filed as
    a test, which is never asked anyway; any other kind for any other session."""
    return row is not RuleRow.TEST or planned is RuleRow.TEST


def stored_kind(planned: RuleRow | None, answer: RuleRow | None) -> tuple[RuleRow | None, str]:
    """The kind the job stores for a run whose plan gives ``planned`` (:func:`plan_kind`) when the model answered
    ``answer`` (None: no kind came back, or it was not asked), and who named it: a session filed as a test is
    ``test`` with no call; an answer the guard refuses (:func:`model_may_name`), or none, takes the plan's kind;
    else the model's. The eval scores this, the kind the job stores (``scripts/eval/shoe_pick.py``)."""
    if planned is RuleRow.TEST:
        return RuleRow.TEST, FROM_PLAN
    if answer is None or not model_may_name(answer, planned):
        return planned, FROM_PLAN
    return answer, FROM_MODEL


def _settled_kind(session: PlanSession, job: ShoePickJob) -> tuple[RuleRow | None, str]:
    """The kind a settled job left for its run, and who named it: the model's (``no_shoe``), else the plan's,
    read again from the session (the model gave none)."""
    if job.outcome == NO_SHOE:
        return RuleRow(job.rule_row), FROM_MODEL
    return plan_kind(planned_session(session)), FROM_PLAN


def enqueue(db: Session, *, retry_no_shoe: bool = False, repick_only: bool = False) -> EnqueueReport:
    """Queue the picks the window still needs, and re-pick with no call the job picks whose shoes, pins or rules
    changed (the module docstring). ``retry_no_shoe``: the first sweep since the process started, which tries
    every ``no_shoe`` run of the window again with no call, whatever its shoes. ``repick_only``: the re-pick
    alone, queuing nothing (the shoes API runs it in the request of a shoe or pin write, so the pages read
    after the write show current picks; a run whose kind was never read waits for the sweep)."""
    report = EnqueueReport()
    runs = runs_in_window(db)
    if not runs:
        return report
    pins = read_pins(db)
    if not _any_pickable(db, pins):
        return report
    pinned = open_pins(pins)
    fingerprint = shoes_fingerprint(db)
    tried_none = found_none(fingerprint)
    ids = [row.id for row in runs]
    # A job that never reached the model goes back in the queue once it has rested (``RETRY_AFTER``).
    report.queued += 0 if repick_only else len(db.execute(
        update(ShoePickJob)
        .where(ShoePickJob.session_id.in_(ids), ShoePickJob.status == FAILED,
               ShoePickJob.outcome.in_((UNAVAILABLE, GAVE_UP)), ShoePickJob.finished_at < func.now() - RETRY_AFTER)
        .values(status=QUEUED, attempts=0, outcome=None, heartbeat_at=None, finished_at=None)
        .returning(ShoePickJob.id)
    ).all())
    picks = {p.session_id: p for p in db.execute(
        select(SessionShoe).where(SessionShoe.session_id.in_(ids))).scalars()}
    jobs = {(job.session_id, job.content_hash): job for job in db.execute(
        select(ShoePickJob).where(ShoePickJob.session_id.in_(ids))).scalars()}
    # Each (session, content) the model was asked about, and the row it named (None while queued or failed).
    asked = {key: job.rule_row for key, job in jobs.items()}
    # The runs whose job settled with a kind but found no shoe of its order, by (session, content): the model's
    # kind (``no_shoe``), or the plan's when the model gave none (``NO_KIND``, failed). When a shoe changes after
    # that job, or at the first sweep since the process started, the kind is tried again with no call (the
    # module docstring).
    no_shoe = {key: job for key, job in jobs.items()
               if (job.outcome == NO_SHOE and job.rule_row is not None)
               or (job.status == FAILED and job.outcome in NO_KIND)}
    last_shoe_change = _last_pick_basis_change(db, pins) if no_shoe else None
    candidates = None  # read once a sweep, only when a pick is re-made (it sums every run's distance)
    for row in runs:
        content_hash = session_content_hash(row)
        pick = picks.get(row.id)
        if pick is not None and pick.chosen_by == "athlete":
            continue
        if pick is not None and pick.kind_source == FROM_ATHLETE and pick.content_hash == content_hash:
            # The athlete's kind holds for this content (:func:`set_session_kind`): never asked again, never the
            # test rule, never a re-ask at a new prompt revision. When the shoes, pins or rules change, the shoe
            # is re-picked from it with no call, as below.
            if pick.shoes_hash not in (fingerprint, tried_none):
                if candidates is None:
                    candidates = active_candidates(db)
                picked = _pick_for(db, row, RuleRow(pick.rule_row), candidates, pinned)
                if picked is not None:
                    store_job_pick(db, row.id, picked.id, RuleRow(pick.rule_row), content_hash,
                                   shoes_hash=fingerprint, kind_source=FROM_ATHLETE)
                    report.repicked += 1
                else:
                    pick.shoes_hash = tried_none
            continue
        if _filed_as_test(row):
            # R7 in code: a test is the plan's word. It is picked here, in the sweep, and never queued: no model
            # answer is waited for. A current pick is left alone; a test with no shoe writes nothing.
            current = pick is not None and pick.content_hash == content_hash
            if current and pick.shoes_hash in (fingerprint, tried_none):
                continue
            if candidates is None:
                candidates = active_candidates(db)
            picked = _pick_for(db, row, RuleRow.TEST, candidates, pinned)
            if picked is not None:
                store_job_pick(db, row.id, picked.id, RuleRow.TEST, content_hash, shoes_hash=fingerprint,
                               kind_source=FROM_PLAN)
                report.repicked += 1
            elif current:
                pick.shoes_hash = tried_none  # kept, not shown, not tried again until the shoes change
            continue
        # A changed prompt asks again (``PROMPT_REVISION``): a job the model or the session settled at an older
        # revision (NULL: before the revision was recorded) counts as not asked, and the same row is queued again
        # for this run, which is not done (the window) and whose pick is neither the athlete's nor confirmed
        # (above). A job that never reached the model has its own clock (``RETRY_AFTER``).
        job = jobs.get((row.id, content_hash))
        reasked = (
            not repick_only and job is not None and job.status in (DONE, FAILED) and job.outcome not in UNREACHED
            and (job.prompt_revision is None or job.prompt_revision < PROMPT_REVISION)
        )
        if reasked:
            job.status, job.attempts, job.outcome = QUEUED, 0, None
            job.heartbeat_at = job.finished_at = None
            report.queued += 1
        # A run with no pick, or whose only pick is the job's for other content (stale, not shown): the
        # athlete's rows were passed over above, and a done run is not in the window.
        stale = pick is not None and pick.content_hash != content_hash
        job = no_shoe.get((row.id, content_hash)) if (pick is None or stale) and not reasked else None
        if job is not None:
            # Tried when a shoe changed after the job (or its last try) settled, the job's ``finished_at`` then
            # moving to now so the same shoes never cost a second try; and at the first sweep since the process
            # started (the rules may have changed), which writes nothing unless it finds a shoe.
            shoes_changed = last_shoe_change is not None and last_shoe_change > job.finished_at
            if shoes_changed or retry_no_shoe:
                kind, source = _settled_kind(row, job)
                if kind is not None:
                    if candidates is None:
                        candidates = active_candidates(db)
                    picked = _pick_for(db, row, kind, candidates, pinned)
                    if picked is not None:
                        store_job_pick(db, row.id, picked.id, kind, content_hash, shoes_hash=fingerprint,
                                       kind_source=source)
                        report.repicked += 1
                if shoes_changed:
                    job.finished_at = func.now()
            continue
        if pick is not None and pick.content_hash == content_hash:
            if pick.shoes_hash in (fingerprint, tried_none):
                continue  # current, or already found to have no shoe among these shoes under these rules
            stored = RuleRow(pick.rule_row)
            if stored is RuleRow.ONLY_SHOE:
                # WP45's marker names no kind: the kind the model named for this content, if it was ever asked;
                # else the model is asked (below).
                named = asked.get((row.id, content_hash))
                stored = RuleRow(named) if named is not None else None
            if stored is not None:
                # The shoes or the rules changed, the session did not: the kind named still holds, and so does
                # who named it.
                if candidates is None:
                    candidates = active_candidates(db)
                picked = _pick_for(db, row, stored, candidates, pinned)
                if picked is not None:
                    source = pick.kind_source if pick.rule_row != RuleRow.ONLY_SHOE.value else FROM_MODEL
                    store_job_pick(db, row.id, picked.id, stored, content_hash, shoes_hash=fingerprint,
                                   kind_source=source)
                    report.repicked += 1
                else:  # no shoe now: kept, not shown, and not tried again until the shoes or the rules change
                    pick.shoes_hash = tried_none
                continue
        if not repick_only and (row.id, content_hash) not in asked:
            db.execute(
                insert(ShoePickJob).values(id=f"spk_{secrets.token_hex(6)}", session_id=row.id,
                                           content_hash=content_hash)
                .on_conflict_do_nothing(index_elements=["athlete_id", "session_id", "content_hash"])
            )
            report.queued += 1
    db.flush()
    return report


def claim(db: Session, job_id: str) -> job_queue.Claim | None:
    """``queued`` (or stale ``running``) → ``running``: the claim, or None when someone else has it."""
    return job_queue.claim(db, ShoePickJob, job_id, stale_s=STALE_S)


def finish(db: Session, job_id: str, token: int, *, status: str, outcome: str,
           rule_row: RuleRow | None = None) -> bool:
    """Settle a job this claim still owns (``job_queue.settle``), at the present prompt revision unless it never
    reached the model (``UNREACHED``: those keep the revision they had, and are retried on their own clock)."""
    values = {"status": status, "outcome": outcome, "rule_row": rule_row.value if rule_row else None}
    if rule_row is None and outcome == SKIPPED:
        del values["rule_row"]  # a job skipped before its call keeps the kind the model read for this content
    if outcome not in UNREACHED:
        values["prompt_revision"] = PROMPT_REVISION
    return job_queue.settle(db, ShoePickJob, job_id, token, **values)


def requeue(db: Session, job_id: str, token: int) -> bool:
    """Hand a running job back for another try."""
    return job_queue.requeue(db, ShoePickJob, job_id, token)


class _Job(BaseModel):
    """What the worker needs from a claimed job, read in the athlete's scope."""

    session_id: str
    content_hash: str
    subject: str


def _current(db: Session, session_id: str, content_hash: str) -> PlanSession | None:
    """The session, if it is still a run with this content, not yet done, no choice of the athlete's, and no kind
    the athlete set for this content (a job in flight when the kind was set never lands over it, and is not
    asked)."""
    row = db.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one_or_none()
    if row is None or row.sport != "run" or session_content_hash(row) != content_hash or _done(db, [row]):
        return None
    held = db.execute(
        select(SessionShoe.chosen_by, SessionShoe.kind_source, SessionShoe.content_hash)
        .where(SessionShoe.session_id == session_id)).first()
    if held is not None and (held.chosen_by == "athlete"
                             or (held.kind_source == FROM_ATHLETE and held.content_hash == content_hash)):
        return None
    return row


def _login_of(db: Session, athlete_id: uuid.UUID) -> str:
    """The login the cost ledger resolves back to this athlete (``job_queue.login_of``); with none, the
    athlete's UUID, and the call goes unaccounted without a warning (the sweep, not the athlete, started it)."""
    return job_queue.login_of(db, athlete_id) or str(athlete_id)


def _land(db: Session, job_id: str, token: int, job: _Job, row: RuleRow, *,
          kind_source: str = FROM_MODEL) -> str | None:
    """The row named (by the model, or ``test`` by the plan's workout type), turned into a shoe and stored, and the
    job settled, in ``db``'s one transaction under the row's lock (``job_queue.hold``); the outcome, or None with
    nothing stored when the job is no longer this claim's."""
    if not job_queue.hold(db, ShoePickJob, job_id, token):
        return None
    session = _current(db, job.session_id, job.content_hash)
    if session is None:
        finish(db, job_id, token, status=DONE, outcome=SKIPPED, rule_row=row)
        return SKIPPED
    picked = _pick_for(db, session, row, active_candidates(db), open_pins(read_pins(db)))
    if picked is None:
        finish(db, job_id, token, status=DONE, outcome=NO_SHOE, rule_row=row)
        return NO_SHOE
    store_job_pick(db, job.session_id, picked.id, row, job.content_hash, shoes_hash=shoes_fingerprint(db),
                   kind_source=kind_source)
    finish(db, job_id, token, status=DONE, outcome=PICKED, rule_row=row)
    return PICKED


def _log_landed(job_id: str, attempt: int, outcome: str | None, row: RuleRow) -> bool:
    """Log what :func:`_land` did with ``row``: its outcome, or that the job was adopted elsewhere (nothing
    landed, and the adopter logs its own pick). Whether it landed."""
    if outcome is None:
        logger.info("shoe pick job adopted elsewhere", job_id=job_id, attempt=attempt)
        return False
    logger.info("shoe picked", job_id=job_id, outcome=outcome, rule_row=row.value)
    return True


def _land_plan_kind(db: Session, job: _Job, kind: RuleRow) -> bool:
    """When the model gave no kind: the kind the plan's workout type gives (:func:`plan_kind`), turned into a shoe
    and stored as the plan's, not confirmed (science pre-review addendum 1). Never over the athlete's choice or
    a done run (``_current``), and never over a pick the model made for this same content (a failed re-ask keeps
    the model's reading); nothing when the kind has no shoe (a ``test`` with no last test's shoe: the athlete
    picks). Whether a pick was stored."""
    session = _current(db, job.session_id, job.content_hash)
    if session is None:
        return False
    held = db.execute(select(SessionShoe).where(SessionShoe.session_id == job.session_id)).scalar_one_or_none()
    if held is not None and held.content_hash == job.content_hash and held.kind_source != FROM_PLAN:
        return False
    picked = _pick_for(db, session, kind, active_candidates(db), open_pins(read_pins(db)))
    if picked is None:
        return False
    store_job_pick(db, job.session_id, picked.id, kind, job.content_hash, shoes_hash=shoes_fingerprint(db),
                   kind_source=FROM_PLAN)
    return True


# ── the athlete's kind ───────────────────────────────────────────────────────

#: What a job pick's ``content_hash`` holds when the athlete took their kind off a run whose content the model
#: never read: no content's hash, so the pick is not shown and the sweep asks the model (:func:`enqueue`).
UNREAD = "unread:"


def traens_reading(db: Session, session: PlanSession, content_hash: str) -> tuple[RuleRow | None, str | None]:
    """The kind traen reads for ``session``'s present content, and who named it, whatever the athlete set: a
    session filed as a test is ``test`` (the plan's); else the kind the model named in the job for this content;
    else, when the model gave none, the plan's workout type (:func:`plan_kind`); else (never read) None."""
    if _filed_as_test(session):
        return RuleRow.TEST, FROM_PLAN
    job = db.execute(select(ShoePickJob).where(ShoePickJob.session_id == session.id,
                                               ShoePickJob.content_hash == content_hash)).scalar_one_or_none()
    if job is not None and job.rule_row in _MODEL_KINDS:
        return RuleRow(job.rule_row), FROM_MODEL
    if job is not None and job.status == FAILED and job.outcome in NO_KIND:
        kind = plan_kind(planned_session(session))
        return (kind, FROM_PLAN) if kind is not None else (None, None)
    return None, None


#: The kinds a job row can name (the ``only_shoe`` marker is none).
_MODEL_KINDS = frozenset(row.value for row in RuleRow if row is not RuleRow.ONLY_SHOE)


def set_session_kind(db: Session, session_id: str, kind: str | None) -> SessionShoe | None:
    """The athlete sets the kind of a planned run (WP46 PR 3, part 2), or with None takes it off ("traen's
    reading"). No model call, ever.

    - **A kind** is stored on the pick as the athlete's (``kind_source`` ``athlete``) for the session's present
      content. The shoe is re-picked from the table at once (``rules.shoe_for_kind``, through :func:`_pick_for`)
      unless the shoe is the athlete's own choice or confirmed (``chosen_by`` ``athlete``): then the shoe stays
      and only the kind changes. A test set to another kind loses the last test's shoe (the athlete's choice).
      The kind holds until the session's content changes; the sweep then reads it again (:func:`enqueue`), and
      never overwrites it before (:func:`enqueue`, :func:`_current`, :func:`store_job_pick`).
    - **None** puts back :func:`traens_reading` and re-picks a job's shoe from it (a test: the last test's shoe
      again). A run the model never read is left for the sweep to ask about (:data:`UNREAD`).

    Refused: an unknown kind (``NO_SUCH_KIND``), ``test`` or the ``only_shoe`` marker (``TEST_KIND``; a test is
    found by the plan's own test fields), an unknown session (``NO_SUCH_SESSION``), a session that is not a run
    (``NOT_A_RUN``), a run already done or dated before the athlete's today (``RUN_DONE``), a kind no shoe of the
    athlete's can be used for (``NO_SHOE_FOR_KIND``). Returns the row, or None when the run has none and nothing
    was set."""

    wanted: RuleRow | None = None
    if kind is not None:
        if kind not in {row.value for row in RuleRow}:
            raise ShoeRefusal("NO_SUCH_KIND", NO_SUCH_KIND)
        wanted = RuleRow(kind)
        if wanted not in PINNABLE:
            raise ShoeRefusal("TEST_KIND", TEST_KIND)
    session = db.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one_or_none()
    if session is None:
        raise ShoeRefusal("NO_SUCH_SESSION", "You have no planned session with that id.")
    if session.sport != "run":
        raise ShoeRefusal("NOT_A_RUN", "Only a run takes a shoe.")
    day = _day_of(session)
    if day is None or day < athlete_today() or _done(db, [session]):
        raise ShoeRefusal("RUN_DONE", DONE_KIND)
    content_hash = session_content_hash(session)
    pick = db.execute(select(SessionShoe).where(SessionShoe.session_id == session_id)).scalar_one_or_none()
    fingerprint = shoes_fingerprint(db)
    if wanted is not None:
        if pick is not None and pick.chosen_by == "athlete":
            pick.rule_row, pick.kind_source, pick.content_hash = wanted.value, FROM_ATHLETE, content_hash
        else:
            picked = _pick_for(db, session, wanted, active_candidates(db), open_pins(read_pins(db)))
            if picked is None:
                raise ShoeRefusal("NO_SHOE_FOR_KIND", NO_SHOE_FOR_KIND)
            store_job_pick(db, session_id, picked.id, wanted, content_hash, shoes_hash=fingerprint,
                           kind_source=FROM_ATHLETE)
        db.flush()
        db.expire_all()
        return db.execute(select(SessionShoe).where(SessionShoe.session_id == session_id)).scalar_one()
    if pick is None or pick.kind_source != FROM_ATHLETE or pick.content_hash != content_hash:
        return pick  # no kind of the athlete's stands: nothing to take off
    read, source = traens_reading(db, session, content_hash)
    if pick.chosen_by == "athlete":
        pick.rule_row, pick.kind_source = (read.value, source) if read is not None else (None, None)
    elif read is None:
        pick.kind_source, pick.content_hash = None, f"{UNREAD}{content_hash}"
        # A job for this content that settled with no kind (skipped while the athlete's kind stood) is asked
        # again; with no job, the sweep queues one (the content was never asked).
        db.execute(
            update(ShoePickJob)
            .where(ShoePickJob.session_id == session_id, ShoePickJob.content_hash == content_hash,
                   ShoePickJob.status.in_((DONE, FAILED)), ShoePickJob.outcome.not_in(UNREACHED))
            .values(status=QUEUED, attempts=0, outcome=None, heartbeat_at=None, finished_at=None)
        )
    else:
        picked = _pick_for(db, session, read, active_candidates(db), open_pins(read_pins(db)))
        pick.rule_row, pick.kind_source, pick.chosen_at = read.value, source, func.now()
        if picked is not None:
            pick.shoe_id, pick.shoes_hash = picked.id, fingerprint
        else:  # kept, not shown (a test with no last test's shoe: the athlete picks), tried again on a change
            pick.shoes_hash = found_none(fingerprint)
    db.flush()
    return pick


# ── the registry ─────────────────────────────────────────────────────────────


class ShoePickRegistry:
    """The sweeper and its worker. ``client`` injects the model SDK client (tests)."""

    def __init__(self, *, client=None, interval_s: float = SWEEP_INTERVAL_S) -> None:
        self._client = client
        self._interval_s = interval_s
        self._sweeper: asyncio.Task | None = None
        #: How the sweeper is interrupted (``shutdown``), entered before its first await.
        self._scope: anyio.CancelScope | None = None
        #: The athletes whose ``no_shoe`` runs this process has tried again once (``enqueue``'s
        #: ``retry_no_shoe``): a deploy is the only way the rules change, so once per process is enough.
        self._no_shoe_retried: set[uuid.UUID] = set()

    async def enqueue_all(self) -> EnqueueReport:
        """Queue every athlete's picks; one athlete's failure is logged and the rest go on."""
        def _all() -> EnqueueReport:
            total = EnqueueReport()
            for athlete_id in job_queue.athlete_ids():
                try:
                    with use_athlete(athlete_id), open_session() as s:
                        one = enqueue(s, retry_no_shoe=athlete_id not in self._no_shoe_retried)
                except Exception as exc:  # noqa: BLE001 — one athlete's sweep never stops the others
                    logger.error("shoe pick enqueue failed", athlete_id=str(athlete_id), error=safe_text(exc),
                                 exc_info=loggable_traceback(exc))
                    continue
                self._no_shoe_retried.add(athlete_id)
                total.queued += one.queued
                total.repicked += one.repicked
            return total

        return await anyio.to_thread.run_sync(_all)

    async def work_all(self) -> int:
        """Work every job nobody is working, one at a time; the number worked."""
        worked = 0
        orphans = partial(job_queue.orphans, ShoePickJob, stale_s=STALE_S)
        for athlete_id, job_id in await anyio.to_thread.run_sync(orphans):
            if await self._work(athlete_id, job_id):
                worked += 1
        return worked

    async def sweep_once(self) -> SweepReport:
        queued = await self.enqueue_all()
        worked = await self.work_all()
        return SweepReport(queued=queued.queued, worked=worked)

    def start_sweeper(self) -> None:
        """Sweep now and every interval after, in the background; off when ``shoe_pick_sweep`` is."""
        if not get_settings().shoe_pick_sweep:
            return
        if self._sweeper is None or self._sweeper.done():
            self._sweeper = asyncio.create_task(self._sweep_loop(), context=detached_context())

    async def shutdown(self, timeout: float = 15.0) -> None:
        """Stop the sweeper; a job it held is handed back as ``queued`` for the next process.

        Through the sweeper's scope, as ``SwimJobRegistry._interrupt`` stops a pump: a native
        ``task.cancel()`` abandons a thread call in flight, so a claim that lands after it leaves
        its row ``running`` until ``STALE_S`` passes. The scope lets the call return first, and the
        cancellation lands at the next await, inside the job's hand-back. A sweeper that has not
        taken its first step has no scope yet and is cancelled outright: it has claimed nothing."""
        task, self._sweeper = self._sweeper, None
        scope, self._scope = self._scope, None
        if task is None or task.done():
            return
        job_queue.interrupt(task, scope)
        await asyncio.wait([task], timeout=timeout)

    async def _sweep_loop(self) -> None:
        with anyio.CancelScope() as self._scope:
            while True:
                try:
                    await self.sweep_once()
                except Exception as exc:  # noqa: BLE001 — a sweep failure is logged, never fatal
                    logger.error("shoe pick sweep failed", error=safe_text(exc), exc_info=loggable_traceback(exc))
                await asyncio.sleep(self._interval_s)

    async def _work(self, athlete_id: uuid.UUID, job_id: str) -> bool:
        run = anyio.to_thread.run_sync

        def _scoped(fn):
            def _call():
                with use_athlete(athlete_id), open_session() as s:
                    return fn(s)
            return _call

        claimed = await run(_scoped(lambda s: claim(s, job_id)))
        if claimed is None:
            return False
        token, attempt = claimed
        hand_back = False
        settle: tuple[str, str] | None = None  # (status, outcome) when the job ends without a row named
        job: _Job | None = None
        planned_kind: RuleRow | None = None  # the plan's kind for this run (``plan_kind``)
        try:
            def _prepare(s: Session):
                job = s.get(ShoePickJob, job_id)
                session = _current(s, job.session_id, job.content_hash)
                planned = planned_session(session) if session is not None else None
                facts = _Job(session_id=job.session_id, content_hash=job.content_hash,
                             subject=_login_of(s, athlete_id))
                info = getattr(planned.prescription, "general_info", None) if planned is not None else None
                return (facts, (planned_run_of(planned) if planned is not None else None), plan_kind(planned),
                        getattr(info, "workout_type", None))

            job, planned_run, planned_kind, workout_type = await run(_scoped(_prepare))
            if attempt > MAX_ATTEMPTS:
                settle = (FAILED, GAVE_UP)
            elif planned_run is None:
                settle = (DONE, SKIPPED)
            elif planned_kind is RuleRow.TEST:
                # R7 in code: a session filed as a test is `test`, and the model is not asked.
                outcome = await run(_scoped(
                    lambda s: _land(s, job_id, token, job, RuleRow.TEST, kind_source=FROM_PLAN)))
                _log_landed(job_id, attempt, outcome, RuleRow.TEST)
            else:
                async with asyncio.timeout(ATTEMPT_CEILING_S):
                    row = await name_rule_row(planned_run, subject=job.subject, client=self._client)
                if not model_may_name(row, planned_kind):
                    # Words alone never make a test (R7): the answer is invalid, and the plan's kind is taken.
                    raise ShoePickError(INVALID, "test is named only by the plan's workout type")
                outcome = await run(_scoped(lambda s: _land(s, job_id, token, job, row)))
                if _log_landed(job_id, attempt, outcome, row) and planned_kind is not None and row is not planned_kind:
                    # A run worth reading: the model and the plan's workout type disagree (in structure only:
                    # ids and codes, never the session's words).
                    logger.info("shoe pick kind differs from the plan", job_id=job_id, session_id=job.session_id,
                                model_kind=row.value, plan_kind=planned_kind.value, workout_type=workout_type)
        except asyncio.CancelledError:
            hand_back = True
            raise
        except (ShoePickUnavailableError, TimeoutError) as exc:
            logger.warning("shoe pick unavailable", job_id=job_id, attempt=attempt, error=safe_text(exc))
            if attempt < MAX_ATTEMPTS:
                hand_back = True
            else:
                settle = (FAILED, UNAVAILABLE)
        except ShoePickError as exc:
            logger.warning("shoe pick gave no row", job_id=job_id, outcome=exc.outcome)
            settle = (FAILED, exc.outcome)
        except Exception as exc:  # noqa: BLE001 — a bug around the call, not in it
            logger.error("shoe pick job failed unexpectedly", job_id=job_id, error=safe_text(exc),
                         exc_info=loggable_traceback(exc))
            if attempt < MAX_ATTEMPTS:
                hand_back = True
            else:
                settle = (FAILED, GAVE_UP)
        finally:
            # Shielded: the row must say what happened even when a shutdown cancelled us.
            with anyio.CancelScope(shield=True):
                try:
                    if hand_back:
                        await run(_scoped(lambda s: requeue(s, job_id, token)))
                    elif settle is not None:
                        status, outcome = settle
                        settled = await run(_scoped(
                            lambda s: finish(s, job_id, token, status=status, outcome=outcome)))
                        if settled and outcome in NO_KIND and job is not None and planned_kind is not None:
                            # The model gave no kind: the plan's workout type gives it (the module docstring).
                            landed = await run(_scoped(lambda s: _land_plan_kind(s, job, planned_kind)))
                            logger.info("shoe picked from the plan's workout type", job_id=job_id,
                                        outcome=outcome, rule_row=planned_kind.value, picked=landed)
                except Exception as exc:  # noqa: BLE001
                    logger.error("shoe pick job teardown failed", job_id=job_id, error=safe_text(exc),
                                 exc_info=loggable_traceback(exc))
        return True


#: The process-wide registry the app's lifespan starts and stops (one uvicorn worker, one loop).
SHOE_PICKS = ShoePickRegistry()
