"""``repredict_sessions``: a rule fix reaches the sessions still to come (the path's rules:
``traen.coach.write``)."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Engine, select

from traen.analytics.prediction.record import prediction_for_write
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.response.own_hr import within_reach
from traen.coach.write.revisions import latest_revision_prediction, plan_rev, session_content_of
from traen.coach.write.txn import (
    AnchorReader,
    ExecutedReader,
    PlanWriteError,
    Stamp,
    executed_in,
    lock_weeks,
    refuse_unstorable_reason,
    write_anchors,
    write_txn,
)
from traen.db.coach_models import PlanSession, new_write_id
from traen.db.scoped import get_plan_session
from traen.db.session import session_scope
from traen.plan.dates import session_date
from traen.plan.schema import PlannedSession
from traen.timezone import athlete_today, utc_stamp

#: Who a re-issued prediction's revision is by: no athlete and no Claude wrote it.
REPREDICT_AUTHOR = "system"


#: What of a prediction's analysis a rule decides and no anchor value moves: the class and how it
#: was reached. Loads, minutes of distance bouts, expected HR and output carry anchor values.
_RULE_KEYS = ("computed_class", "class_source", "resolution", "effective_intensity", "effective_by")

#: The share a record's load may move by, read again under its own inputs, before a rule moved it
#: (WORKLOG D255(b): a bout rated 6 carries about 0.75 of its old load and may keep its class).
_LOAD_TOLERANCE = 0.01


class RepredictOutcome(BaseModel):
    """One session whose prediction a repredict re-issues (or, dry, would)."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    date: date
    sport: str
    class_before: str | None
    class_after: str | None
    intensity_before: str | None = None
    intensity_after: str | None = None
    load_before: float | None
    load_after: float | None
    #: How many bouts carry the athlete's own expected heart rate.
    hr_bouts_before: int = 0
    hr_bouts_after: int = 0


class RepredictResult(BaseModel):
    """What :func:`repredict_sessions` found and did. ``sessions`` are the ones re-issued (dry:
    that would be); ``unchanged`` counts the candidates whose record already reads the same;
    ``done`` the candidates skipped because they already have their activity; ``failed`` those whose
    prediction fails under the current code, which keep their record."""

    sessions: list[RepredictOutcome]
    unchanged: int
    done: int
    failed: int = 0
    dry_run: bool
    write_id: str | None = None


def _rule_reading(record: dict | None) -> tuple:
    """What a record's rules decided: its status, its analysis's :data:`_RULE_KEYS` and its expected
    RPE labels."""
    record = record or {}
    analysis = record.get("analysis") or {}
    rpe = sorted((g.get("label"), g.get("low"), g.get("high")) for g in record.get("expected_rpe") or [])
    return (record.get("status"), tuple(analysis.get(k) for k in _RULE_KEYS), tuple(rpe))


def _reissue_under_own_inputs(model: PlannedSession, record: dict | None) -> dict | None:
    """``record``'s own anchors and zone sets read by today's rules: what the record would say had
    the current code issued it then. None when it holds no inputs (a "not predicted" record)."""
    inputs = (record or {}).get("inputs")
    if not inputs:
        return None
    anchors = {k: v.get("value") for k, v in (inputs.get("anchors") or {}).items()}
    zone_sets = {
        tuple(key.split("/", 1)): [{"name": z[0], "lower": z[1], "upper": z[2]} for z in zones]
        for key, zones in (inputs.get("zone_sets") or {}).items()
    }
    read_on = date.fromisoformat(inputs["read_on"]) if inputs.get("read_on") else None
    snapshot = AnchorSnapshot.from_values(anchors, zone_sets or None, read_on=read_on, build="repredict-check")
    return prediction_for_write(model, snapshot, failed=None)


def _rule_load(record: dict | None) -> float | None:
    """The record's load when its own inputs set it, else None: a load on an HR rung (``hr_*`` in its
    basis) reads the executed instrument and resting HR, which a record does not store, so a re-issue
    under its own inputs cannot reproduce it."""
    load = (record or {}).get("load") or {}
    if any(str(token).startswith("hr_") for token in load.get("basis") or ()):
        return None
    return load.get("tss")


def _load_moved(old: dict, again: dict) -> bool:
    """Whether a rule moved the load: read again under the record's own inputs, it differs by more than
    :data:`_LOAD_TOLERANCE` of itself (WORKLOG D255(b))."""
    before, after = _rule_load(old), _rule_load(again)
    return before is not None and after is not None and abs(after - before) > _LOAD_TOLERANCE * max(before, 1.0)


def _own_hr_bouts(record: dict | None, on: date) -> set[int]:
    """The bouts a record gives the athlete's own heart-rate range on the session's day, by their flattened order."""
    own = ((record or {}).get("inputs") or {}).get("own_hr")
    if not own or not within_reach(date.fromisoformat(own["fitted_for"]), on):
        return set()
    return {order for entry in record["expected_hr"] if entry["hr"]["basis"] == "own_rides_indoors"
            for order in entry["orders"]}


def _class_intensity_and_load(record: dict | None) -> tuple[str | None, str | None, float | None]:
    record = record or {}
    analysis, load = record.get("analysis") or {}, record.get("load") or {}
    return analysis.get("computed_class"), analysis.get("effective_intensity"), load.get("tss")


def repredict_sessions(
    engine: Engine,
    *,
    reason: str,
    read_anchors: AnchorReader,
    read_executed: ExecutedReader,
    dry_run: bool = False,
) -> RepredictResult:
    """Re-issue the prediction of every run, bike and swim session still to come whose record
    the current rules would issue differently: one revision each, its content unchanged, cut by
    :data:`REPREDICT_AUTHOR` under one write id, carrying a fresh record from one anchor read.

    Why it exists (2026-11-23, WORKLOG D170): a prediction is frozen on the revision that issued it
    (session stimulus W2c, the owner's D1 of 2026-10-03), so a fix to the rules that issue it never
    reached a session already planned: after the RPE fix, every easy run written before it kept
    reading tempo until its author rewrote it, and the fix looked as if it had not held. A record is
    never edited (``plan_revisions.prediction``); a session that has happened keeps the record it was
    scored against. So only a session dated today or later with no matched activity (the past/done
    guard's own test, ``past_guard``) is a candidate, and only one whose record, read again under its
    OWN stored anchors and zone sets by today's rules, decides differently (its class, how it was
    reached, its effective intensity, its expected RPE labels: :func:`_rule_reading`; or its load, by
    more than 1 %, where no HR rung set it: :func:`_load_moved`, WORKLOG D255), or whose bouts now
    have the athlete's own heart-rate range where they had none (:func:`_own_hr_bouts`, WORKLOG D307;
    a range that only moved is not one), is re-issued, with today's anchors: a threshold that changed
    since then moves such a session's planned load too. Each outcome names its class, effective
    intensity and load before and after. A
    changed anchor alone issues nothing, as D1 holds. A session with no record, or a "not predicted"
    one, gets one when it can now be predicted; a prediction that fails now never replaces a record
    (``failed``). A failed anchor read refuses the whole run. A stored session that no longer validates
    is skipped and counted with ``failed``.

    No push: no author changed the plan. A revision moves the session's
    token, so a caller holding the old one re-reads, as after any write. The page cache's data
    version moves with the write itself (``traen.pages.cache``). ``plan_history`` shows the
    revision with ``reason``.
    """
    from traen.coach.draft import stored_session  # draft imports this module

    refuse_unstorable_reason(reason, verb="repredict")
    today = athlete_today()
    with session_scope(engine) as s:
        rows = s.execute(
            select(PlanSession).where(PlanSession.sport.in_(("run", "bike", "swim"))).order_by(PlanSession.id)
        ).scalars().all()
        candidates: dict[str, tuple[date, PlannedSession, int, dict | None]] = {}
        invalid = 0
        for row in rows:
            try:
                on = session_date(row.iso_week, str(row.day))
            except ValueError:
                continue
            if on < today:
                continue
            try:
                model = stored_session(row)
            except ValidationError:
                invalid += 1
                continue
            candidates[row.id] = (on, model, row.revision, latest_revision_prediction(s, row.id))
        done = set(executed_in(s, read_executed)({sid: c[0] for sid, c in candidates.items()}))
        done &= set(candidates)
    live = {sid: c for sid, c in candidates.items() if sid not in done}
    anchor_read = write_anchors(read_anchors, [c[1] for c in live.values()])
    if anchor_read.failed is not None:
        raise PlanWriteError(f"repredict refused: the anchor read failed ({anchor_read.failed}). Nothing was written.")

    fresh: dict[str, dict] = {}
    outcomes: list[RepredictOutcome] = []
    failed = invalid
    for sid, (on, model, _revision, old) in live.items():
        new = anchor_read.prediction(model, on)()
        if new is None or new.get("status") != "predicted":
            failed += new is not None  # a prediction that fails now never replaces a record
            continue
        if old is not None and old.get("status") == "predicted":
            # A rule changed only where the old record's own inputs now read differently: a moved
            # anchor alone issues nothing (D1), however much it moves the load or the expected HR.
            again = _reissue_under_own_inputs(model, old)
            if again is None or again.get("status") != "predicted" or (
                _rule_reading(again) == _rule_reading(old)
                and not _load_moved(old, again) and not _own_hr_bouts(new, on) - _own_hr_bouts(old, on)
            ):
                continue
        fresh[sid] = new
        (cb, ib, lb), (ca, ia, la) = _class_intensity_and_load(old), _class_intensity_and_load(new)
        outcomes.append(RepredictOutcome(
            session_id=sid, date=on, sport=model.sport, class_before=cb, class_after=ca, intensity_before=ib,
            intensity_after=ia, load_before=lb, load_after=la, hr_bouts_before=len(_own_hr_bouts(old, on)),
            hr_bouts_after=len(_own_hr_bouts(new, on)),
        ))
    outcomes.sort(key=lambda o: (o.date, o.session_id))
    unchanged = len(live) - len(fresh) - (failed - invalid)
    if dry_run or not fresh:
        return RepredictResult(sessions=outcomes, unchanged=unchanged, done=len(done), failed=failed, dry_run=dry_run)

    with write_txn(engine, conflict=(
        "CONFLICT: another write to a session this repredict names landed first, so nothing was written. "
        "Run traen db repredict again."
    )) as s:
        stamp = Stamp(author=REPREDICT_AUTHOR, reason=reason, write_id=new_write_id())
        lock_weeks(s, (), list(fresh))
        # Under the locks: a session written, removed or matched since the first read is left as it is now.
        moved_on = set(executed_in(s, read_executed)({sid: live[sid][0] for sid in fresh}))
        written: list[RepredictOutcome] = []
        for outcome in outcomes:
            row = get_plan_session(s, outcome.session_id)
            if row is None or row.revision != live[outcome.session_id][2] or outcome.session_id in moved_on:
                continue
            row.revision += 1
            row.updated_at = utc_stamp()
            plan_rev(s, "session", row.id, row.revision, session_content_of(row), stamp,
                      prediction=fresh[outcome.session_id])
            written.append(outcome)
    return RepredictResult(
        sessions=written, unchanged=unchanged, done=len(done), failed=failed, dry_run=False,
        write_id=stamp.write_id if written else None,
    )
