"""On which days a check-in is asked: ``traen.interactions.schedule``, and every reader of it.

Issue 4 of the read-tool survey (2026-11-23): a long-run foot check-in listed no missing days although two
long-run Sundays went unanswered, and a check-in could only be asked daily. The rule now lives in one module,
and these tests hold its four readers (Today, the missing days of ``list_interactions``, the push, the plan
measure) to it, for a daily check-in and a session check-in alike (E-S124, E-S125).

The athlete's calendar is Copenhagen; the clock is frozen at noon UTC on Thursday 10 September 2026 (ISO
week 37), the same day in both zones.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from traen.analytics import plan_measures as pm
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.interactions_models import Answer, Question
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions import schedule, store
from traen.interactions.athlete_input import list_interactions
from traen.refusal import Refused
from traen.schemas.plan_items import CheckinAnswersMeasure
from traen.timezone import use_athlete_zone

EMAIL = "schedule@example.com"
TODAY = dt.date(2026, 9, 10)  # a Thursday
NOON = dt.datetime(2026, 9, 10, 12, 0, tzinfo=dt.UTC)


def _d(offset: int) -> dt.date:
    return TODAY + dt.timedelta(days=offset)


@pytest.fixture(autouse=True)
def _frozen():
    with use_tool_caller("mcp"), use_athlete_zone("Europe/Copenhagen"), time_machine.travel(NOON, tick=False):
        yield


@pytest.fixture
def aid():
    return provision_user(EMAIL)


def _week(day: dt.date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def _plan_week(s, day: dt.date) -> str:
    week = _week(day)
    if not s.query(PlanWeek).filter(PlanWeek.iso_week == week).count():
        s.add(PlanWeek(iso_week=week, revision=1))
        s.flush()
    return week


def _planned(s, sid: str, day: dt.date, *, sport="run", workout_type="long", minutes: float | None = None) -> None:
    week = _plan_week(s, day)
    ordinal = s.query(PlanSession).filter(PlanSession.iso_week == week).count()
    general_info = {"workout_type": workout_type} | ({"estimated_duration_minutes": minutes} if minutes else {})
    s.add(PlanSession(id=sid, iso_week=week, ordinal=ordinal, day=day.isoformat(), sport=sport,
                      title=f"{sport} {workout_type}", revision=1, prescription={"general_info": general_info}))
    s.flush()


def _done(s, sid: str, day: dt.date, *, minutes: float = 60) -> None:
    """An activity on ``day`` matched to planned session ``sid``."""
    add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), minutes=minutes, key=f"g-{sid}-{day}",
                 raw_data={"activityType": {"typeKey": "running"}}, title="Long run", planned_session_id=sid)


def _ran(s, day: dt.date, *, sport: SportType = SportType.RUN, minutes: float = 60, key: str) -> None:
    """An activity on ``day`` that no stored link names: the plan was written after it synced."""
    add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), sport=sport, minutes=minutes, key=key)


def _answer(s, qid: str, day: dt.date, value: str = "1") -> None:
    s.add(Answer(question_id=qid, answer_date=day.isoformat(), value=value, source="athlete",
                 created_at=dt.datetime.now(dt.UTC).isoformat()))
    s.flush()


def _question(s, qid: str) -> Question:
    return store.get_question(s, qid)


def _long_run_plan(aid):
    """Four long runs: one run off its day (planned Sunday 30 Aug, run and answered Saturday 29), one run and
    not answered (Sunday 6 Sep), one not run (Wednesday 9 Sep), one ahead (Sunday 13 Sep); an easy run on
    Tuesday 8 Sep that does not match."""
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_0830", dt.date(2026, 8, 30))
        _planned(s, "s_long_0906", dt.date(2026, 9, 6))
        _planned(s, "s_easy_0908", dt.date(2026, 9, 8), workout_type="easy")
        _planned(s, "s_long_0909", dt.date(2026, 9, 9))
        _planned(s, "s_long_0913", dt.date(2026, 9, 13))
        _done(s, "s_long_0830", dt.date(2026, 8, 29))
        _done(s, "s_long_0906", dt.date(2026, 9, 6))
        _done(s, "s_easy_0908", dt.date(2026, 9, 8))


def _long_run_check_in(aid, **kw) -> str:
    with use_subject(EMAIL):
        out = tools.create_check_in("Worst foot pain on today's long run, 0-10?", "scale_0_10",
                                    active_from="2026-08-24", active_to="2026-09-30", on_session="run/long", **kw)
    return out["id"]


# ── the rule ─────────────────────────────────────────────────────────────────


def test_a_session_check_in_is_asked_on_its_planned_days_and_each_past_one_has_its_state(aid):
    _long_run_plan(aid)
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        _answer(s, qid, dt.date(2026, 8, 29))  # answered on the day the long run was run
    with use_athlete(aid), open_session() as s:
        plan = schedule.schedule(s, _question(s, qid), None, today=TODAY)
    assert [(d.day, d.state, d.done_on) for d in plan.past] == [
        (dt.date(2026, 8, 30), "answered", dt.date(2026, 8, 29)),  # run Saturday and answered then: no gap
        (dt.date(2026, 9, 6), "missing", None),                      # run, no answer
        (dt.date(2026, 9, 9), "not_done", None),                     # never run: not a missing answer
    ]
    assert plan.next_asked == dt.date(2026, 9, 13)
    with use_athlete(aid), open_session() as s:
        assert not schedule.asked_today(s, _question(s, qid), today=TODAY)
    # Monday to Saturday around them, the easy run's Tuesday included, are not asked at all.
    assert dt.date(2026, 9, 8) not in [d.day for d in plan.past]


def test_list_interactions_says_how_it_is_asked_and_parts_missing_from_not_done(aid):
    _long_run_plan(aid)
    qid = _long_run_check_in(aid)
    with use_subject(EMAIL):
        [check_in] = [c for c in tools.list_interactions(since="2026-08-24")["check_ins"] if c["id"] == qid]
    assert check_in["asked"] == "on run/long session days"
    assert check_in["missing_days"] == ["2026-08-30", "2026-09-06"]
    assert check_in["not_done_days"] == ["2026-09-09"]
    assert check_in["next_asked"] == "2026-09-13"


@pytest.mark.parametrize("named", ["20260910", "2026-W37-4"])
def test_today_reads_a_day_named_in_another_iso_form_as_that_day(aid, named):
    """I-6: the stored days are ``YYYY-MM-DD`` text, and ``20260910`` once compared as text found no check-in
    and no answer."""
    with use_subject(EMAIL):
        qid = tools.create_check_in("Sleep 0-10?", "scale_0_10", active_to=_d(10).isoformat())["id"]
        tools.answer_check_in(qid, "7")
    with use_athlete(aid), open_session() as s:
        state = store.get_state(s, named)
    assert state["date"] == TODAY.isoformat()
    assert [(q["id"], q["answer"]) for q in state["due_questions"]] == [(qid, "7")]


def test_today_shows_a_session_check_in_on_its_session_days_only(aid):
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        assert [q["id"] for q in store.get_state(s, TODAY.isoformat())["due_questions"]] == []
        _planned(s, "s_long_today", TODAY)
    with use_athlete(aid), open_session() as s:
        assert [q["id"] for q in store.get_state(s, TODAY.isoformat())["due_questions"]] == [qid]
        assert [q["id"] for q in store.get_state(s, _d(1).isoformat())["due_questions"]] == []


def test_a_moved_session_moves_the_question_and_a_removed_one_unasks_the_day(aid):
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_move", _d(3))
    with use_athlete(aid), open_session() as s:
        assert schedule.schedule(s, _question(s, qid), None, today=TODAY).next_asked == _d(3)
        s.get(PlanSession, {"athlete_id": aid, "id": "s_long_move"}).day = _d(2).isoformat()
    with use_athlete(aid), open_session() as s:
        assert schedule.schedule(s, _question(s, qid), None, today=TODAY).next_asked == _d(2)
        s.delete(s.get(PlanSession, {"athlete_id": aid, "id": "s_long_move"}))
    with use_athlete(aid), open_session() as s:
        assert schedule.schedule(s, _question(s, qid), None, today=TODAY).next_asked is None


def test_two_matching_sessions_on_one_day_are_one_asked_day(aid):
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_am", _d(-2))
        _planned(s, "s_long_pm", _d(-2))
        _done(s, "s_long_pm", _d(-2))
    with use_athlete(aid), open_session() as s:
        plan = schedule.schedule(s, _question(s, qid), None, today=TODAY)
    assert [(d.day, d.state) for d in plan.past] == [(_d(-2), "missing")]


def test_a_sport_only_check_in_matches_every_session_of_that_sport(aid):
    _long_run_plan(aid)
    with use_subject(EMAIL):
        out = tools.create_check_in("Shin pain after running, 0-10?", "scale_0_10", active_from="2026-09-07",
                                    active_to="2026-09-30", on_session="run")
    with use_athlete(aid), open_session() as s:
        plan = schedule.schedule(s, _question(s, out["id"]), None, today=TODAY)
    assert [(d.day, d.state) for d in plan.past] == [(dt.date(2026, 9, 8), "missing"),
                                                    (dt.date(2026, 9, 9), "not_done")]


def test_an_older_one_off_is_asked_on_no_day_and_says_so(aid):
    with use_athlete(aid), open_session() as s:
        qid = store.create_question(s, "Worst foot pain on today's long run?", "scale_0_10", "2026-08-01",
                                    "2026-12-20", "once").id
        s.flush()
        _answer(s, qid, dt.date(2026, 9, 6))
    with use_athlete(aid), open_session() as s:
        assert store.get_state(s, TODAY.isoformat())["due_questions"] == []
    with use_subject(EMAIL):
        [check_in] = [c for c in tools.list_interactions()["check_ins"] if c["id"] == qid]
        # Its answer is still listed: the athlete's words are never dropped.
        assert [a["date"] for a in tools.list_interactions()["answers"] if a["question_id"] == qid] == ["2026-09-06"]
    assert check_in["asked"] == "not asked: an older one-off, not on Today"
    assert check_in["missing_days"] == [] and "not_done_days" not in check_in
    with use_subject(EMAIL), pytest.raises(ValueError, match="older one-off"):
        tools.update_check_in(qid, on_session="run/long")


# ── the readers agree ────────────────────────────────────────────────────────


@pytest.mark.parametrize("on_session", [None, "run/long"])
def test_today_the_missing_days_and_the_plan_measure_read_one_rule(aid, on_session):
    """For the same plan and answers, the days Today asks, the days ``list_interactions`` lists unanswered and
    the plan measure's count are the schedule's days, for a daily and a session check-in alike."""
    _long_run_plan(aid)
    with use_subject(EMAIL):
        qid = tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_from="2026-09-03", active_to="2026-09-30",
                                    on_session=on_session)["id"]
    with use_athlete(aid), open_session() as s:
        _answer(s, qid, dt.date(2026, 9, 4))
    with use_athlete(aid), open_session() as s:
        question = _question(s, qid)
        plan = schedule.schedule(s, question, dt.date(2026, 9, 3), today=TODAY)
        on_today = [d for d in (dt.date(2026, 9, 3) + dt.timedelta(days=i) for i in range(11))
                    if any(q["id"] == qid for q in store.get_state(s, d.isoformat())["due_questions"])]
        measure = pm.print_checkin_answers(
            s, CheckinAnswersMeasure(measure="checkin_answers", question=qid, span_days=7), on=TODAY - dt.timedelta(1),
        )
    with use_subject(EMAIL):
        [listed] = [c for c in tools.list_interactions(since="2026-09-03")["check_ins"] if c["id"] == qid]

    asked_past = [d.day for d in plan.past]
    assert [d for d in on_today if d < TODAY] == asked_past  # Today asked exactly the schedule's past days
    assert listed["missing_days"] == [d.isoformat() for d in plan.days("missing")]
    assert listed.get("not_done_days", []) == [d.isoformat() for d in plan.days("not_done")]
    week = [d for d in plan.past if TODAY - dt.timedelta(days=7) <= d.day < TODAY]
    assert measure.days_without_answer == sum(d.state == "missing" for d in week)
    assert measure.days_not_done == sum(d.state == "not_done" for d in week)
    if on_session is None:
        assert asked_past == [dt.date(2026, 9, d) for d in range(3, 10)]
        assert listed["asked"] == "daily"
    else:
        assert asked_past == [dt.date(2026, 9, 6), dt.date(2026, 9, 9)]
        assert listed["asked"] == "on run/long session days"


def test_the_plan_measure_counts_no_day_outside_the_window(aid):
    """A span reaching before the check-in's first day counts only its asked days, never the days before it."""
    with use_subject(EMAIL):
        qid = tools.create_check_in("Calf pain 0-10?", "scale_0_10", active_from=_d(-2).isoformat(),
                                    active_to=_d(5).isoformat())["id"]
    with use_athlete(aid), open_session() as s:
        value = pm.print_checkin_answers(
            s, CheckinAnswersMeasure(measure="checkin_answers", question=qid, span_days=7), on=_d(-1),
        )
    assert (value.days_without_answer, value.asked) == (2, "daily")


# ── the verbs ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("on_session", "match"), [
    ("run/long_run", "no workout type 'long_run'"),
    ("jog", "sport must be one of"),
    ("other/long", "carry no workout type"),
])
def test_a_session_the_plan_cannot_hold_is_refused(aid, on_session, match):
    with use_subject(EMAIL), pytest.raises(Refused, match=match):
        tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_to=_d(10).isoformat(), on_session=on_session)


def test_a_session_check_in_with_no_session_planned_says_so(aid):
    with use_subject(EMAIL):
        out = tools.create_check_in("Foot pain on the long run 0-10?", "scale_0_10", active_to=_d(10).isoformat(),
                                    on_session="run/long")
    assert out["asked"] == "on run/long session days"
    assert "no run/long session is planned" in out["note"]


def test_the_same_question_on_another_schedule_returns_the_one_scheduled(aid):
    with use_subject(EMAIL):
        daily = tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_to=_d(10).isoformat())
        again = tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_to=_d(10).isoformat(),
                                      on_session="run/long")
    assert again["id"] == daily["id"] and again["existing"] and again["asked"] == "daily"
    assert "update_check_in" in again["note"]


def test_update_check_in_changes_the_days_and_back_to_daily(aid):
    with use_subject(EMAIL):
        qid = tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_to=_d(10).isoformat())["id"]
        assert tools.update_check_in(qid, on_session="run/long")["asked"] == "on run/long session days"
        assert tools.update_check_in(qid, on_session="daily")["asked"] == "daily"
        with pytest.raises(ValueError, match="end stops"):
            tools.update_check_in(qid, end=True, on_session="run")
        tools.update_check_in(qid, end=True)
        with pytest.raises(ValueError, match="ended"):
            tools.update_check_in(qid, on_session="run")
    with use_athlete(aid), open_session() as s:
        row = _question(s, qid)
        assert (row.cadence, row.on_sport, row.on_workout_type) == ("daily", None, None)


def test_a_push_goes_only_when_today_is_an_asked_day(aid, monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr("traen.app.tools.interactions.notify_later", lambda _aid, _fn, qid, _prompt: sent.append(qid))
    with use_subject(EMAIL):
        later = tools.create_check_in("Foot pain on the long run?", "scale_0_10", active_to=_d(10).isoformat(),
                                      on_session="run/long")
    assert sent == []  # no long run today: not on Today, so no push
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_today", TODAY)
    with use_subject(EMAIL):
        today = tools.create_check_in("Calf pain on the long run?", "scale_0_10", active_to=_d(10).isoformat(),
                                      on_session="run/long")
        tools.update_check_in(later["id"], on_session="bike")  # not asked today: nothing
    assert sent == [today["id"]]


def test_the_days_of_a_check_in_already_asked_are_not_rewritten(aid):
    """Changing a started check-in's days would turn days Today never asked into missing ones (or drop missed
    ones): it is refused, and the way on is to end it and schedule another."""
    with use_subject(EMAIL):
        qid = tools.create_check_in("Foot pain 0-10?", "scale_0_10", active_from=_d(-14).isoformat(),
                                    active_to=_d(10).isoformat(), on_session="run/long")["id"]
        with pytest.raises(ValueError, match="rewrite those past days"):
            tools.update_check_in(qid, on_session="daily")
        later = tools.create_check_in("Calf pain 0-10?", "scale_0_10", active_from=_d(2).isoformat(),
                                      active_to=_d(10).isoformat())
        assert tools.update_check_in(later["id"], on_session="run")["asked"] == "on run session days"
    with use_athlete(aid), open_session() as s:
        assert _question(s, qid).cadence == "sessions"


def test_today_follows_a_session_run_off_its_planned_day(aid):
    """Planned Saturday, run Thursday (today): Today asks today and not on Saturday. Planned today, already
    run on Tuesday: today is not asked."""
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_sat", _d(2))
        _done(s, "s_long_sat", TODAY)
    with use_athlete(aid), open_session() as s:
        assert schedule.asked_today(s, _question(s, qid), today=TODAY)
        assert not schedule.asked_today(s, _question(s, qid), today=_d(2))
        _planned(s, "s_long_mon", _d(7))
        _done(s, "s_long_mon", _d(5))
    with use_athlete(aid), open_session() as s:
        assert not schedule.asked_today(s, _question(s, qid), today=_d(7))
        assert schedule.asked_today(s, _question(s, qid), today=_d(5))


def test_a_session_planned_yesterday_and_run_today_is_asked_today_and_not_yet_missing(aid, monkeypatch):
    """I-2: yesterday's long run, run today. Today's card asks it, so its planned day is not a missing answer
    yet, and create_check_in neither says no session is planned nor withholds the push; answered today, the
    planned day reads answered."""
    sent: list[str] = []
    monkeypatch.setattr("traen.app.tools.interactions.notify_later", lambda _aid, _fn, qid, _prompt: sent.append(qid))
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_yday", _d(-1))
        _done(s, "s_long_yday", TODAY)
    with use_subject(EMAIL):
        out = tools.create_check_in("Foot pain on the long run?", "scale_0_10", active_from=_d(-3).isoformat(),
                                    active_to=_d(10).isoformat(), on_session="run/long")
    qid = out["id"]
    assert "note" not in out and sent == [qid]
    with use_athlete(aid), open_session() as s:
        assert schedule.asked_today(s, _question(s, qid), today=TODAY)
        assert schedule.schedule(s, _question(s, qid), None, today=TODAY).past == []
        assert [q["id"] for q in store.get_state(s, TODAY.isoformat())["due_questions"]] == [qid]
        _answer(s, qid, TODAY)
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (_d(-1), "answered", TODAY)
    with use_athlete(aid), open_session() as s:
        (missed,) = schedule.schedule(s, _question(s, qid), None, today=_d(1), answered=set()).past
    assert (missed.day, missed.state) == (_d(-1), "missing")  # tomorrow, unanswered, it is missed


@pytest.mark.parametrize("planned,done,window,today,done_on", [
    # The window ended on the planned day, and the session was run the day after.
    (TODAY, _d(1), (_d(-3), TODAY), _d(1), _d(1)),
    # Planned further back than OFF_DAY_REACH, its link run today: beyond the reach a link completes
    # nothing (traen.plan.completion), so the day is not done, and nothing hides it.
    (_d(-9), TODAY, (_d(-12), _d(5)), TODAY, None),
], ids=["window-ended-on-the-planned-day", "linked-beyond-the-reach"])
def test_a_day_run_today_is_hidden_only_when_asked_today_says_so(aid, planned, done, window, today, done_on):
    """I-2: the schedule hid a past day whose session was run today by its own test, so a day nothing asked
    today vanished from past and missing_days; it now hides one only when asked_today() asks the check-in."""
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_off", planned)
        _done(s, "s_long_off", done)
    with use_subject(EMAIL):
        qid = tools.create_check_in("Foot pain on the long run?", "scale_0_10", active_from=window[0].isoformat(),
                                    active_to=window[1].isoformat(), on_session="run/long")["id"]
    with use_athlete(aid), open_session() as s:
        q = _question(s, qid)
        assert not schedule.asked_today(s, q, today=today)
        (day,) = schedule.schedule(s, q, None, today=today).past
        state = "missing" if done_on is not None else "not_done"
        assert (day.day, day.state, day.done_on) == (planned, state, done_on)
        (check_in,) = list_interactions(s, window[0], today=today).check_ins
        assert check_in.missing_days == ([planned.isoformat()] if done_on is not None else [])


def test_an_ended_session_check_in_carries_no_planning_note(aid):
    with use_subject(EMAIL):
        qid = tools.create_check_in("Foot pain on the long run?", "scale_0_10", active_from=_d(-3).isoformat(),
                                    active_to=_d(10).isoformat(), on_session="run/long")["id"]
        ended = tools.update_check_in(qid, end=True)
    assert ended["status"] == "ended" and "note" not in ended


# ── which activity completes a session: the week summary's rule (traen.plan.completion, WORKLOG D263) ──


@pytest.mark.parametrize("answered", [True, False], ids=["answered-on-the-saturday", "unanswered"])
def test_a_session_done_across_the_iso_week_edge_follows_its_activity(aid, answered):
    """Planned Monday 7 September (W37), run and linked the Saturday before (5 September, W36): a stale or
    legacy link, since no current writer links across the edge. The week summary reads one ISO week, but the
    check-in follows the link within OFF_DAY_REACH of the session: an answer on the Saturday answers the
    Monday, and without one the day is missing, never not done."""
    qid = _long_run_check_in(aid)
    monday, saturday = dt.date(2026, 9, 7), dt.date(2026, 9, 5)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_mon", monday)
        _done(s, "s_long_mon", saturday)
        if answered:
            _answer(s, qid, saturday)
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (monday, "answered" if answered else "missing", saturday)


def _commute_rule(s) -> None:
    """A standing bike commute: any 20-45 minute ride on a weekday is one of its legs."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    put_commitment(s, StandingCommitment.model_validate({
        "label": "Bike commute", "sport": "bike", "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 30.0, "estimated_load": 18.0}, "load_basis": "device",
        "consumes_availability": False, "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
    }))


@pytest.mark.parametrize(("sport", "minutes", "state"), [
    ("run", 55, "missing"),
    ("bike", 32, "not_done"),
], ids=["a-same-day-run", "a-commute-ride"])
def test_a_session_no_link_names_is_done_by_a_same_day_same_sport_activity(aid, sport, minutes, state):
    """The plan was written after the activity synced, so no stored link names the session: the week summary
    infers it done by a same-day activity of its sport, and so does the check-in (a missing answer, not a
    session not done). A commitment-shaped activity, a commute ride, never completes a planned session."""
    wednesday = dt.date(2026, 9, 9)
    with use_athlete(aid), open_session() as s:
        _commute_rule(s)
        _planned(s, f"s_{sport}_wed", wednesday, sport=sport, workout_type="easy" if sport == "run" else "endurance")
        _ran(s, wednesday, sport=SportType(sport), minutes=minutes, key=f"g-{sport}-wed")
    with use_subject(EMAIL):
        qid = tools.create_check_in(f"Legs after the {sport}, 0-10?", "scale_0_10", active_from="2026-09-07",
                                    active_to="2026-09-30", on_session=sport)["id"]
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (wednesday, state, None)


def test_two_activities_linked_to_one_session_the_planned_day_wins(aid):
    """The sync can link two runs to one session (the day before, date-shifted, and the planned day): the
    planned day's claims it, as in the week summary, so the session was done on its day."""
    qid = _long_run_check_in(aid)
    wednesday = dt.date(2026, 9, 9)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_wed", wednesday)
        _done(s, "s_long_wed", wednesday - dt.timedelta(days=1))
        _done(s, "s_long_wed", wednesday)
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (wednesday, "missing", None)


def test_today_is_asked_when_the_planned_day_claimant_of_todays_session_is_today(aid):
    """Today's session, linked by yesterday's run and by today's: today's claims it, so it was not done
    before its day and Today asks the check-in."""
    qid = _long_run_check_in(aid)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_today", TODAY)
        _done(s, "s_long_today", _d(-1))
        _done(s, "s_long_today", TODAY)
    with use_athlete(aid), open_session() as s:
        assert schedule.asked_today(s, _question(s, qid), today=TODAY)
        assert [q["id"] for q in store.get_state(s, TODAY.isoformat())["due_questions"]] == [qid]


@pytest.mark.parametrize(("off", "state"), [(7, "missing"), (8, "not_done")], ids=["7-days-off", "8-days-off"])
def test_a_link_completes_its_session_within_seven_days_of_its_day(aid, off, state):
    """OFF_DAY_REACH (E-S251): a link 7 days from its session's day completes it, so the unanswered day is
    missing; 8 days off the link dangles, and the day reads not done."""
    qid = _long_run_check_in(aid)
    ran = _d(-1)
    planned = ran - dt.timedelta(days=off)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_off", planned)
        _done(s, "s_long_off", ran)
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (planned, state, ran if state == "missing" else None)


def test_a_session_moved_beyond_the_reach_of_its_linked_activity_reads_not_done(aid):
    """A stale link: the long run planned on Sunday 30 August was run and linked that day, and the session
    was then moved to Wednesday 9 September, 10 days on (a row edit here: the past/done guard refuses it).
    Beyond OFF_DAY_REACH the link completes nothing: the Wednesday reads not done, the Sunday is not asked."""
    qid = _long_run_check_in(aid)
    sunday, wednesday = dt.date(2026, 8, 30), dt.date(2026, 9, 9)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_moved", sunday)
        _done(s, "s_long_moved", sunday)
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
        assert (day.day, day.state) == (sunday, "missing")
        row = s.query(PlanSession).filter(PlanSession.id == "s_long_moved").one()
        row.iso_week, row.day, row.ordinal = _plan_week(s, wednesday), wednesday.isoformat(), 0
        s.flush()
    with use_athlete(aid), open_session() as s:
        (day,) = schedule.schedule(s, _question(s, qid), None, today=TODAY).past
    assert (day.day, day.state, day.done_on) == (wednesday, "not_done", None)


def test_a_later_closer_fit_takes_the_session_and_the_check_in_asks_again_keeping_the_answer(aid):
    """WORKLOG D263, E-S125: a 60-minute run planned Wednesday; a 40-minute run on Tuesday linked to it and
    answered on Tuesday; then a 60-minute run today, Thursday, linked to it. Both are off the day, so the
    closer duration wins: today's run completes the session, the check-in is asked again today, and the
    Tuesday answer stays stored and listed."""
    qid = _long_run_check_in(aid)
    tuesday, wednesday = _d(-2), _d(-1)
    with use_athlete(aid), open_session() as s:
        _planned(s, "s_long_wed", wednesday, minutes=60)
        _done(s, "s_long_wed", tuesday, minutes=40)
        _answer(s, qid, tuesday)
    with use_athlete(aid), open_session() as s:
        q = _question(s, qid)
        (day,) = schedule.schedule(s, q, None, today=TODAY).past
        assert (day.day, day.state, day.done_on) == (wednesday, "answered", tuesday)
        assert not schedule.asked_today(s, q, today=TODAY)
        _done(s, "s_long_wed", TODAY, minutes=60)
    with use_athlete(aid), open_session() as s:
        q = _question(s, qid)
        assert schedule.asked_today(s, q, today=TODAY)
        assert [due["id"] for due in store.get_state(s, TODAY.isoformat())["due_questions"]] == [qid]
        assert schedule.schedule(s, q, None, today=TODAY).past == []  # Wednesday waits on today's answer
        view = list_interactions(s, _d(-7), today=TODAY)
    (check_in,) = view.check_ins
    assert (check_in.missing_days, check_in.not_done_days) == ([], [])
    assert [(a.question_id, a.date) for a in view.answers] == [(qid, tuesday.isoformat())]
