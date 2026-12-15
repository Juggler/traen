"""Step 4b: the interactive-layer REST endpoints, athlete-scoped over Postgres.

The completed-click is the manual-activity write path now: marking a session
done materialises a real ``ActivityResult`` row (same table as Garmin), and
un-marking deletes it again.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import text as sa_text

from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user
from traen.interactions import store

# A minimal, valid one-session week the completion tests toggle against.
WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_0123abcd45
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 32.0
"""


def _seed_week(athlete_id, yaml_text: str = WEEK_YAML) -> None:
    with use_athlete(athlete_id):
        seed_week(yaml_text, author="test", reason="seed")


def test_completion_comment_and_state_roundtrip(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _seed_week(aid)

    r = client.put("/api/sessions/s_0123abcd45/completion", json={"completed": True})
    assert r.status_code == 200
    body = r.json()
    assert body["completed"] is True
    assert body["activity"]["activity_key"].startswith("man_")
    assert body["activity"]["load_basis"] == "planned"  # the column's basis, as every read says it

    # The mark is a real activity row — it shows up in the activities index.
    acts = client.get("/api/activities").json()["activities"]
    assert len(acts) == 1
    # Manual rows use the same durable detail route as Garmin rows.
    detail = client.get(f"/api/activity/{body['activity']['activity_key']}")
    assert detail.status_code == 200

    r = client.post("/api/sessions/s_0123abcd45/comments", json={"body": "felt strong"})
    assert r.status_code == 201 and r.json()["body"] == "felt strong"

    state = client.get("/api/state").json()
    assert "completions" not in state  # overlay retired — status lives on the snapshot plan
    assert state["comments"]["s_0123abcd45"][0]["body"] == "felt strong"

    # Untoggle = delete (owner decision): the row disappears again.
    r = client.put("/api/sessions/s_0123abcd45/completion", json={"completed": False})
    assert r.status_code == 200 and r.json()["removed"] is not None
    assert client.get("/api/activities").json()["activities"] == []


STRENGTH_WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_1123abcd45
    day: tue
    sport: strength
    title: "Lower strength"
    purpose: maintain force capacity
    export_to_garmin: false
    prescription:
      description: restrained lower-body dose
      general_info:
        title: "Lower strength"
        purpose: maintain force capacity
        workout_type: lower
        # One working set is all this fixture needs for the set-capture path, so
        # the duration matches THAT and not a full session: a strength write is
        # refused when its authored minutes and its blocks disagree by more than
        # the tolerance band (STRENGTH_DURATION_OVERESTIMATED).
        estimated_duration_minutes: 10.0
        equipment_needed: [barbell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {mode: reps, sets: 1, reps: {min: 5, max: 6}, side: bilateral}
              load_prescription: {mode: kg, min: 80, max: 85}
              effort_target: {mode: rir, min: 2, max: 2}
"""


def test_strength_completion_accepts_validated_sets_and_serves_detail(client, monkeypatch):
    aid = provision_user("strength@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "strength@example.com")
    _seed_week(aid, STRENGTH_WEEK_YAML)
    strength_set = {
        "block_index": 0,
        "item_index": 0,
        "set_index": 1,
        "title": "Back squat",
        "program_exercise_id": "back-squat",
        "prescription_id": "lower-a-squat",
        "mode": "reps",
        "actual_reps": 5,
        "actual_load": 82.5,
        "load_unit": "kg",
        "load_semantics": "external",
        "side": "bilateral",
        "status": "done",
    }
    response = client.put(
        "/api/sessions/s_1123abcd45/completion",
        json={
            "completed": True,
            "strength": {
                "duration_minutes": 42,
                "rpe": 6,
                "feel": 4,
                "sets": [strength_set],
            },
        },
    )
    assert response.status_code == 200
    activity = response.json()["activity"]
    assert activity["strength_sets_count"] == 1
    assert activity["load_basis"] == "rpe"

    detail = client.get(f"/api/activity/{activity['activity_key']}")
    assert detail.status_code == 200
    assert detail.json()["strength_sets"][0]["actual_load"] == 82.5

    bad = client.put(
        "/api/sessions/s_1123abcd45/completion",
        json={
            "completed": True,
            "strength": {"sets": [{**strength_set, "side": "each_side"}]},
        },
    )
    assert bad.status_code == 409


def test_a_session_planned_after_today_is_refused_and_writes_nothing(client, monkeypatch):
    """BH-49: the tick books a session on its planned day, so a tick of next week's run
    booked load on a day that had not happened. Refused now (409), on the athlete's
    calendar; the SPA stops offering the toggle there (sessionView.js)."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    # 2026-W28's Tuesday is 7 July; it is 6 July, midday in Copenhagen.
    with time_machine.travel(dt.datetime(2026, 7, 6, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen")), tick=False):
        _seed_week(aid, WEEK_YAML)
        r = client.put("/api/sessions/s_0123abcd45/completion", json={"completed": True})
        assert r.status_code == 409
        assert "2026-07-07" in r.json()["detail"] and "after today" in r.json()["detail"]
        assert client.get("/api/activities").json()["activities"] == []


def test_completion_unknown_session_is_404(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    r = client.put("/api/sessions/s_ffffffffff/completion", json={"completed": True})
    assert r.status_code == 404


def test_the_404_follows_the_refusals_type_not_its_wording(client, monkeypatch):
    """E-9: the status once came from the substring "no plan session" in the refusal's text, so a reworded
    message turned the 404 into a 409."""
    from traen.sync import manual

    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    def _refuse(error):
        def _raise(*_a, **_k):
            raise error
        return _raise

    monkeypatch.setattr(manual, "remove_completion", _refuse(manual.NoPlanSession("that session is gone")))
    assert client.put("/api/sessions/s_ffffffffff/completion", json={"completed": False}).status_code == 404
    monkeypatch.setattr(manual, "remove_completion", _refuse(manual.ManualLogError("a recording holds it")))
    assert client.put("/api/sessions/s_ffffffffff/completion", json={"completed": False}).status_code == 409


def test_question_answer_reads_back_on_the_state(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    from traen.db.context import use_athlete

    with use_athlete(aid), open_session() as s:
        qid = store.create_question(s, "Foot pain 0-10?", "scale_0_10", "2000-01-01", "2100-01-01", "daily").id

    ans = client.post(f"/api/questions/{qid}/answers", json={"value": "4", "date": "2026-07-01"})
    assert ans.status_code == 201 and ans.json()["value"] == "4"

    state = client.get("/api/state?date=2026-07-01").json()
    assert state["due_questions"][0]["answer"] == "4"


def test_dashboard_input_is_stored(client, monkeypatch):
    """A comment and check-in answers naming a fever or pain, and a score above the old
    urgent floor: each is stored and read back."""
    from traen.timezone import athlete_today

    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with use_athlete(aid):
        today = athlete_today().isoformat()  # the day the route's gate measures "not after today" on
    with use_athlete(aid), open_session() as s:
        score = store.create_question(s, "Left calf pain (0-10)?", "scale_0_10", today, today, "daily").id
        words = store.create_question(s, "How do you feel?", "text", today, today, "daily").id
        once = store.create_question(s, "How did the ride feel?", "text", today, today, "once").id

    comment = client.post("/api/sessions/s_0123abcd45/comments", json={"body": "woke with a fever, the calf hurts"})
    assert comment.status_code == 201
    assert set(comment.json()) == {"id", "session_id", "body", "created_at"}
    answers = {score: "9", words: "fever since last night", once: "knee pain after the run"}
    for qid, value in answers.items():
        r = client.post(f"/api/questions/{qid}/answers", json={"value": value, "date": today})
        assert r.status_code == 201
        assert (r.json()["question_id"], r.json()["date"], r.json()["value"]) == (qid, today, value)

    state = client.get(f"/api/state?date={today}").json()
    assert [c["body"] for c in state["comments"]["s_0123abcd45"]] == ["woke with a fever, the calf hurts"]
    # Today shows the check-ins asked that day: an older one-off is asked on no day
    # (``traen.interactions.schedule``), though its answer is stored like any other.
    assert {q["id"]: q["answer"] for q in state["due_questions"]} == {score: "9", words: "fever since last night"}


def test_a_check_in_from_claude_is_on_the_dashboard_state_with_the_days_answer(client, monkeypatch):
    """The dashboard's check-ins are the daily questions the athlete's Claude schedules
    (``create_check_in``), read from ``/api/state``. The dashboard names no day: the state
    is read on the athlete's, the day ``create_check_in``, ``answer_check_in`` and Today's
    plan are keyed to, and says which day that was. Each day carries its own answer, and an
    answer posted for a day is that day's (the card posts the day it was given)."""
    from traen.app import tools
    from traen.app.surface import use_tool_caller
    from traen.db.tenancy import use_subject
    from traen.timezone import athlete_today

    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    with use_athlete(aid):
        today = athlete_today()  # the day create_check_in opens the window on, not the host's
    with use_subject("dev@example.com"), use_tool_caller("mcp"):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10",
                                         active_to=(today + dt.timedelta(days=6)).isoformat(),
                                         why="the knee swelled after the long run")
    tomorrow = (today + dt.timedelta(days=1)).isoformat()

    state = client.get("/api/state").json()
    assert state["date"] == today.isoformat()
    [due] = state["due_questions"]
    # No cadence or channel: which day a check-in is asked is the server's rule alone.
    assert due == {"id": check_in["id"], "prompt": "Left knee pain 0-10?", "kind": "scale_0_10",
                   "why": "the knee swelled after the long run", "answer": None}
    posted = client.post(f"/api/questions/{check_in['id']}/answers", json={"value": "3", "date": state["date"]})
    assert posted.status_code == 201
    assert client.get("/api/state").json()["due_questions"][0]["answer"] == "3"
    with use_subject("dev@example.com"), use_tool_caller("mcp"):
        # Claude reads the dashboard's answer, on the same day.
        [answer] = tools.list_interactions()["answers"]
    assert (answer["question_id"], answer["date"], answer["value"]) == (check_in["id"], today.isoformat(), "3")
    assert client.get(f"/api/state?date={tomorrow}").json()["due_questions"][0]["answer"] is None
    # A revision replaces the day's answer rather than adding a second.
    client.post(f"/api/questions/{check_in['id']}/answers", json={"value": "2", "date": today.isoformat()})
    assert client.get(f"/api/state?date={today.isoformat()}").json()["due_questions"][0]["answer"] == "2"


# ── the card's answer meets the tool's gates (WP31 fix 1) ────────────────────
#
# The route and ``answer_check_in`` write through the one gated writer,
# ``store.record_check_in_answer``: a day after the athlete's today, a day outside the
# check-in's window and a value that does not fit its kind are refused (409, the
# writer's reason as ``detail``) and store nothing. Noon UTC on 10 September is the same
# day in Copenhagen, the provisioned athlete's zone.
GATE_NOON = dt.datetime(2026, 9, 10, 12, 0, tzinfo=dt.UTC)


def _gate_check_in(aid, kind: str = "scale_0_10", window=("2026-09-07", "2026-09-13")) -> str:
    with use_athlete(aid), open_session() as s:
        return store.create_question(s, "Left knee pain 0-10?" if kind == "scale_0_10" else "Any pain?", kind,
                                     *window, "daily").id


def _stored_answers(aid, qid: str) -> list[tuple[str, str, str]]:
    from sqlalchemy import select

    from traen.db.interactions_models import Answer

    with use_athlete(aid), open_session() as s:
        return [(a.answer_date, a.value, a.source) for a in s.execute(
            select(Answer).where(Answer.question_id == qid).order_by(Answer.answer_date)).scalars()]


@pytest.mark.parametrize(
    ("kind", "value", "day", "reason"),
    [
        ("scale_0_10", "3", "2026-09-11", "has not happened yet"),
        ("scale_0_10", "3", "2026-09-06", "outside the check-in's window"),
        ("scale_0_10", "11", "2026-09-10", "whole number from 0 to 10"),
        ("scale_0_10", "lots", "2026-09-10", "whole number from 0 to 10"),
        ("bool", "maybe", "2026-09-10", "takes yes or no"),
    ],
    ids=["future-day", "outside-window", "scale-above-10", "scale-not-a-number", "yes-no-other-word"],
)
def test_a_card_answer_the_tool_would_refuse_is_refused_and_stores_nothing(client, monkeypatch, kind, value, day,
                                                                          reason):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    qid = _gate_check_in(aid, kind)
    with time_machine.travel(GATE_NOON, tick=False):
        r = client.post(f"/api/questions/{qid}/answers", json={"value": value, "date": day})
    assert r.status_code == 409
    assert isinstance(r.json()["detail"], str) and reason in r.json()["detail"]
    assert _stored_answers(aid, qid) == []


def test_a_valid_card_answer_is_stored_as_the_dashboards_and_reports_like_the_tool(client, monkeypatch):
    """The answer the tool would take is stored, normalised as the tool stores it, with the
    dashboard as its source; the response is the writer's (``changed``, ``previous``)."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    scale, yes_no = _gate_check_in(aid), _gate_check_in(aid, "bool")
    with time_machine.travel(GATE_NOON, tick=False):
        first = client.post(f"/api/questions/{scale}/answers", json={"value": "07", "date": "2026-09-10"})
        again = client.post(f"/api/questions/{scale}/answers", json={"value": "7", "date": "2026-09-10"})
        revised = client.post(f"/api/questions/{scale}/answers", json={"value": "4"})  # no date: the athlete's today
        yes = client.post(f"/api/questions/{yes_no}/answers", json={"value": "Yes", "date": "2026-09-09"})
    assert first.status_code == 201
    assert first.json() == {"question_id": scale, "date": "2026-09-10", "value": "7", "prompt": "Left knee pain 0-10?",
                            "kind": "scale_0_10", "changed": True}
    assert (again.status_code, again.json()["changed"]) == (201, False)
    assert (revised.status_code, revised.json()["changed"], revised.json()["previous"]) == (201, True, "7")
    assert yes.status_code == 201 and yes.json()["value"] == "yes"
    assert _stored_answers(aid, scale) == [("2026-09-10", "4", "dashboard")]
    assert _stored_answers(aid, yes_no) == [("2026-09-09", "yes", "dashboard")]


def test_a_card_answer_changed_on_the_dashboard_keeps_the_earlier_one(client, monkeypatch):
    """The card's route keeps what an answer was before a different value replaced it: one
    ``answer_history`` row with the earlier value, source and time; the same value again adds none."""
    from sqlalchemy import select

    from traen.db.interactions_models import AnswerHistory

    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    qid = _gate_check_in(aid)
    with time_machine.travel(GATE_NOON, tick=False):
        client.post(f"/api/questions/{qid}/answers", json={"value": "7", "date": "2026-09-10"})
    with time_machine.travel(GATE_NOON + dt.timedelta(minutes=5), tick=False):
        changed = client.post(f"/api/questions/{qid}/answers", json={"value": "4", "date": "2026-09-10"})
        again = client.post(f"/api/questions/{qid}/answers", json={"value": "4", "date": "2026-09-10"})
    assert (changed.status_code, changed.json()["previous"], again.json()["changed"]) == (201, "7", False)
    with use_athlete(aid), open_session() as s:
        history = [(h.question_id, h.answer_date, h.value, h.source, h.answered_at)
                   for h in s.execute(select(AnswerHistory)).scalars()]
    assert history == [(qid, "2026-09-10", "7", "dashboard", GATE_NOON.isoformat())]
    assert _stored_answers(aid, qid) == [("2026-09-10", "4", "dashboard")]


def test_a_card_answer_for_a_basic_format_day_is_stored_as_the_iso_day(client, monkeypatch):
    """``20260909`` is 9 September: stored as ``2026-09-09``, as the tool stores it, so the
    day's one answer is one row, and the gates compare that day, not its spelling."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    qid = _gate_check_in(aid)
    with time_machine.travel(GATE_NOON, tick=False):
        r = client.post(f"/api/questions/{qid}/answers", json={"value": "3", "date": "20260909"})
        again = client.post(f"/api/questions/{qid}/answers", json={"value": "3", "date": "2026-09-09"})
        late = client.post(f"/api/questions/{qid}/answers", json={"value": "3", "date": "20260914"})
    assert (r.status_code, r.json()["date"]) == (201, "2026-09-09")
    assert (again.status_code, again.json()["changed"]) == (201, False)
    assert late.status_code == 409 and "has not happened yet" in late.json()["detail"]
    assert _stored_answers(aid, qid) == [("2026-09-09", "3", "dashboard")]


@pytest.mark.parametrize("day", ["yesterday", "2026-09-31", "2026-W37", ""])
def test_a_card_answer_for_a_day_that_is_not_a_date_is_refused(client, monkeypatch, day):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    qid = _gate_check_in(aid)
    with time_machine.travel(GATE_NOON, tick=False):
        r = client.post(f"/api/questions/{qid}/answers", json={"value": "3", "date": day})
    assert r.status_code == 409
    assert "date must be" in r.json()["detail"]
    assert _stored_answers(aid, qid) == []


def test_the_writer_itself_normalises_the_day_and_refuses_one_that_is_not_a_date():
    """Every caller meets the one rule: the writer parses the day it is given."""
    aid = provision_user("dev@example.com")
    qid = _gate_check_in(aid)
    today = dt.date(2026, 9, 10)
    with use_athlete(aid), open_session() as s:
        out = store.record_check_in_answer(s, qid, "3", "20260909", source="dashboard", today=today)
        assert out["date"] == "2026-09-09"
        with pytest.raises(ValueError, match=r"date must be an ISO date \(YYYY-MM-DD\): 'soon'"):
            store.record_check_in_answer(s, qid, "3", "soon", source="dashboard", today=today)
        with pytest.raises(ValueError, match="date must be a day, not a week"):
            store.record_check_in_answer(s, qid, "3", "2026W37", source="dashboard", today=today)
    assert _stored_answers(aid, qid) == [("2026-09-09", "3", "dashboard")]


def test_interactions_rejects_bad_ids(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    assert client.put("/api/sessions/not-a-session/completion", json={"completed": True}).status_code == 400
    assert client.post("/api/questions/not-a-q/answers", json={"value": "1"}).status_code == 400


def test_completions_are_athlete_scoped(client, monkeypatch):
    alice = provision_user("alice@example.com")
    provision_user("bob@example.com")
    _seed_week(alice)

    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    assert client.put("/api/sessions/s_0123abcd45/completion", json={"completed": True}).status_code == 200
    assert len(client.get("/api/activities").json()["activities"]) == 1

    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert client.get("/api/activities").json()["activities"] == []  # Alice's row is invisible (RLS)


def test_completion_rejects_non_bool(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    # StrictBool: a JSON string is not silently coerced (bool("false") used to be True).
    r = client.put("/api/sessions/s_0123abcd45/completion", json={"completed": "false"})
    assert r.status_code == 422


def test_answer_to_unknown_question_is_404(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    # Well-formed id, but no such question in this athlete's scope.
    r = client.post("/api/questions/q_deadbeef00/answers", json={"value": "3"})
    assert r.status_code == 404


def test_session_timer_start_stop_and_restore(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    started = client.post("/api/sessions/s_1123abcd45/timer/start")
    assert started.status_code == 200
    body = started.json()
    assert body["running"] is True and body["ended_at"] is None
    assert body["elapsed_seconds"] >= 0

    # Pressing start twice keeps the first press — the elapsed count must not reset.
    again = client.post("/api/sessions/s_1123abcd45/timer/start").json()
    assert again["started_at"] == body["started_at"]

    # A reload restores the running clock from the row, not from the browser.
    timers = client.get("/api/state").json()["timers"]
    assert timers["s_1123abcd45"]["running"] is True
    assert timers["s_1123abcd45"]["started_at"] == body["started_at"]

    stopped = client.post("/api/sessions/s_1123abcd45/timer/stop").json()
    assert stopped["running"] is False and stopped["ended_at"] is not None
    # Idempotent: a second stop returns the frozen total rather than extending it.
    assert client.post("/api/sessions/s_1123abcd45/timer/stop").json() == stopped
    assert client.get("/api/state").json()["timers"]["s_1123abcd45"]["ended_at"] == stopped["ended_at"]

    # Starting a finished session again is a fresh clock.
    restarted = client.post("/api/sessions/s_1123abcd45/timer/start").json()
    assert restarted["running"] is True and restarted["started_at"] != body["started_at"]


def test_two_first_starts_at_once_return_the_one_running_timer():
    """Two first presses overlapping: both looked, found no timer and inserted, and the second failed
    on the timer's key once the first committed. The second's insert now waits on the first's, lands
    nothing, and returns the timer the first started."""
    aid = provision_user("dev@example.com")
    holding, release = threading.Event(), threading.Event()
    timers: list[dict] = []
    errors: list[BaseException] = []

    def _press(hold: bool) -> None:
        try:
            with use_athlete(aid), open_session() as s:
                timers.append(store.start_timer(s, "s_1123abcd45"))
                if hold:
                    holding.set()
                    release.wait(timeout=20)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)
            holding.set()

    def _second_waits() -> bool:
        with get_engine().connect() as c:
            return bool(c.execute(sa_text(
                "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
                " WHERE NOT l.granted AND a.datname = current_database()"
            )).scalar_one())

    first, second = threading.Thread(target=_press, args=(True,)), threading.Thread(target=_press, args=(False,))
    first.start()
    try:
        assert holding.wait(timeout=10)
        second.start()
        for _ in range(100):
            if not second.is_alive() or _second_waits():
                break
            time.sleep(0.05)
    finally:
        release.set()
        first.join(timeout=20)
        if second.ident is not None:
            second.join(timeout=20)
    assert not errors, errors
    assert [(t["started_at"], t["running"]) for t in timers] == [(timers[0]["started_at"], True)] * 2


def test_session_timer_discard_and_missing(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")

    # Stopping a session that was never started says so rather than inventing one.
    assert client.post("/api/sessions/s_1123abcd45/timer/stop").status_code == 404

    client.post("/api/sessions/s_1123abcd45/timer/start")
    assert client.delete("/api/sessions/s_1123abcd45/timer").json()["discarded"] is True
    assert client.get("/api/state").json()["timers"] == {}
    # Idempotent — discarding nothing is not an error.
    assert client.delete("/api/sessions/s_1123abcd45/timer").json()["discarded"] is False

    assert client.post("/api/sessions/not-a-session/timer/start").status_code == 400
    assert client.post("/api/sessions/not-a-session/timer/stop").status_code == 400
    assert client.delete("/api/sessions/not-a-session/timer").status_code == 400


def test_session_timers_are_athlete_scoped(client, monkeypatch):
    provision_user("alice@example.com")
    provision_user("bob@example.com")

    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    client.post("/api/sessions/s_1123abcd45/timer/start")

    monkeypatch.setenv("DEV_SUBJECT", "bob@example.com")
    assert client.get("/api/state").json()["timers"] == {}  # Alice's clock is invisible (RLS)
    # Same session id, a clock of Bob's own — the natural key is per athlete.
    assert client.post("/api/sessions/s_1123abcd45/timer/start").status_code == 200
    assert client.delete("/api/sessions/s_1123abcd45/timer").json()["discarded"] is True

    monkeypatch.setenv("DEV_SUBJECT", "alice@example.com")
    assert client.get("/api/state").json()["timers"]["s_1123abcd45"]["running"] is True
