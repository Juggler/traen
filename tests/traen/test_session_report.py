"""The post-session record — the store, and the durability claim it rests on.

Every claim in gap 9's spec about WHY this table is keyed on ``raw_activity_id``
is asserted here, including the negative control: a retransform-survival test
that never checks the ``ActivityResult`` id actually moved would pass for the
wrong reason on a pipeline that stopped rebuilding.
"""

from __future__ import annotations

import datetime as dt
import uuid as _uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from tests.traen.activity_fixtures import add_activity, add_raw
from traen.db.coach import seed_athlete
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete
from traen.db.interactions_models import Question
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import session_scope
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.interactions.input_log import APP
from traen.interactions.session_report import SessionReportError, get_session_report
from traen.interactions.session_report_write import put_session_report
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.session_report import SessionReportPatch
from traen.sync.manual import delete_manual_activity, log_manual_activity
from traen.sync.service import SyncService
from traen.sync.session_reports import repoint_session_reports

OTHER = _uuid.UUID("00000000-0000-0000-0000-0000000000cc")


@pytest.fixture(autouse=True)
def _utc_zone(monkeypatch):
    """A reported `start_time` is athlete-LOCAL and converts through the process
    zone; the 07:00 reports below must meet the 07:00Z device row on any host,
    so pin UTC (the conversion itself is covered in test_manual_activity)."""
    import traen.timezone as tz

    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)


def _manual(session, **kw) -> str:
    base = dict(
        sport="run", title="Trail run", date=dt.date(2026, 7, 9),
        duration_minutes=60, source="chat",
    )
    base.update(kw)
    return log_manual_activity(session, ManualActivityLog.model_validate(base)).activity_key


def _garmin(session, key="g-1", sport=SportType.RUN, minutes=60) -> str:
    """A device row: raw payload is Garmin's, and nothing writes ActivityResult.rpe."""
    add_activity(session, dt.datetime(2026, 7, 9, 7, 0, tzinfo=dt.timezone.utc), sport=sport, minutes=minutes, key=key,
                 raw_data={"activityId": key, "activityName": "Morning Run"})
    return key


# ── the durability claim ─────────────────────────────────────────────────────


def test_report_survives_a_retransform_AND_the_activity_id_actually_moved(engine):
    """The whole reason the table is keyed on raw_activity_id.

    The negative control is the point: `_transform_raw` deletes the
    ActivityResult and inserts a fresh one, so a record keyed on `.id` would be
    orphaned. Asserting only "the record is still there" would pass on a
    pipeline that had stopped rebuilding, proving nothing.
    """
    with session_scope(engine) as s:
        key = _manual(s, rpe=6)
        put_session_report(s, key, SessionReportPatch(session_rpe=7, feel=4, notes="legs heavy"), source=APP)
    with session_scope(engine) as s:
        before = s.execute(select(ActivityResult.id)).scalar_one()

    with session_scope(engine) as s:
        s.execute(update(RawActivity).values(processed=False))
    with session_scope(engine) as s:
        assert SyncService(s).retransform() == {"transformed": 1, "transform_failed": 0}

    with session_scope(engine) as s:
        after = s.execute(select(ActivityResult.id)).scalar_one()
        assert after != before, "the negative control failed: the result row did not get rebuilt"
        view = get_session_report(s, key)
        assert view is not None
        assert (view.session_rpe, view.feel, view.notes) == (7, 4, "legs heavy")


def test_words_at_moves_with_what_the_athlete_writes_in_the_app_and_with_nothing_else(engine):
    """What a look between two reviews goes by (``traen.coach.events``): not a rating, not the same note sent again
    beside one, not a note cleared, and not what a coach recorded."""
    def written(patch: SessionReportPatch, source: str = APP) -> dt.datetime | None:
        with session_scope(engine) as s:
            put_session_report(s, key, patch, source=source)
        with session_scope(engine) as s:
            return s.execute(select(SessionReport.words_at)).scalar_one()

    with session_scope(engine) as s:
        key = _garmin(s)
    assert written(SessionReportPatch(notes="a coach's note"), "chat") is None
    assert written(SessionReportPatch(session_rpe=8)) is None
    first = written(SessionReportPatch(notes="legs heavy"))
    assert first is not None
    assert written(SessionReportPatch(session_rpe=9, notes="legs heavy")) == first
    assert written(SessionReportPatch(notes=None)) == first
    assert written(SessionReportPatch(gi_note="side stitch")) > first


def test_report_survives_a_resync_that_rewrites_raw_data(engine):
    """A re-sync UPDATEs raw_activities in place, so the key holds."""
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=8), source=APP)
    with session_scope(engine) as s:
        raw = s.execute(select(RawActivity)).scalar_one()
        raw.raw_data = {"activityId": key, "activityName": "Morning Run", "extra": "rewritten"}
        raw.processed = False
    with session_scope(engine) as s:
        assert get_session_report(s, key).session_rpe == 8


# ── the device-session hole this gap exists to close ────────────────────────


def test_a_device_session_can_carry_a_record_and_leaves_activity_rpe_alone(engine):
    """Gap 9's mechanism: ActivityResult.rpe is re-derived from the raw, and a
    Garmin raw has no place for the athlete's RPE. The record does, and it does
    not pretend the device measured it."""
    with session_scope(engine) as s:
        key = _garmin(s)
        view = put_session_report(s, key, SessionReportPatch(session_rpe=9, notes="brutal"), source=APP)
        assert view.session_rpe == 9
    with session_scope(engine) as s:
        activity = s.execute(select(ActivityResult)).scalar_one()
        assert activity.rpe is None and activity.workout_rpe is None
        assert get_session_report(s, key).notes == "brutal"


def test_a_manual_report_mirrors_its_rpe_into_the_frozen_payload(engine):
    """The record is the authority; the raw is its projection, so the pure load
    ladder replays it through a retransform."""
    with session_scope(engine) as s:
        key = _manual(s)  # no rpe -> sport_default
    with session_scope(engine) as s:
        activity = s.execute(select(ActivityResult)).scalar_one()
        assert activity.rpe is None
        default_load = activity.load_score

    with session_scope(engine) as s:
        put_session_report(s, key, SessionReportPatch(session_rpe=8), source=APP)
    with session_scope(engine) as s:
        raw = s.execute(select(RawActivity)).scalar_one()
        assert ManualActivityLog.model_validate(raw.raw_data).rpe == 8
        activity = s.execute(select(ActivityResult)).scalar_one()
        assert activity.rpe == 8
        assert activity.load_score != default_load  # the rpe rung now applies
        assert activity.workout_rpe is None  # still never the device column


def test_an_explicit_coach_load_is_not_re_derived_by_a_later_report(engine):
    """Ladder rung 1 outranks the RPE rung: clearing a number somebody chose on
    purpose would be a silent overwrite."""
    with session_scope(engine) as s:
        key = _manual(s, load_score=77.0, load_basis="explicit")
        put_session_report(s, key, SessionReportPatch(session_rpe=3), source=APP)
    with session_scope(engine) as s:
        assert s.execute(select(ActivityResult)).scalar_one().load_score == 77.0


# ── supersession: the record MOVES, and is never deleted ────────────────────

_GARMIN_RUN = {
    "activityId": "g-run-1",
    "activityName": "Easy Run",
    "startTimeGMT": "2026-07-09 07:00:00",
    "activityType": {"typeKey": "running"},
    "duration": 3600.0,
    "averageHR": 140.0,
}


def _sync_garmin(session, raw_data: dict) -> None:
    SyncService(session).transform_one(add_raw(session, key=str(raw_data["activityId"]), raw_data=raw_data,
                                               processed=False))


def test_a_record_is_repointed_when_a_device_sync_supersedes_the_self_report(engine):
    """Device data wins on MEASUREMENTS. It does not supersede what the athlete
    said, so the record moves onto the surviving raw rather than vanishing with
    the self-report that no longer produces a result."""
    with session_scope(engine) as s:
        key = _manual(s, sport="run", title="Easy run", start_time=dt.time(7, 0), rpe=3)
        put_session_report(s, key, SessionReportPatch(session_rpe=4, notes="easy, felt fine"), source=APP)

    with session_scope(engine) as s:
        _sync_garmin(s, _GARMIN_RUN)

    with session_scope(engine) as s:
        # one activity, and it is the device's
        activity = s.execute(select(ActivityResult)).scalar_one()
        assert activity.generated_by == "sync"
        # the record followed it, and nothing was deleted
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1
        view = get_session_report(s, "g-run-1")
        assert view is not None and view.session_rpe == 4 and view.notes == "easy, felt fine"


def test_a_record_on_the_device_row_and_one_on_the_self_report_merge(engine):
    """The athlete filled both, BEFORE supersession ran.

    They merge onto the device row field by field, the latest write winning, and a
    field only the self-report's record holds is not lost with it (BH-12: the manual
    one used to be left behind on a raw no read reaches). The manual one stays on its
    own raw — still theirs, never removed. Exercised as a unit rather than through a
    sync (``tests/traen/test_manual_supersession.py`` does that).
    """
    with session_scope(engine) as s:
        manual_key = _manual(s, sport="run", title="Easy run", start_time=dt.time(7, 0), rpe=3)
        put_session_report(s, manual_key, SessionReportPatch(session_rpe=5, notes="from the manual log"), source=APP)
    with session_scope(engine) as s:  # a later transaction: the later write
        device_key = _garmin(s, key="g-run-1")
        put_session_report(s, device_key, SessionReportPatch(notes="from the device row"), source=APP)

    with session_scope(engine) as s:
        device = s.execute(
            select(ActivityResult)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider == "garmin")
        ).scalar_one()
        manual_raws = [
            r for r in s.execute(select(RawActivity)).scalars().all() if r.provider == "manual"
        ]
        repoint_session_reports(s, device, manual_raws)

    with session_scope(engine) as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 2
        merged = get_session_report(s, "g-run-1")
        assert (merged.notes, merged.session_rpe) == ("from the device row", 5)
        assert get_session_report(s, manual_key).notes == "from the manual log"


# ── partial records are first-class ─────────────────────────────────────────


def test_a_single_field_record_round_trips_and_an_empty_patch_is_a_no_op(engine):
    with session_scope(engine) as s:
        key = _garmin(s)
        view = put_session_report(s, key, SessionReportPatch(notes="just a note"), source=APP)
        assert view.notes == "just a note" and view.session_rpe is None
        # An autosaving form must not fail on an untouched patch.
        again = put_session_report(s, key, SessionReportPatch(), source=APP)
        assert again.notes == "just a note"


# ── review regressions: the tri-state contract, kept end to end ─────────────


@pytest.mark.parametrize(
    "patch",
    [
        SessionReportPatch(notes="notes only"),
        SessionReportPatch(feel=3),
        SessionReportPatch(),
        SessionReportPatch(carbs_g=40),
    ],
    ids=["notes-only", "feel-only", "empty", "fuelling-only"],
)
def test_a_patch_that_does_not_mention_rpe_never_disturbs_the_manual_rpe(engine, patch):
    """The mirror ran on EVERY patch, so a notes-only write passed None down and
    rewrote a manual activity from RPE 8 / load 60 to no RPE / load 35 — a silent
    loss of athlete-provided data, and a violation of the contract the patch
    model exists to provide."""
    with session_scope(engine) as s:
        key = _manual(s, rpe=8)
    with session_scope(engine) as s:
        before = s.execute(select(ActivityResult)).scalar_one()
        assert (before.rpe, before.load_score) == (8, 60.0)

    with session_scope(engine) as s:
        put_session_report(s, key, patch, source=APP)

    with session_scope(engine) as s:
        after = s.execute(select(ActivityResult)).scalar_one()
        assert (after.rpe, after.load_score) == (8, 60.0)


def test_an_explicit_null_DOES_clear_the_manual_rpe(engine):
    """The other half of tri-state: absent is untouched, null is the athlete
    saying so."""
    with session_scope(engine) as s:
        key = _manual(s, rpe=8)
        put_session_report(s, key, SessionReportPatch(session_rpe=None), source=APP)
    with session_scope(engine) as s:
        after = s.execute(select(ActivityResult)).scalar_one()
        assert after.rpe is None and after.load_score == 35.0  # sport default


@pytest.mark.parametrize("field, first, cleared", [("feel", 4, None), ("notes", "sore calf", None)])
def test_setting_then_clearing_feel_or_notes_clears_the_raw_too(engine, field, first, cleared):
    """Set-then-clear, both fields, end to end.

    Only RPE was mirrored, so clearing feel or notes updated the record and left
    the RawActivity payload holding the old value. That is not a cosmetic
    mismatch: `execution.py` falls back to the activity whenever the record's
    field is null, so the value the athlete had just deleted reappeared
    downstream — visible again in the very surface they cleared it from.
    """
    with session_scope(engine) as s:
        key = _manual(s, rpe=7)
        put_session_report(s, key, SessionReportPatch(**{field: first}), source=APP)
    with session_scope(engine) as s:
        raw = s.execute(select(RawActivity)).scalar_one()
        assert getattr(ManualActivityLog.model_validate(raw.raw_data), field) == first

    with session_scope(engine) as s:
        put_session_report(s, key, SessionReportPatch(**{field: cleared}), source=APP)

    with session_scope(engine) as s:
        raw = s.execute(select(RawActivity)).scalar_one()
        assert getattr(ManualActivityLog.model_validate(raw.raw_data), field) is None
        assert getattr(get_session_report(s, key), field) is None
        # The clear touched ONE field. RPE was never mentioned, so the load the
        # athlete's effort earned must be exactly where it was.
        activity = s.execute(select(ActivityResult)).scalar_one()
        assert (activity.rpe, activity.load_score) == (7, 50.0)


def test_an_empty_patch_creates_NO_row(engine):
    """It returned a blank view and minted a row, so a dashboard autosaving an
    untouched form would stamp a phantom record on every session merely opened —
    straight into the adoption counters this gap is measured by."""
    with session_scope(engine) as s:
        key = _garmin(s)
        assert put_session_report(s, key, SessionReportPatch(), source=APP) is None
    with session_scope(engine) as s:
        assert s.execute(select(SessionReport)).scalars().all() == []


@pytest.mark.parametrize(
    "patch",
    [
        # The strength completed-toggle and the card's autosave: every field the
        # form owns, serialised as an explicit null when blank.
        SessionReportPatch(session_rpe=None, feel=None, notes=None),
        # The card with fuelling offered (a session past the 60-minute boundary).
        SessionReportPatch(
            session_rpe=None, feel=None, notes=None,
            carbs_g=None, fluid_ml=None, sodium_mg=None, gi_severity=None, gi_note=None,
        ),
    ],
    ids=["three-field-form", "fuelling-offered-form"],
)
def test_a_BLANK_patch_in_the_clients_wire_shape_creates_NO_row(engine, patch):
    """The phantom rows production actually minted. `is_empty` guarded a shape no
    client sends — both real writers mention every field on every save, so an
    untouched form arrives as explicit nulls, passed the guard, and created a
    record with nothing in it: four of the first six rows in production."""
    assert not patch.is_empty() and patch.is_blank()
    with session_scope(engine) as s:
        key = _garmin(s)
        assert put_session_report(s, key, patch, source=APP) is None
    with session_scope(engine) as s:
        assert s.execute(select(SessionReport)).scalars().all() == []


def test_a_zero_is_a_value_and_NOT_blank(engine):
    """The blank test must be identity with None: a zero GI score or a zero
    intake is a real answer, and a truthiness check would drop exactly the
    "took nothing, felt nothing" record that is most worth having."""
    assert not SessionReportPatch(gi_severity=0).is_blank()
    with session_scope(engine) as s:
        key = _garmin(s)
        view = put_session_report(s, key, SessionReportPatch(gi_severity=0, carbs_g=0), source=APP)
        assert view is not None and view.fuelling.gi_severity == 0
    with session_scope(engine) as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1


def test_a_null_that_clears_a_logged_manual_rpe_is_a_clear_not_a_blank_form(engine):
    """The case the first cut of the guard broke: a manual log carries its RPE
    in its own payload before any record exists, so `{session_rpe: null}`
    against it retracts a real value. It must write — the record appears with
    the null, and the mirror clears the raw — while the same patch against a
    device raw (which holds nothing) stays a no-op."""
    with session_scope(engine) as s:
        key = _manual(s, rpe=8)
        view = put_session_report(s, key, SessionReportPatch(session_rpe=None), source=APP)
        assert view is not None and view.session_rpe is None
    with session_scope(engine) as s:
        assert s.execute(select(ActivityResult)).scalar_one().rpe is None
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1
    # A manual log that never carried a value: the same null is a blank form.
    with session_scope(engine) as s:
        key = _manual(s, date=dt.date(2026, 7, 10))
        cleared = SessionReportPatch(session_rpe=None, feel=None, notes=None)
        assert put_session_report(s, key, cleared, source=APP) is None
    with session_scope(engine) as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1


def test_explicit_nulls_still_CLEAR_an_existing_record(engine):
    """The other half of the guard: the same all-null patch against a record
    that exists is the athlete clearing it, and must be written, not skipped."""
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=7, feel=4, notes="kept"), source=APP)
        view = put_session_report(s, key, SessionReportPatch(session_rpe=None, feel=None, notes=None), source=APP)
        assert view is not None
        assert (view.session_rpe, view.feel, view.notes) == (None, None, None)
    with session_scope(engine) as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1


def test_an_empty_patch_returns_an_EXISTING_record_untouched(engine):
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(notes="kept"), source=APP)
        view = put_session_report(s, key, SessionReportPatch(), source=APP)
        assert view is not None and view.notes == "kept"
    with session_scope(engine) as s:
        assert len(s.execute(select(SessionReport)).scalars().all()) == 1


def test_a_write_that_changes_nothing_leaves_the_record_as_it_was(engine):
    """The same values again, from another writer, stamped that writer the latest one: the UPDATE
    moved ``updated_at`` and listed the record as written again (``list_interactions``' window, and
    the word flags over it). A write that changes nothing writes nothing."""
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=7, notes="calf tight"), source=APP)
    with session_scope(engine) as s:
        before = s.execute(select(SessionReport.updated_at, SessionReport.updated_by)).one()
    with session_scope(engine) as s:
        view = put_session_report(s, key, SessionReportPatch(session_rpe=7, notes="calf tight"), source="mcp")
        assert view.updated_by == APP
    with session_scope(engine) as s:
        assert s.execute(select(SessionReport.updated_at, SessionReport.updated_by)).one() == before


def test_zero_intake_keeps_its_rate(engine):
    """0 is a real answer — "I took nothing on a four-hour ride" is the single
    most informative fuelling record there is. Truthiness checks turned it into
    a missing rate, which would drop exactly those sessions out of any median and
    bias observed intake upward."""
    with session_scope(engine) as s:
        key = _garmin(s, minutes=240)
        view = put_session_report(
            s, key, SessionReportPatch(carbs_g=0, fluid_ml=0, sodium_mg=0, gi_severity=0), source=APP
        )
    assert view.fuelling is not None
    assert view.fuelling.carbs_g == 0 and view.fuelling.carbs_g_per_h == 0.0
    assert view.fuelling.fluid_ml == 0 and view.fuelling.fluid_ml_per_h == 0.0
    # All three quantities carry a rate. Sodium had only a total, which is not
    # comparable across sessions of different length.
    assert view.fuelling.sodium_mg == 0 and view.fuelling.sodium_mg_per_h == 0.0
    assert view.fuelling.gi_severity == 0


def test_every_intake_quantity_reads_as_a_rate(engine):
    with session_scope(engine) as s:
        key = _garmin(s, minutes=120)
        view = put_session_report(
            s, key, SessionReportPatch(carbs_g=150, fluid_ml=1500, sodium_mg=900), source=APP
        )
    assert view.fuelling.carbs_g_per_h == 75.0
    assert view.fuelling.fluid_ml_per_h == 750.0
    assert view.fuelling.sodium_mg_per_h == 450.0


def test_an_explicit_null_clears_while_an_absent_field_is_left_alone(engine):
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=7, feel=4), source=APP)
        # feel absent -> untouched; session_rpe explicitly null -> cleared
        view = put_session_report(s, key, SessionReportPatch(session_rpe=None), source=APP)
        assert view.feel == 4
        assert view.session_rpe is None


def test_an_unknown_activity_key_is_refused(engine):
    with session_scope(engine) as s:
        with pytest.raises(SessionReportError, match="no activity with key"):
            put_session_report(s, "nope", SessionReportPatch(session_rpe=5), source=APP)


# ── the fuelling half ───────────────────────────────────────────────────────


def test_fuelling_rates_are_derived_and_the_band_is_context_not_a_verdict(engine):
    with session_scope(engine) as s:
        key = _garmin(s, minutes=240)  # 4 h
        view = put_session_report(s, key, SessionReportPatch(carbs_g=240, fluid_ml=3000, gi_severity=2), source=APP)
    assert view.fuelling.carbs_g_per_h == 60.0
    assert view.fuelling.fluid_ml_per_h == 750.0
    assert view.fuelling.band == "high"
    # No verdict anywhere in the rendered payload.
    rendered = str(view.model_dump())
    for word in ("enough", "target", "compliance", "under-fuelled", "should"):
        assert word not in rendered.lower()


def test_no_fuelling_block_when_nothing_was_recorded(engine):
    with session_scope(engine) as s:
        key = _garmin(s, minutes=240)
        view = put_session_report(s, key, SessionReportPatch(session_rpe=5), source=APP)
    assert view.fuelling is None


# ── the database refuses what the schema refuses ────────────────────────────


@pytest.mark.parametrize(
    "column,value",
    [("session_rpe", 0), ("session_rpe", 11), ("feel", 0), ("feel", 6),
     ("gi_severity", -1), ("gi_severity", 11), ("carbs_g", -1.0),
     ("effort_label", "easy"), ("minutes_in_reserve", -1), ("minutes_in_reserve", 601)],
)
def test_every_check_rejects_its_violation_at_the_database(engine, column, value):
    """Bounds live in Pydantic AND in the schema; the second is what makes the
    first a convenience rather than the only guard."""
    with session_scope(engine) as s:
        key = _garmin(s)
        raw_id = s.execute(
            select(RawActivity.id).where(RawActivity.provider_activity_id == key)
        ).scalar_one()
    with pytest.raises(IntegrityError):
        with session_scope(engine) as s:
            s.add(SessionReport(raw_activity_id=raw_id, source="chat", **{column: value}))


def test_source_is_constrained(engine):
    with session_scope(engine) as s:
        key = _garmin(s)
        raw_id = s.execute(
            select(RawActivity.id).where(RawActivity.provider_activity_id == key)
        ).scalar_one()
    with pytest.raises(IntegrityError):
        with session_scope(engine) as s:
            s.add(SessionReport(raw_activity_id=raw_id, source="somewhere_else"))


def test_one_record_per_activity(engine):
    with session_scope(engine) as s:
        key = _garmin(s)
        raw_id = s.execute(
            select(RawActivity.id).where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        s.add(SessionReport(raw_activity_id=raw_id, source="chat", session_rpe=5))
    with pytest.raises(IntegrityError):
        with session_scope(engine) as s:
            s.add(SessionReport(raw_activity_id=raw_id, source="chat", session_rpe=6))


# ── the budget claim, made structural ───────────────────────────────────────


def test_filing_a_record_mints_no_question(engine):
    """The record spends no asking budget because it never enters a queue.
    A Question here would make it an inbox item under another name."""
    with session_scope(engine) as s:
        key = _garmin(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=7, notes="x"), source=APP)
    with session_scope(engine) as s:
        assert s.execute(select(Question)).scalars().all() == []


# ── deleting the activity keeps the athlete's words, and says so ───────────
# (the behaviour's own tests: tests/traen/test_session_report_detach.py)


def test_deleting_a_logged_activity_echoes_the_record_it_kept(engine):
    with session_scope(engine) as s:
        key = _manual(s)
        put_session_report(s, key, SessionReportPatch(session_rpe=6, notes="mistake", carbs_g=30), source=APP)
    with session_scope(engine) as s:
        summary = delete_manual_activity(s, key)
    echo = summary["detached_session_report"]
    assert echo["session_rpe"] == 6 and echo["had_notes"] is True and echo["had_fuelling"] is True
    with session_scope(engine) as s:
        report = s.execute(select(SessionReport)).scalar_one()
        assert report.raw_activity_id is None and report.notes == "mistake"


# ── RLS ─────────────────────────────────────────────────────────────────────


def test_records_are_isolated_per_athlete(engine):
    with use_athlete(OTHER):
        with session_scope(engine) as s:
            if s.get(Athlete, OTHER) is None:
                s.add(Athlete(id=OTHER, name="other"))
        seed_athlete(engine)

    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        key = _garmin(s, key="g-default")
        put_session_report(s, key, SessionReportPatch(notes="mine"), source=APP)
    with use_athlete(OTHER), session_scope(engine) as s:
        key = _garmin(s, key="g-other")
        put_session_report(s, key, SessionReportPatch(notes="theirs"), source=APP)

    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        rows = s.execute(select(SessionReport)).scalars().all()
        assert [r.notes for r in rows] == ["mine"]
    with use_athlete(OTHER), session_scope(engine) as s:
        rows = s.execute(select(SessionReport)).scalars().all()
        assert [r.notes for r in rows] == ["theirs"]


# ── the record reaches the maximality gate (gap 4's blocker) ────────────────


def test_a_recorded_rpe_establishes_maximality_for_a_device_test():
    """Gap 4's headline blocker is that nothing in the archive is maximal. On a
    DEVICE-synced test the record is the athlete's only durable effort rating —
    without it a genuinely maximal test is refused for want of a report that was
    in fact given."""
    from traen.analytics.threshold_state.maximality import credible_maximality

    class _Act:
        rpe = None
        workout_rpe = None

    class _Report:
        session_rpe = 9

    assert credible_maximality(_Act(), None) is False
    assert credible_maximality(_Act(), _Report()) is True


def test_a_low_recorded_rpe_does_not_establish_maximality():
    from traen.analytics.threshold_state.maximality import credible_maximality

    class _Act:
        rpe = None
        workout_rpe = None

    class _Report:
        session_rpe = 4

    assert credible_maximality(_Act(), _Report()) is False


def test_every_reader_resolves_maximality_the_same_way():
    """The cross-reader regression the review asked for.

    Gap 4 extracted `credible_maximality` and called it from the capability
    ledger (gone in WP30) as well as the threshold pipeline. Gap 9's first cut made
    only a candidates-LOCAL copy report-aware, which would have let two readers
    disagree about one fact: a corrected report of 7 beside a stale device 9 refused
    by one and promoted by the other, and a report of 9 with empty columns doing
    the reverse. One definition, one answer.
    """
    import traen.analytics.threshold_state.candidates as candidates
    import traen.analytics.threshold_state.lthr_review as lthr
    from traen.analytics.threshold_state.maximality import credible_maximality

    # Every reader holds the SAME function object.
    assert candidates.credible_maximality is credible_maximality
    assert lthr.credible_maximality is credible_maximality


def test_a_corrected_report_supersedes_a_stale_device_rating():
    """`max()` across sources let the stale value win, promoting a submaximal
    effort to a threshold anchor. The chain says the later, more direct
    statement supersedes."""
    from traen.analytics.threshold_state.maximality import (
        credible_maximality,
        resolve_maximality_rpe,
    )

    class _Act:
        rpe = None
        workout_rpe = 90  # device said 9.0

    class _Corrected:
        session_rpe = 7  # ...the athlete then said 7

    value, source = resolve_maximality_rpe(_Act(), _Corrected())
    assert (value, source) == (7.0, "athlete")
    assert credible_maximality(_Act(), _Corrected()) is False
