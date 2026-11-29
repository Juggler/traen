"""``activity_detail`` serves the decoupling basis beside the number (audit 2.10).

The stored column keeps its name whatever sport wrote it, so the reader is
what tells an agent that a run's figure is speed per heartbeat (grade-blind) and a
ride's is Pw:Hr — and that the grade caveat belongs to the first only.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from traen.analytics.activity_view import activity_detail_view
from traen.db.models import ActivityResult, ActivityStream
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream


def _activity(
    session, *, sport: SportType, decoupling: float | None, intent: dict | None = None
) -> ActivityResult:
    return add_activity(session, dt.datetime(2026, 8, 1, 7, tzinfo=dt.timezone.utc), sport=sport, minutes=60,
                        raw_data={"activityType": {"typeKey": "x"}}, hr_pace_decoupling=decoupling,
                        session_intent=intent)


_THIS_WRITER = {"structure": "continuous", "decoupling_basis": "power_hr"}
_THIS_RUN_WRITER = {"structure": "continuous", "decoupling_basis": "speed_hr"}


def test_the_detail_names_the_basis_only_beside_a_number(db_session):
    run = activity_detail_view(
        _activity(db_session, sport=SportType.RUN, decoupling=4.2, intent=_THIS_RUN_WRITER), db_session
    )
    assert run["hr_pace_decoupling"] == 4.2 and run["decoupling_basis"] == "speed_hr"
    assert run["efficiency"]["hr_pace_decoupling"] == 4.2

    # A run written before item 29b stored the cost ratio EF1/EF2 - 1: served converted.
    legacy_run = activity_detail_view(_activity(db_session, sport=SportType.RUN, decoupling=4.2), db_session)
    assert legacy_run["hr_pace_decoupling"] == 4.03 and legacy_run["decoupling_basis"] == "speed_hr"

    ride = activity_detail_view(
        _activity(db_session, sport=SportType.BIKE, decoupling=3.1, intent=_THIS_WRITER), db_session
    )
    assert ride["hr_pace_decoupling"] == 3.1 and ride["decoupling_basis"] == "power_hr"

    bare = activity_detail_view(_activity(db_session, sport=SportType.RUN, decoupling=None), db_session)
    assert bare["hr_pace_decoupling"] is None and bare["decoupling_basis"] is None


def test_a_legacy_ride_figure_has_no_basis(db_session):
    """A ride transformed before the basis existed: the number is stored, the
    payload key is not. It is a whole-session HR:speed value and must reach the
    agent with NO basis rather than as a confident Pw:Hr drift."""
    legacy = _activity(db_session, sport=SportType.BIKE, decoupling=41.0, intent={"structure": "continuous"})
    detail = activity_detail_view(legacy, db_session)
    assert detail["hr_pace_decoupling"] == 41.0 and detail["decoupling_basis"] is None
    assert "decoupling_basis" not in (detail["efficiency"] or {})


def _with_altitude(session, row: ActivityResult) -> None:
    # 600 samples (50 min at 5 s) climbing 0.5 m each: enough samples and enough ascent for
    # `grade_context` to have something to say.
    payload = StreamPayload(step_s=5, channels={"altitude": [float(i) * 0.5 for i in range(600)]})
    session.add(ActivityStream(
        activity_result_id=row.id, step_s=5, start_ts=row.started_at, payload=encode_stream(payload),
    ))
    session.flush()


def test_the_grade_caveat_is_served_on_the_runs_speed_basis_only(db_session):
    """A run's speed-per-beat figure is blind to gradient; a ride's Pw:Hr already
    carries the terrain in the power, so the same altitude stream qualifies the
    one and must not decorate the other."""
    run = _activity(db_session, sport=SportType.RUN, decoupling=4.2)
    _with_altitude(db_session, run)
    assert activity_detail_view(run, db_session)["grade_context"] is not None

    ride = _activity(db_session, sport=SportType.BIKE, decoupling=3.1, intent=_THIS_WRITER)
    _with_altitude(db_session, ride)
    assert activity_detail_view(ride, db_session)["grade_context"] is None
