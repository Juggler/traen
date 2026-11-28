"""A run or ride still to come shows its distance estimated from the athlete's recent laps, on every
screen alike; a session with its own distance, a swim and a done session show none."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.pages.dashboard.week_fixtures import NOW, TODAY, ZONE_TARGET_WEEK_YAML, day_activity, run_week
from traen.db.models import ActivitySplit
from traen.db.session import get_engine, session_scope
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.dashboard import build_calendar_payload, build_session_payload, build_today_payload

BIKE = "s_pv00000003"


def _rides(db, *, speed: float = 8.0) -> None:
    for back in (3, 10):
        ride = add_activity(db, datetime.combine(TODAY - timedelta(days=back), datetime.min.time(), UTC),
                            sport=SportType.BIKE, minutes=40, key=f"ride{back}")
        db.add(ActivitySplit(activity_result_id=ride.id, split_order=0, duration_seconds=2400,
                             distance_meters=2400 * speed))


def _calendar(engine):
    with session_scope(engine) as db, analytics_memo():
        return build_calendar_payload(db, as_of=TODAY, iso_weeks=["2026-W27"])


def test_a_ride_to_come_shows_its_distance_on_every_screen(seed_coach_db):
    seed_coach_db(weeks={"2026-W27": ZONE_TARGET_WEEK_YAML})
    engine = get_engine()
    with session_scope(engine) as db:
        _rides(db)
    with time_machine.travel(NOW, tick=False):
        calendar = _calendar(engine)
        with session_scope(engine) as db, analytics_memo():
            today = build_today_payload(db, as_of=TODAY, generated_at=NOW)
            detail = build_session_payload(db, session_id=BIKE, as_of=TODAY)
    by_id = {s.id: s for s in calendar.weeks[0].sessions}
    # 60 min at the rides' 8 m/s (no FTP here, so every lap is read), to the kilometre.
    assert by_id[BIKE].estimated_distance_label == "29 km"
    assert by_id["s_pv00000004"].estimated_distance_label is None  # a swim
    assert detail.estimated_distance_label == "29 km"
    today_bike = next(s for w in today.plan.weeks for s in w.sessions if s.id == BIKE)
    assert today_bike.estimated_distance_label == "29 km"


def test_a_run_with_its_own_distance_and_a_done_ride_show_none(seed_coach_db):
    seed_coach_db(weeks={"2026-W27": ZONE_TARGET_WEEK_YAML.replace(
        'iso_week: "2026-W27"\nsessions:\n',
        'iso_week: "2026-W27"\nsessions:\n' + run_week("2026-W27", "s_pv00000009").split("sessions:\n", 1)[1],
    )})
    engine = get_engine()
    with session_scope(engine) as db:
        _rides(db)
        day_activity(db, minutes=60, sid=BIKE)
    with time_machine.travel(NOW, tick=False):
        by_id = {s.id: s for s in _calendar(engine).weeks[0].sessions}
    assert by_id["s_pv00000009"].distance_label == "5 km"
    assert by_id["s_pv00000009"].estimated_distance_label is None
    assert by_id[BIKE].status != "planned"
    assert by_id[BIKE].estimated_distance_label is None


def test_no_laps_no_estimate(seed_coach_db):
    seed_coach_db(weeks={"2026-W27": ZONE_TARGET_WEEK_YAML})
    with time_machine.travel(NOW, tick=False):
        by_id = {s.id: s for s in _calendar(get_engine()).weeks[0].sessions}
    assert by_id[BIKE].estimated_distance_label is None
