"""A planned test's link reaches the threshold evidence pipeline, whatever happens to its week.

``ActivityResult.planned_session_id`` is the session's own id (``s_…``,
``traen.plan.match_source``). Until 2026-11 it was the session's PLACE in its
week (``iso_week:position:day:sport:slug``), and that broke twice: the readers
first disagreed on which of two forms a link took (the 2026-08-19 FTP test
derived as TRAINING_DERIVED), then on what the position counted (35 of the athlete's
100 links dangled after a removal on 2026-08-22, the 2026-07-30 CSS test among
them). These tests pin the id form: one completed ``ftp_20min`` test yields a
PROTOCOL_TEST threshold candidate, and still does after an earlier session of
its week is removed.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_delete_session
from traen.analytics.threshold_state.candidates import derive_workout_candidates
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    PeakEffort,
)
from traen.enums import SportType
from traen.plan.match_source import plan_sessions_for_links, prescribed_sessions_for_date
from traen.schemas.streams import StreamPayload, encode_stream

ISO_WEEK = "2026-W14"
AS_OF = datetime(2026, 4, 6)


def _ftp_test_session(db) -> str:
    """One planned ftp_20min test; returns its id."""
    stable_id = f"s_{uuid.uuid4().hex[:10]}"
    db.add(PlanWeek(iso_week=ISO_WEEK, revision=1))
    db.flush()
    db.add(
        PlanSession(
            id=stable_id,
            iso_week=ISO_WEEK,
            ordinal=0,
            day="wed",
            sport="bike",
            title="FTP Test",
            purpose="refresh the power anchor",
            prescription={
                "general_info": {
                    "workout_type": "test",
                    "test_protocol_id": "ftp_20min",
                },
                "session_structure": [],
            },
            revision=1,
        )
    )
    return stable_id


def _completed_ftp_test(db, *, planned_session_id: str | None) -> ActivityResult:
    """A performed 20-min test carrying evidence for BOTH pipelines.

    Splits + stream feed the threshold extractor; the 1200 s peak feeds the
    capability derivation; the watch's RPE 9 satisfies the shared maximality gate.
    """
    activity = add_activity(
        db, datetime(2026, 4, 1, 17, 0), sport=SportType.BIKE, minutes=40, provider="test",
        planned_session_id=planned_session_id,
        workout_rpe=90,  # the watch's 9, x 10: a device row's own rating (OD-1)
        session_intent={"primary": "threshold"},
    )

    db.add_all(
        [
            ActivitySplit(
                activity_result_id=activity.id,
                split_order=0,
                duration_seconds=600,
                stream_offset_s=0,
                split_type="warmup",
            ),
            ActivitySplit(
                activity_result_id=activity.id,
                split_order=1,
                duration_seconds=1200,
                stream_offset_s=600,
                split_type="work",
                avg_power=300,
                elevation_gain_m=0,
                elevation_loss_m=0,
            ),
            ActivitySplit(
                activity_result_id=activity.id,
                split_order=2,
                duration_seconds=600,
                stream_offset_s=1800,
                split_type="cooldown",
            ),
        ]
    )
    step_s = 5
    power = [150.0] * (600 // step_s) + [300.0] * (1200 // step_s) + [120.0] * (600 // step_s)
    db.add(
        ActivityStream(
            activity_result_id=activity.id,
            step_s=step_s,
            start_ts=activity.started_at,
            payload=encode_stream(StreamPayload(step_s=step_s, channels={"power": power})),
        )
    )
    db.add(
        PeakEffort(
            activity_result_id=activity.id,
            sport_type=SportType.BIKE,
            effort_type="power",
            duration_seconds=1200,
            value=300.0,
            recorded_at=activity.started_at,
            start_offset_s=600,
        )
    )
    db.flush()
    return activity


# ── the resolver itself ──────────────────────────────────────────────────────


def test_the_resolver_is_a_no_op_on_no_links(db_session):
    assert plan_sessions_for_links(db_session, set()) == {}
    assert plan_sessions_for_links(db_session, [None]) == {}


# ── the threshold pipeline, over one performed test, in either link form ─────


def test_a_completed_ftp_test_promotes_by_its_link(db_session):
    session_id = _ftp_test_session(db_session)
    _completed_ftp_test(db_session, planned_session_id=session_id)

    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=AS_OF)
    assert candidate.anchor_id == AnchorId.FTP
    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
    assert candidate.value == 285  # 0.95 × 20-min mean power


def test_an_unlinked_activity_does_not_promote(db_session):
    """No link, no promotion — the resolver must not invent one."""
    _ftp_test_session(db_session)
    _completed_ftp_test(db_session, planned_session_id=None)

    assert derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=AS_OF) == []


# ── a removal earlier in the week leaves the link as it was ─────────────────


def _session_yaml(session_id: str, day: str, title: str, *, test: bool = False) -> str:
    workout = (
        "        workout_type: test\n        test_protocol_id: ftp_20min\n"
        if test
        else "        workout_type: endurance\n"
    )
    return (
        f"  - id: {session_id}\n"
        f"    day: {day}\n"
        "    sport: bike\n"
        f'    title: "{title}"\n'
        "    purpose: aerobic\n"
        "    export_to_garmin: true\n"
        "    export_zwo: false\n"
        "    prescription:\n"
        "      description: ride\n"
        "      general_info:\n"
        f'        title: "{title}"\n'
        "        purpose: aerobic\n"
        + workout
        + "        estimated_duration_minutes: 60.0\n"
        "        difficulty: 4\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Ride\n"
        "          intent: work\n"
        "          activity: ride\n"
        "          prescription:\n"
        "            mode: time\n"
        "            time_minutes: 50.0\n"
    )


# Three bike sessions, file order = ordinals 0, 1, 2. Removing the MIDDLE one moved the
# test's place from 2 to 1, which detached a positional link written before the removal.
_WEEK_YAML = (
    'iso_week: "2026-W14"\nsessions:\n'
    + _session_yaml("s_aaaaaaaa01", "mon", "Easy spin")
    + _session_yaml("s_bbbbbbbb02", "tue", "Removed later")
    + _session_yaml("s_cccccccc03", "wed", "FTP Test", test=True)
)


def test_a_link_written_before_an_earlier_removal_still_promotes(db_session, seed_coach_db):
    """The defect the positional link had: the sync links the test, an earlier session of the
    week is removed through the real write verb, and the test must still read as a test."""
    seed_coach_db(weeks={"2026-W14": _WEEK_YAML})
    (_spin, _removed, ftp_test) = prescribed_sessions_for_date(db_session, datetime(2026, 4, 1).date())
    assert ftp_test["id"] == "s_cccccccc03"  # what the sync stores as the link
    _completed_ftp_test(db_session, planned_session_id=ftp_test["id"])
    db_session.commit()

    seed_delete_session("s_bbbbbbbb02", author="test", reason="an earlier session goes")

    assert set(plan_sessions_for_links(db_session, [ftp_test["id"]])) == {"s_cccccccc03"}
    (candidate,) = derive_workout_candidates(db_session, AnchorSport.CYCLING, as_of=AS_OF)
    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
