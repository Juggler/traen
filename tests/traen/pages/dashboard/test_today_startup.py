"""The opening read is bounded without changing the athlete's training facts."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.traen.activity_fixtures import add_activity, lifted_set
from tests.traen.pages.dashboard.week_fixtures import (
    MIXED_WEEK_YAML,
    NOW,
    TODAY,
    ZONE_TARGET_WEEK_YAML,
    day_activity,
    run_week,
)
from traen.db.coach_models import PlanSession
from traen.db.models import ActivityResult
from traen.db.session import get_engine, open_session, session_scope
from traen.memo import analytics_memo, bounded_reads
from traen.pages.dashboard import build_calendar_payload, build_session_payload, build_today_payload
from traen.pages.dashboard import plan_view as pv
from traen.schemas.dashboard import TodayPayload


@pytest.mark.parametrize(("minutes", "manual", "status"), [
    (10, False, "partial"), (32, False, "completed"), (60, False, "modified"), (32, True, "completed"),
])
def test_summary_preserves_shifted_completion_and_provenance(seed_coach_db, minutes, manual, status):
    """A Monday execution explicitly linked to Tuesday still completes that session."""
    seed_coach_db(weeks={"2026-W27": run_week("2026-W27", "s_today00001")})
    with open_session() as db:
        day_activity(db, day=TODAY - timedelta(days=1), minutes=minutes, sid="s_today00001", manual=manual)
        day_activity(db, day=TODAY - timedelta(days=1), minutes=25, key="extra")
    with open_session() as db, analytics_memo():
        full = pv.build_plan_payload(db, as_of=TODAY, requested_weeks=["2026-W27"]).weeks[0]
    with open_session() as db, analytics_memo():
        read = build_today_payload(db, as_of=TODAY, generated_at=NOW)
    week = read.plan.weeks[0]
    summary, detail = week.sessions[0], full.sessions[0]
    assert summary.status == detail.status == status
    assert summary.execution.provenance == detail.execution.provenance
    assert summary.execution.no_device_data == detail.execution.no_device_data
    assert summary.actual_duration_min == minutes
    assert summary.activity_key == detail.activity_key == "activity"
    assert week.unplanned == full.unplanned
    assert week.rollup.done_count == full.rollup.done_count == 1
    assert week.rollup.executed_hours == full.rollup.executed_hours
    assert "structure" not in summary.model_dump()
    assert "deltas" not in summary.execution.model_dump()
    assert TodayPayload.model_validate_json(read.model_dump_json()) == read


def test_a_strength_session_done_in_part_says_how_many_sets_on_both_reads(seed_coach_db):
    """The desktop Calendar and Today read the summary, which held no count to show."""
    seed_coach_db(weeks={"2026-W27": MIXED_WEEK_YAML})
    with open_session() as db:
        lifts = next(sv for sv in pv.build_plan_payload(db, as_of=TODAY, requested_weeks=["2026-W27"]).weeks[0].sessions
                     if sv.sport == "strength")
        add_activity(db, datetime.combine(lifts.date, NOW.time()), sport="strength", minutes=20, distance_km=None,
                     planned_session_id=lifts.id, data_tier="manual", strength_sets=[lifted_set(1, 70, 6)])
    with open_session() as db, analytics_memo():
        (full,) = pv.build_plan_payload(db, as_of=lifts.date, requested_weeks=["2026-W27"]).weeks
        (brief,) = build_today_payload(db, as_of=lifts.date, generated_at=NOW).plan.weeks
    for week in (full, brief):
        done = next(sv for sv in week.sessions if sv.id == lifts.id)
        assert (done.status, done.execution.judged_sets) == ("partial", (1, 3))


def test_today_materializes_only_current_and_distant_next_week(seed_coach_db, monkeypatch):
    from traen.analytics import execution
    from traen.plan.dates import iso_week_of

    weeks = {iso_week_of(date(2024, 1, 1) + timedelta(weeks=i)):
             run_week(iso_week_of(date(2024, 1, 1) + timedelta(weeks=i)), f"s_old{i:07d}")
             for i in range(70)}
    weeks |= {"2026-W27": run_week("2026-W27", "s_today00001"),
              "2027-W20": run_week("2027-W20", "s_distant001")}
    seed_coach_db(weeks=weeks)
    with open_session() as db:
        for i in range(150):
            day_activity(db, day=date(2024, 1, 1) + timedelta(days=i), key=f"old{i}")
        day_activity(db, minutes=32, sid="s_today00001", key="current")

    def forbidden(*args, **kwargs):
        pytest.fail("Today performed detail-only computation")

    monkeypatch.setattr(pv, "strength_past", forbidden)
    monkeypatch.setattr(pv, "session_revisions", forbidden)
    monkeypatch.setattr(execution, "_planned_zone_minutes", forbidden)
    monkeypatch.setattr(execution, "_actual_zone_minutes", forbidden)
    loaded = []

    def record(session, instance):
        if isinstance(instance, (PlanSession, ActivityResult)):
            loaded.append(instance)

    event.listen(Session, "loaded_as_persistent", record)
    try:
        with open_session() as db, analytics_memo():
            read = build_today_payload(db, as_of=TODAY, generated_at=NOW)
    finally:
        event.remove(Session, "loaded_as_persistent", record)
    assert [w.iso_week for w in read.plan.weeks] == ["2026-W27"]
    assert read.plan.next_session.id == "s_distant001"
    assert len(read.plan.available_weeks) == 72
    assert {r.iso_week for r in loaded if isinstance(r, PlanSession)} <= {"2026-W27", "2027-W20"}
    assert {r.started_at.date() for r in loaded if isinstance(r, ActivityResult)} == {TODAY}
    assert len([r for r in loaded if isinstance(r, PlanSession)]) <= 3


@pytest.mark.parametrize(("as_of", "current", "next_id"), [
    (date(2026, 6, 1), "2026-W23", "s_today00001"),
    (date(2026, 12, 1), "2026-W49", None),
], ids=["plan-starts-later", "plan-ended"])
def test_today_stays_on_the_present_week_before_and_after_the_plan(seed_coach_db, as_of, current, next_id):
    """Package 3 of the plan-store redesign (call 8): Today shows the present ISO week as itself,
    empty where it has no row, with the next session; it no longer moves to the plan's first later
    or last week. Before it, both cases showed 2026-W27."""
    seed_coach_db(weeks={"2026-W27": run_week("2026-W27", "s_today00001")})
    with open_session() as db, analytics_memo():
        read = build_today_payload(db, as_of=as_of, generated_at=NOW)
    assert read.plan.current_week == current
    assert [(w.iso_week, w.sessions, w.role) for w in read.plan.weeks] == [(current, [], None)]
    assert (read.plan.next_session.id if read.plan.next_session else None) == next_id
    assert read.plan.available_weeks == ["2026-W27"]
    assert TodayPayload.model_validate_json(read.model_dump_json()) == read


def test_upcoming_runs_on_into_the_next_week(seed_coach_db):
    """The desktop's "Coming up" read only the present week and the next session, so on a week's last
    days it held one row (the blind panel of 2026-12-13). ``upcoming`` holds the sessions after today
    in the present week and the next, in date order, and the next session however far it is; never a
    third week's."""
    weeks = ("2026-W27", "2026-W28", "2026-W29")
    seed_coach_db(weeks={iso: run_week(iso, f"s_{iso[-3:].lower()}0000001") for iso in weeks})
    with open_session() as db, analytics_memo():
        monday = build_today_payload(db, as_of=date(2026, 6, 29), generated_at=NOW).plan
        saturday = build_today_payload(db, as_of=date(2026, 7, 4), generated_at=NOW).plan
    assert [s.id for s in monday.upcoming] == ["s_w270000001", "s_w280000001"]
    assert monday.next_session.id == "s_w270000001"
    assert [w.iso_week for w in monday.weeks] == ["2026-W27"]
    assert [s.id for s in saturday.upcoming] == ["s_w280000001"]
    assert saturday.next_session.id == "s_w280000001"


def test_the_present_week_without_a_row_and_no_later_session_is_a_valid_today_payload(seed_coach_db):
    """The opening read's latent failure: with the present week rowless and nothing later, the plan
    build returned the full ``PlanPayload`` even under ``summary_only``, which ``TodayPayload``
    refuses (a 500 on ``/api/today``). It is a ``TodayPlan`` holding the empty present week."""
    from traen.schemas.dashboard import TodayPlan

    seed_coach_db(weeks={"2026-W20": run_week("2026-W20", "s_old0000001")})
    with open_session() as db, analytics_memo():
        read = build_today_payload(db, as_of=TODAY, generated_at=NOW)
    assert isinstance(read.plan, TodayPlan)
    assert read.plan.current_week == "2026-W27" and read.plan.next_session is None
    (week,) = read.plan.weeks
    assert (week.iso_week, week.start_date, week.end_date) == ("2026-W27", date(2026, 6, 29), date(2026, 7, 5))
    assert week.sessions == [] and week.rollup.session_count == 0
    assert TodayPayload.model_validate_json(read.model_dump_json()) == read


def test_summary_keeps_the_target_profile(seed_coach_db):
    seed_coach_db(weeks={"2026-W27": ZONE_TARGET_WEEK_YAML})
    with open_session() as db, analytics_memo():
        full = pv.build_plan_payload(db, as_of=TODAY, requested_weeks=["2026-W27"]).weeks[0].sessions[0]
    with open_session() as db, analytics_memo():
        summary = build_today_payload(db, as_of=TODAY, generated_at=NOW).plan.weeks[0].sessions[0]
    assert summary.id == full.id
    assert summary.preview.steps[0].profile == full.structure.steps[0].profile
    assert summary.preview.steps[0].intensity_target == full.structure.steps[0].intensity_target


def test_readiness_keeps_complete_68_day_input(monkeypatch):
    """The bounded read gives the Overnight panel its whole window in one fetch: 30 days shown and
    the HRV trend's 38 days of context before them (more than the 7-day mean's reference, 34), for
    every readiness metric (``METRIC_CFG``). The panel reads its own bands off those rows and no
    week-summary read fetches again (WORKLOG D234)."""
    from tests.traen.pages.dashboard.test_build import _seed_wellness
    from traen.analytics import week
    from traen.analytics.wellness_view import METRIC_CFG
    from traen.pages.dashboard import readiness

    calls = []
    real = readiness.fetch_wellness_observations

    def record(db, start, end, metrics=None):
        calls.append((start, end, metrics))
        return real(db, start, end, metrics)

    monkeypatch.setattr(readiness, "fetch_wellness_observations", record)
    monkeypatch.setattr(week, "fetch_wellness_observations", record)
    with open_session() as db:
        _seed_wellness(db, date_=TODAY, hrv=55, rhr=50, sleep_min=440)
    with open_session() as db, analytics_memo():
        build_today_payload(db, as_of=TODAY, generated_at=NOW)
    assert calls == [(TODAY - timedelta(days=67), TODAY, list(METRIC_CFG))]


def test_bounded_readiness_matches_full_history():
    from tests.traen.pages.dashboard.test_build import _seed_wellness
    from traen.pages.dashboard.readiness import build_readiness

    with open_session() as db:
        for i in range(100):
            _seed_wellness(db, date_=TODAY - timedelta(days=i), hrv=35 if i < 8 else 55,
                           rhr=65 if i < 8 else 50, sleep_min=360 if i < 8 else 440)
    with open_session() as db, analytics_memo():
        full = build_readiness(db, as_of=TODAY)
    with open_session() as db, analytics_memo():
        bounded = build_today_payload(db, as_of=TODAY, generated_at=NOW).readiness
    assert bounded == full and bounded is not None


def test_calendar_and_session_are_independent_full_reads(seed_coach_db):
    seed_coach_db(weeks={"2026-W20": run_week("2026-W20", "s_old0000001"),
                         "2026-W27": run_week("2026-W27", "s_today00001")})
    with open_session() as db, analytics_memo():
        calendar = build_calendar_payload(db, as_of=TODAY, iso_weeks=["2026-W20"])
        detail = build_session_payload(db, as_of=TODAY, session_id="s_old0000001")
        positional = build_session_payload(db, as_of=TODAY, session_id="2026-W20:0:tue:run:shakeout")
        missing = build_session_payload(db, as_of=TODAY, session_id="s_missing")
    assert calendar.available_weeks == ["2026-W20", "2026-W27"]
    assert calendar.current_week == "2026-W27"
    assert [w.iso_week for w in calendar.weeks] == ["2026-W20"]
    # The session page adds the session's changes, which the Calendar's view does not carry.
    assert detail.model_copy(update={"changes": None}) == calendar.weeks[0].sessions[0]
    assert detail.changes and detail.structure.steps
    # A session is named by its id only: the place form links took until 2026-11 names none.
    assert positional is None and missing is None


def test_calendar_defaults_to_actual_week_when_only_ended_plan_exists(seed_coach_db):
    seed_coach_db(weeks={"2026-W20": run_week("2026-W20", "s_old0000001")})
    with open_session() as db, analytics_memo():
        calendar = build_calendar_payload(db, as_of=TODAY)
    assert calendar.current_week == "2026-W27"
    assert [(w.iso_week, w.sessions) for w in calendar.weeks] == [("2026-W27", [])]
    assert calendar.available_weeks == ["2026-W20"]


def test_a_weeks_stored_note_reaches_the_calendar_payload():
    """C7, a characterization test of the plan-store redesign: the note stored on a week's row
    reaches the Calendar's payload as that week's ``notes``, the field the Calendar renders, and
    survives the payload's JSON round trip. No package of the redesign plans to change this; the
    test stays as a guard. (Package 3: a week the plan also gives a role shows the note under its
    role card, ``test_the_calendar_carries_roles_and_a_week_that_holds_only_an_item``.)"""
    import time_machine

    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_seed import seed_week
    from traen.schemas.dashboard import CalendarPayload

    note = "A lighter week: the long run moves to Saturday."
    session = endurance_session(sport="run", day="tue", minutes=40, workout_type="easy", sid="s_c7note0001",
                                title="Easy run")
    with time_machine.travel(NOW, tick=False):
        seed_week(week_yaml("2026-W27", [session]) + f'notes: "{note}"\n')
        with open_session() as db:
            calendar = build_calendar_payload(db, as_of=TODAY, iso_weeks=["2026-W27"])
    (week,) = calendar.weeks
    assert week.notes == note
    assert [s.id for s in week.sessions] == ["s_c7note0001"]
    assert CalendarPayload.model_validate_json(calendar.model_dump_json()).weeks[0].notes == note


def test_today_and_the_calendar_both_open_on_the_present_week_without_a_row():
    """C4, a characterization test of the plan-store redesign, as package 3 turned it: with no row
    for the present week, Today shows that week as itself, empty, with the next session, as the
    Calendar does. Before package 3, ``pick_current_week`` took the first later row, so a later
    week emptied of its sessions (a row stays when its last session is removed, ``coach.write``)
    became Today's week, showing nothing planned. ``pick_current_week`` stays the anchor rule."""
    import time_machine

    from tests.traen.audit_yaml import endurance_session
    from tests.traen.plan_seed import seed_delete_session, seed_session

    def run(sid: str) -> str:
        return endurance_session(sport="run", day="tue", minutes=40, workout_type="easy", sid=sid, title="Easy run")

    with time_machine.travel(NOW, tick=False):
        seed_session(run("s_c4past0001"), week="2026-W25")
        seed_session(run("s_c4empty001"), week="2026-W29")
        seed_session(run("s_c4later001"), week="2026-W30")
        seed_delete_session("s_c4empty001", reason="dropped")
        engine = get_engine()
        with session_scope(engine) as db:
            today = build_today_payload(db, as_of=TODAY, generated_at=NOW)
            calendar = build_calendar_payload(db, as_of=TODAY)
    # 2026-W27 (TODAY's week) has no row; the emptied 2026-W29 row is the first later one, which
    # Today no longer shows.
    assert today.plan.available_weeks == ["2026-W25", "2026-W29", "2026-W30"]
    assert today.plan.current_week == "2026-W27"
    assert [(w.iso_week, w.sessions) for w in today.plan.weeks] == [("2026-W27", [])]
    assert today.plan.next_session.id == "s_c4later001"
    assert calendar.current_week == "2026-W27"
    assert [(w.iso_week, w.sessions) for w in calendar.weeks] == [("2026-W27", [])]
    assert pv.pick_current_week(today.plan.available_weeks, TODAY) == "2026-W29"


def test_bounded_activity_reads_do_not_shorten_later_analytical_lookback():
    from traen.analytics.activity_history import activities_between

    old = TODAY - timedelta(days=89)
    with open_session() as db:
        day_activity(db, day=old, key="lookback")
        day_activity(db, key="today")
    with open_session() as db, analytics_memo(), bounded_reads():
        narrow = activities_between(db, datetime.combine(TODAY, datetime.min.time()), NOW + timedelta(hours=1))
        broad = activities_between(db, datetime.combine(old, datetime.min.time()), NOW + timedelta(hours=1))
    assert len(narrow) == 1 and len(broad) == 2


# -- the week's role, from the plan's week item (package 3) ---------------------------------------

_WEEK_ITEM = {"kind": "week", "status": "set", "week": "2026-W27", "role": "step",
              "hours": {"min": 8, "max": 9.5}, "intent": "More bike time; run unchanged."}
_PHASE_ITEM = {"kind": "phase", "status": "set", "title": "Base 2", "starts_on": "2026-06-22",
               "ends_on": "2026-07-19", "purpose": "aerobic volume", "rhythm": "3 up, 1 down",
               "method": {"all": "easy mileage"}}


def _seed_items(*items: tuple[str, dict]) -> None:
    from tests.traen.plan_items.seed import seed_item

    with open_session() as db:
        for item_id, content in items:
            seed_item(db, item_id, content)


def test_todays_week_carries_its_role_intent_hours_and_phase(seed_coach_db):
    from traen.schemas.dashboard import WeekRoleView

    seed_coach_db(weeks={"2026-W27": run_week("2026-W27", "s_today00001")})
    _seed_items(("i_week00000027", _WEEK_ITEM), ("i_phase0000001", _PHASE_ITEM),
                ("i_week00000028", {**_WEEK_ITEM, "week": "2026-W28", "status": "withdrawn"}))
    with open_session() as db, analytics_memo():
        read = build_today_payload(db, as_of=TODAY, generated_at=NOW)
    (week,) = read.plan.weeks
    assert [s.id for s in week.sessions] == ["s_today00001"]
    assert week.role == WeekRoleView(role="step", intent="More bike time; run unchanged.", hours_min=8,
                                     hours_max=9.5, phase_title="Base 2", phase_week=2, phase_weeks=4)
    assert TodayPayload.model_validate_json(read.model_dump_json()) == read


def test_today_with_only_a_week_item_shows_the_week_and_with_nothing_has_no_plan(seed_coach_db):
    """"No plan yet" (a None plan) only when the athlete has neither a stored week nor a set week
    item; a week item alone, for this week or a later one, gives Today its present week."""
    seed_coach_db(weeks={})
    with open_session() as db, analytics_memo():
        assert build_today_payload(db, as_of=TODAY, generated_at=NOW).plan is None
    _seed_items(("i_week00000031", {**_WEEK_ITEM, "week": "2026-W31", "role": "unload", "hours": None}))
    with open_session() as db, analytics_memo():
        later = build_today_payload(db, as_of=TODAY, generated_at=NOW).plan
    assert [(w.iso_week, w.role) for w in later.weeks] == [("2026-W27", None)]
    _seed_items(("i_week00000027", _WEEK_ITEM))
    with open_session() as db, analytics_memo():
        now = build_today_payload(db, as_of=TODAY, generated_at=NOW).plan
    (week,) = now.weeks
    assert (week.iso_week, week.sessions, week.role.role, week.role.phase_title) == ("2026-W27", [], "step", None)
    assert now.available_weeks == [] and now.next_session is None


def test_the_calendar_carries_roles_and_a_week_that_holds_only_an_item(seed_coach_db):
    """A stored week shows its role beside its note (C7 keeps the note); a week with an item and no
    row is carried bare with its role, and ``role_weeks`` lists it for the Calendar's steps."""
    import time_machine

    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_seed import seed_week

    run = endurance_session(sport="run", day="tue", minutes=40, workout_type="easy", sid="s_role000001",
                            title="Easy run")
    with time_machine.travel(NOW, tick=False):
        seed_week(week_yaml("2026-W27", [run]) + 'notes: "An old note."\n')
    _seed_items(("i_week00000027", _WEEK_ITEM), ("i_phase0000001", _PHASE_ITEM),
                ("i_week00000031", {**_WEEK_ITEM, "week": "2026-W31", "role": "taper", "hours": None}))
    with open_session() as db, analytics_memo():
        here = build_calendar_payload(db, as_of=TODAY)
        only_item = build_calendar_payload(db, as_of=TODAY, iso_weeks=["2026-W31"])
        neither = build_calendar_payload(db, as_of=TODAY, iso_weeks=["2026-W30"])
    (week,) = here.weeks
    assert (week.notes, week.role.role, week.role.phase_week) == ("An old note.", "step", 2)
    assert here.available_weeks == ["2026-W27"] and here.role_weeks == ["2026-W27", "2026-W31"]
    (bare,) = only_item.weeks
    assert (bare.iso_week, bare.start_date, bare.sessions, bare.notes) == ("2026-W31", date(2026, 7, 27), [], None)
    assert (bare.role.role, bare.role.hours_min, bare.role.phase_title) == ("taper", None, None)
    assert [(w.iso_week, w.role) for w in neither.weeks] == [("2026-W30", None)]
    assert neither.role_weeks == ["2026-W27", "2026-W31"]


def test_a_rowless_present_week_still_shows_what_was_recorded_in_it(seed_coach_db):
    """Plan-store package 3, the fix round: the present week without a stored row is an empty plan
    week, not a blank one, so Today and the Calendar still show a run synced in it (unplanned), its
    time and its done figure."""
    seed_coach_db(weeks={"2026-W20": run_week("2026-W20", "s_old0000001")})
    with open_session() as db:
        day_activity(db, day=TODAY - timedelta(days=1), minutes=40, key="synced-mon")
        day_activity(db, day=TODAY, minutes=32, key="synced-tue")
    with open_session() as db, analytics_memo():
        today = build_today_payload(db, as_of=TODAY, generated_at=NOW)
        calendar = build_calendar_payload(db, as_of=TODAY)
    (week,) = today.plan.weeks
    assert (week.iso_week, week.sessions) == ("2026-W27", [])
    assert [(u.date, u.duration_min, u.activity_key) for u in week.unplanned] == [
        (TODAY - timedelta(days=1), 40.0, "synced-mon"), (TODAY, 32.0, "synced-tue")]
    (cal,) = calendar.weeks
    assert [u.activity_key for u in cal.unplanned] == ["synced-mon", "synced-tue"]
    assert TodayPayload.model_validate_json(today.model_dump_json()) == today


def test_the_role_view_clips_long_text_and_reads_an_inverted_phase_as_none():
    """Read-side hardening: the write caps intent at 600 and a title at 120 and refuses a phase that is
    not whole weeks, but a row written around the gate is clipped or passed over, never raised."""
    from traen.pages.dashboard.week_roles import INTENT_CHARS, TITLE_CHARS, _view
    from traen.schemas.plan_items import PhaseFormat, WeekFormat

    week = WeekFormat.model_construct(kind="week", status="set", week="2026-W27", role="hold", hours=None,
                                      intent="x" * 900)
    long = PhaseFormat.model_construct(kind="phase", status="set", id="i_phase0000001", title="T" * 300,
                                       starts_on=date(2026, 6, 22), ends_on=date(2026, 7, 19))
    inverted = PhaseFormat.model_construct(kind="phase", status="set", id="i_phase0000002", title="Backwards",
                                           starts_on=date(2026, 7, 5), ends_on=date(2026, 6, 29))
    view = _view(week, [long])
    assert len(view.intent) == INTENT_CHARS and view.intent.endswith("…")
    assert len(view.phase_title) == TITLE_CHARS and (view.phase_week, view.phase_weeks) == (2, 4)
    alone = _view(week, [inverted])
    assert (alone.phase_title, alone.phase_week, alone.phase_weeks) == (None, None, None)


@pytest.mark.parametrize(("minutes", "reads"), [(32, False), (20, True)])
def test_today_reads_the_prediction_only_where_rule_0s_load_may_decide(seed_coach_db, monkeypatch, minutes, reads):
    """Rule 0 (WORKLOG D192): within 20 % of its minutes a run is done and Today reads no revision;
    outside, a measured load may still make it done, so Today reads that session's prediction, the
    one the full report compares. Before, Today never read it and could disagree with the Plan."""
    from traen.analytics import execution
    from traen.enums import LoadBasis

    seed_coach_db(weeks={"2026-W27": run_week("2026-W27", "s_today00001")})
    with open_session() as db:
        day_activity(db, minutes=minutes, sid="s_today00001", key="current").load_basis = LoadBasis.PACE
    asked: list[list[str]] = []
    original = execution.session_revisions

    def spy(db, ids):
        asked.append(sorted(ids))
        return original(db, ids)

    monkeypatch.setattr(execution, "session_revisions", spy)
    with open_session() as db, analytics_memo():
        build_today_payload(db, as_of=TODAY, generated_at=NOW)
    assert asked == ([["s_today00001"]] if reads else [])
