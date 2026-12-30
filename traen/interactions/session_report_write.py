"""The post-session record's write — one upsert for every surface.

Three surfaces write a record (the dashboard form, ``record_session_report``, and
``log_activity`` for the session it creates) and **none of them picks a store**:
there is one upsert, and whether the raw is manual or device-synced is this module's
problem, not the surface's. The reads are ``traen.interactions.session_report``.

**No question is minted here.** A form on a session the athlete has just opened
is the same affordance as the comment box and the completion toggle: nothing
appears unbidden, and a skipped record produces no follow-up ask.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.models import RawActivity
from traen.db.scoped import bound_lock_wait
from traen.db.session_report_models import SessionReport
from traen.interactions.input_log import APP, note_input
from traen.interactions.session_report import (
    ReportContradicts,
    SessionReportError,
    build_view,
    raw_for_key,
    report_for_raw,
)
from traen.schemas.session_report import SessionReportPatch, SessionReportView

#: The record's word fields: the three a self-report's payload also holds (and a recording's
#: result may hold a carried copy of), as against the fuelling fields only a record has.
_WORD_FIELDS = frozenset({"session_rpe", "feel", "notes"})
#: The record's fields that hold the athlete's own words.
_TEXT_FIELDS = ("notes", "gi_note", "fuelling_note")


def _blank_patch_clears_the_manual_raw(raw: RawActivity, patch: SessionReportPatch) -> bool:
    """Is an all-null patch against no record a CLEAR rather than a blank form?

    A manual log can carry RPE / feel / notes in its own payload before any
    record exists (``log_activity`` wrote them there), and the record mirrors
    into it. An explicit null on one of those fields, when the payload holds a
    value, is the athlete clearing it — the no-create guard must let it through
    or a logged RPE becomes impossible to retract. A device raw's own payload
    holds none of these; a copy its RESULT carries from a superseded self-report
    is the other clear a blank patch can be (``traen.sync.manual.carried_words``,
    which ``put_session_report`` asks first).
    """
    if raw.provider != "manual" or raw.superseded_by is not None:
        return False
    from traen.schemas.manual_activity import ManualActivityLog

    log = ManualActivityLog.model_validate(raw.raw_data)
    held = {"session_rpe": log.rpe, "feel": log.feel, "notes": log.notes}
    return any(held[name] is not None for name in patch.model_fields_set if name in held)


def _all_out_leaves_nothing(report: SessionReport, assignments: dict) -> dict:
    """``assignments``, with a stored reserve cleared when this write says ``all_out``: the later word
    wins. One that names a reserve above 0 on an all-out part says two things at once, and is refused."""
    left = {"effort_label": report.effort_label, "minutes_in_reserve": report.minutes_in_reserve} | assignments
    if left["effort_label"] != "all_out" or not left["minutes_in_reserve"]:
        return assignments
    if assignments.get("minutes_in_reserve"):
        raise ReportContradicts("all_out means nothing was left: give another effort_label, or no minutes_in_reserve")
    return assignments | {"minutes_in_reserve": None}


def put_session_report(
    db: Session,
    activity_key: str,
    patch: SessionReportPatch,
    *,
    source: str,
    updated_by: str | None = None,
) -> SessionReportView | None:
    """Upsert one athlete's account of one session.

    ``source`` names the surface that writes, which every caller states (``input_log.APP`` for the
    dashboard, the calling surface for a tool): it says who ENTERED the record and is stamped on
    creation only; a later write never rewrites it (the agent design's G2: a daily relaying a
    check-in answer into a report the athlete typed on the dashboard does not relabel it).
    ``updated_by`` (default: ``source``) names the latest writer that created the record or changed a
    value, and such a write by the app (``input_log.APP``) is noted as the athlete's input; one that changed their
    words, not a rating alone, is stamped ``words_at``.

    Fields the caller mentioned are written; fields it did not are left alone;
    an explicit ``null`` clears. Does not commit — the caller's session does.

    **A patch that carries no value must not CREATE a row.** A dashboard
    autosaving an untouched form would otherwise mint a blank record on every
    session the athlete merely opened, and those phantom rows land straight in
    the adoption counters this gap is measured by (§8.4). The guard is on
    *blankness* (:meth:`SessionReportPatch.is_blank`), not on *emptiness*: the
    first cut tested ``is_empty`` — "no field mentioned" — and no client sent
    that shape. Both real writers serialised every field they own on every save
    (the card still does), so a blank strength tail on the completed-click and a
    blank card autosave arrived as explicit nulls, and four of production's first six
    records were minted that way. Against an EXISTING record the same nulls are clears and
    are written, because that is the athlete saying so — and so are nulls that
    clear a value a manual log already holds in its own payload
    (:func:`_blank_patch_clears_the_manual_raw`), which is the one case a blank
    patch with no record is a clear and not a form. Returns ``None`` when there
    is nothing to show.

    **The manual mirror writes only the fields the caller actually mentioned**
    (``session_rpe``, ``feel``, ``notes``). Running it on every field broke the tri-state
    contract the patch model exists to provide: a notes-only patch against a manual
    activity logged at RPE 8 passed ``None`` down and rewrote the row to no RPE,
    dropping its load from 64 to the 35 sport-default. An explicit null still
    clears, because that is the athlete saying so.

    **On a recording, a word field the patch mentions takes over from a carried copy.**
    A device row may hold an RPE, feel or notes carried from a self-report it superseded,
    when no record had them (``strength_capture.apply_strength_capture``). Writing that field
    here — a value or a clear — releases the copy (``traen.sync.manual.carried_words`` /
    ``release_carried_words``), and a CLEAR of it is a write even with no record yet: it
    leaves a record row with the field empty, which also ends the rating resolver's read of
    the carried RPE.

    **Its locks, in the order of** ``traen.db.locks``: a recording's raw before its record
    whenever the write may race a sync (a release, or a recording's first record:
    ``traen.sync.manual.lock_recording``); a self-report's plan week before its record whenever
    the mirror may retransform it (``traen.sync.plan_match.lock_plan_week``).
    """
    from traen.sync.manual import (
        carried_words,
        lock_recording,
        mirror_report_into_manual_raw,
        release_carried_words,
    )
    from traen.sync.plan_match import lock_plan_week, self_report_day
    from traen.timezone import athlete_zone

    raw = raw_for_key(db, activity_key)
    if raw.provider == "manual" and raw.superseded_by is None and patch.model_fields_set & _WORD_FIELDS:
        # A sync may supersede the self-report while this waits for its week, and moves its record
        # onto the recording under that lock: so the raw is read again under it, and a superseded one
        # hands the write to its recording (`raw_for_key`, BH-12). That path takes the recording's raw,
        # which the sync takes before the week, so the week is taken in a savepoint and let go (rolled
        # back) before the switch; a self-report still live keeps it to the commit. The wait's bound is
        # set before the savepoint, whose rollback would undo it; a self-report deleted meanwhile is gone.
        bound_lock_wait(db)
        with db.begin_nested() as week:
            lock_plan_week(db, self_report_day(raw, athlete_zone()))
            raw = db.execute(
                select(RawActivity).where(RawActivity.id == raw.id).execution_options(populate_existing=True)
            ).scalar_one_or_none()
            if raw is None or raw.superseded_by is not None:
                week.rollback()
        if raw is None:
            raise SessionReportError(f"no activity with key {activity_key!r}")
        if raw.superseded_by is not None:
            raw = raw_for_key(db, activity_key)
    # Asked before the record is read or written: when it finds a carried copy it takes the
    # recording raw's lock, and the sync takes that lock before the record.
    carried = carried_words(db, raw, frozenset(patch.model_fields_set) & _WORD_FIELDS)
    report = report_for_raw(db, raw.id)
    if report is None:
        if patch.is_blank() and not carried and not _blank_patch_clears_the_manual_raw(raw, patch):
            return None
        if raw.provider == "garmin" and not carried:
            # A recording's first record: its raw first, as the sync takes it, and look again
            # under the lock — a sync may just have re-pointed a self-report's record onto it.
            lock_recording(db, raw)
            report = report_for_raw(db, raw.id)
    created = report is None
    if report is None:
        report = SessionReport(raw_activity_id=raw.id, source=source)
        db.add(report)
    elif patch.is_empty():
        return build_view(db, raw, report)

    assignments = _all_out_leaves_nothing(report, patch.assignments())
    changed = created or bool(carried) or any(getattr(report, name) != value for name, value in assignments.items())
    if changed:
        # Only a write that changes something names its writer: a stamp alone would move
        # ``updated_at`` and list the record as written again.
        report.updated_by = updated_by or source
        if report.updated_by == APP and any(
                assignments.get(name) and assignments[name] != getattr(report, name) for name in _TEXT_FIELDS):
            report.words_at = func.clock_timestamp()
    for name, value in assignments.items():
        setattr(report, name, value)
    db.flush()
    if carried:
        release_carried_words(db, raw, carried)

    # All three subjective fields the manual payload also carries, and the SET of
    # names the caller mentioned — so an explicit null clears the raw as well as
    # the record. Mirroring RPE alone let a cleared feel/notes survive on the
    # RawActivity, and `execution.py` falls back to the activity whenever the
    # record's field is null, so the old value reappeared downstream.
    mirrored = patch.model_fields_set & _WORD_FIELDS
    if mirrored:
        mirror_report_into_manual_raw(
            db, raw,
            session_rpe=report.session_rpe, feel=report.feel, notes=report.notes,
            fields=frozenset(mirrored),
        )
        db.flush()
    if changed and report.updated_by == APP:
        note_input(db, "report", report.id)
    return build_view(db, raw, report)
