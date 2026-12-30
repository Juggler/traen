"""The coach's wake-ups (``traen.coach.wake_ups``): what wakes it, what may be set, and how each one ends.

The world is the events' own (``test_coach_events``): Copenhagen, Wednesday 14 October 2026 at 10:00, a runner with a
threshold run every Tuesday, recorded up to Sunday the 11th and planned through Saturday the 17th."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select, update

from tests.traen.activity_fixtures import add_activity
from tests.traen.test_coach_events import (  # noqa: F401 - `world` is a fixture
    KEY,
    NOW,
    TODAY,
    _plan,
    _question,
    _run,
    _sid,
    _utc,
    world,
)
from traen.app.surface import channel_of
from traen.chat.tools import COACH_CALLER
from traen.coach import wake_ups
from traen.coach.wake_ups import Trigger
from traen.db.coach_chat_models import CoachThread, CoachTurn, CoachWakeUp
from traen.db.coach_models import PlanSession
from traen.db.interactions_models import Answer, Question
from traen.enums import SportType
from traen.refusal import Refused

pytestmark = pytest.mark.usefixtures("copenhagen_midday")
DAY = dt.timedelta(days=1)
THURSDAY, SATURDAY, NEXT_MONDAY = TODAY + DAY, TODAY + 3 * DAY, TODAY + 5 * DAY
TOMORROW = NOW + DAY


def _set(s, *trigger: str, latest: dt.date = NEXT_MONDAY, awaited: bool = False,
         note: str = "Settle Saturday once Thursday is in.") -> str:
    return wake_ups.add(s, note=note, latest=latest, awaited=awaited, now=NOW,
                        trigger=Trigger(*trigger) if trigger else None).id


def _due(s, now: dt.datetime = TOMORROW) -> list[tuple[str, str]]:
    s.flush()
    return [(e.ref, e.by) for e in wake_ups.due(s, now=now)]


def _said(s, now: dt.datetime = TOMORROW) -> str:
    s.flush()
    (one,) = wake_ups.standing(s, now=now)
    return one.said


def test_the_coachs_own_channel_is_the_one_its_records_carry():
    assert wake_ups.OWN == channel_of(COACH_CALLER)


# ── what wakes it ─────────────────────────────────────────────────────────────────────────────────────────────
def test_a_session_wakes_it_once_it_is_in_wherever_it_was_moved(world):  # noqa: F811
    ref, friday = _sid(THURSDAY), THURSDAY + DAY
    waits = _set(world, "session", ref)
    assert _due(world) == []
    assert _said(world) == f"Session {ref} (run, Thursday 2026-10-15) has no recording or log yet."
    assert _said(world, TOMORROW + DAY).endswith("has no recording or log, and its day is over.")
    world.execute(update(PlanSession).where(PlanSession.id == ref).values(day="fri"))
    assert _due(world, TOMORROW + DAY) == [] and "Friday 2026-10-16" in _said(world, TOMORROW + DAY)

    add_activity(world, _utc(friday, 7), minutes=50, planned_session_id=ref,
                 raw_fields={"ingested_at": _utc(friday, 9)})

    (event,) = wake_ups.due(world, now=TOMORROW + DAY)
    assert (event.kind, event.ref, event.by, event.day, event.at) == (
        "wake_up", waits, "sooner", friday, _utc(friday, 9))
    assert event.line == (
        f"Your wake-up {waits}, set Wednesday 2026-10-14 for Monday 2026-10-19 at the latest: \"Settle Saturday once "
        f"Thursday is in.\" Session {ref} (run, Friday 2026-10-16) has a recording or log.")


def test_a_session_out_of_the_plan_leaves_the_latest_day_which_stays_until_it_is_sent(world):  # noqa: F811
    ref = _sid(SATURDAY)
    waits = _set(world, "session", ref, awaited=True)
    world.delete(world.scalar(select(PlanSession).where(PlanSession.id == ref)))
    begins = dt.datetime.combine(NEXT_MONDAY, dt.time.min, tzinfo=NOW.tzinfo)
    assert _due(world, begins - dt.timedelta(minutes=1)) == []
    assert _said(world) == f"Session {ref} is no longer in the plan."
    assert _due(world, begins) == [(waits, "latest")]
    (event,) = wake_ups.due(world, now=begins + 9 * DAY)
    assert (event.kind, event.day, event.at) == ("promise", NEXT_MONDAY, _utc(NEXT_MONDAY, 0))
    assert event.line.endswith(f"Its latest day has come. Session {ref} is no longer in the plan. You told me that you "
                               "would look.")


def test_what_the_coach_logged_itself_does_not_wake_it_and_the_recording_does(world):  # noqa: F811
    logged = add_activity(world, _utc(KEY, 7), minutes=50, planned_session_id=_sid(KEY), provider="manual",
                          generated_by=wake_ups.OWN, raw_fields={"ingested_at": _utc(TODAY, 9)})
    waits = _set(world, "session", _sid(KEY))
    assert _due(world) == [] and _said(world).endswith("is logged, by you.")
    world.delete(logged)
    world.flush()
    _run(world, KEY, arrived=_utc(TODAY, 11))
    assert _due(world) == [(waits, "sooner")]


@pytest.mark.parametrize(("kind", "wakes"), [
    ("run", True), ("run/easy", True), ("run/threshold", False), ("swim", False),
])
def test_the_next_session_of_a_kind_is_the_first_to_come_in_from_the_day_it_was_set(world, kind, wakes):  # noqa: F811
    waits = _set(world, "next", kind)
    _run(world, KEY, arrived=_utc(TODAY, 12))  # Tuesday's, however late it comes
    assert _due(world) == []
    _run(world, THURSDAY, arrived=_utc(THURSDAY, 9), key="act-easy")
    assert _due(world) == ([(waits, "sooner")] if wakes else [])
    assert _said(world) == (f"The next {kind} session is in: activity act-easy, Thursday 2026-10-15." if wakes
                            else f"No {kind} session has come in since.")


def test_a_ride_of_the_same_morning_is_the_next_and_a_commute_never_is(world, monkeypatch):  # noqa: F811
    waits = _set(world, "next", "bike")
    monkeypatch.setattr(wake_ups, "commitment_shaped_activity_ids",
                        lambda _s, found, resolving_session_ids: {str(a.id) for a in found if a.duration_minutes < 30})
    add_activity(world, _utc(TODAY, 8), sport=SportType.BIKE, minutes=20, raw_fields={"ingested_at": _utc(TODAY, 11)})
    assert _due(world) == []
    add_activity(world, _utc(TODAY, 6), sport=SportType.BIKE, minutes=90, key="act-ride",
                 raw_fields={"ingested_at": _utc(TODAY, 12)})
    assert _due(world) == [(waits, "sooner")] and "act-ride" in _said(world)


def _answered(s, value: str, at: dt.datetime, source: str = "dashboard", day: dt.date = TODAY) -> None:
    s.add(Answer(question_id="q_calf", answer_date=day.isoformat(), value=value, source=source,
                 created_at=at.replace(tzinfo=dt.UTC).isoformat()))


@pytest.mark.parametrize(("level", "value", "wakes"), [(">=4", "4", True), (">=4", "3", False), (None, "3", True)])
def test_an_answer_wakes_it_at_its_level_or_any_where_it_names_none(db_session, level, value, wakes):
    _question(db_session, "q_calf", "scale_0_10")
    _answered(db_session, "9", _utc(TODAY, 9), day=KEY)  # given before the wake-up was set
    waits = _set(db_session, "answer", "q_calf", *([level] if level else []))
    _answered(db_session, value, _utc(TODAY, 11))
    at = f" at {level}" if level else ""
    assert _due(db_session) == ([(waits, "sooner")] if wakes else [])
    assert _said(db_session) == (f"Check-in q_calf has an answer{at}, for Wednesday 2026-10-14." if wakes
                                 else f"Check-in q_calf has had no answer{at} since.")


def test_an_answer_the_coach_wrote_down_itself_does_not_wake_it(db_session):
    _question(db_session, "q_calf", "bool")
    _set(db_session, "answer", "q_calf", "Yes")
    _answered(db_session, "yes", _utc(TODAY, 11), source=wake_ups.OWN)
    assert _due(db_session) == []


# ── what may be set ───────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(("trigger", "latest", "said"), [
    ((), TODAY, "latest is a day from Thursday 2026-10-15 to Wednesday 2026-11-11"),
    ((), TODAY + 29 * DAY, "not Thursday 2026-11-12"),
    (("session", "s_nowhere"), NEXT_MONDAY, "no session 's_nowhere' in the plan"),
    (("session", _sid(dt.date(2026, 10, 10))), NEXT_MONDAY, "already has a recording or log"),
    (("session", _sid(SATURDAY)), SATURDAY, "is not before Saturday 2026-10-17"),
    (("next", "run/lang"), NEXT_MONDAY, "carry no workout type|no workout type 'lang'"),
    (("next", "daily"), NEXT_MONDAY, "next_session sport must be one of"),
    (("answer", "q_nowhere"), NEXT_MONDAY, "no check-in with id 'q_nowhere'"),
    (("answer", "q_over"), NEXT_MONDAY, "q_over is not asked any more"),
    (("answer", "q_calf", "4"), NEXT_MONDAY, "answer of a 0-10 check-in is >=N or <=N"),
])
def test_a_wake_up_that_could_never_come_is_refused(world, trigger, latest, said):  # noqa: F811
    _question(world, "q_calf", "scale_0_10")
    _question(world, "q_over", "scale_0_10")
    world.execute(update(Question).where(Question.id == "q_over").values(active_to=KEY.isoformat()))
    with pytest.raises(Refused, match=said):
        _set(world, *trigger, latest=latest)
    assert wake_ups.open_ones(world) == []


def test_yesterdays_session_may_be_waited_for_and_one_no_recording_can_match_any_more_may_not(db_session):
    old = TODAY - 9 * DAY
    _plan({old: "easy", KEY: "threshold"})
    with pytest.raises(Refused, match="too long ago"):
        _set(db_session, "session", _sid(old))
    assert _set(db_session, "session", _sid(KEY))


def test_the_same_wake_up_twice_is_one_and_a_sixth_is_refused(db_session):
    first = _set(db_session, "next", " Run / Easy ")
    assert _set(db_session, "next", "run/easy") == first
    held = [first, *(_set(db_session, note=f"Look at {n}.") for n in range(wake_ups.AT_ONCE - 1))]
    with pytest.raises(Refused, match="as many as there may be") as refused:
        _set(db_session, note="One more.")
    assert refused.value.code == "WAKE_UPS_FULL" and all(ref in str(refused.value) for ref in held)
    wake_ups.close(db_session, held[:1], now=NOW)
    assert _set(db_session, note="One more.") not in held


# ── how one ends ──────────────────────────────────────────────────────────────────────────────────────────────
def _turn(s) -> CoachTurn:
    thread = CoachThread()
    s.add(thread)
    s.flush()
    turn = CoachTurn(thread_id=thread.id, athlete_seq=1, status="done")
    s.add(turn)
    s.flush()
    return turn


def test_one_that_woke_the_coach_is_over_unless_its_look_failed(db_session):
    waits = _set(db_session, latest=THURSDAY)
    row = db_session.get(CoachWakeUp, waits)
    turn = _turn(db_session)
    wake_ups.woke(db_session, wake_ups.due(db_session, now=TOMORROW), turn.id, now=TOMORROW)
    assert (row.ended, row.turn_id, _due(db_session)) == ("latest", turn.id, [])
    assert wake_ups.close(db_session, [waits], now=TOMORROW) == [] and row.ended == "latest", "it had ended"

    wake_ups.reopen(db_session, turn.id)
    assert (row.ended, row.ended_at, row.turn_id) == (None, None, None) and _due(db_session) == [(waits, "latest")]
    assert wake_ups.close(db_session, [waits], now=TOMORROW) == [waits] and row.ended == "closed"
    with pytest.raises(Refused, match="no wake-up with id wake_nowhere"):
        wake_ups.close(db_session, [waits, "wake_nowhere"], now=TOMORROW)


def test_a_review_ends_what_was_due_for_the_coach_alone(db_session):
    own, promised = _set(db_session, latest=THURSDAY), _set(db_session, latest=THURSDAY, awaited=True)
    ahead = _set(db_session, latest=SATURDAY)
    wake_ups.reviewed(db_session, began=_utc(THURSDAY, 0) - dt.timedelta(minutes=1), now=TOMORROW)
    assert len(wake_ups.open_ones(db_session)) == 3, "none was due as that review began"
    wake_ups.reviewed(db_session, began=_utc(THURSDAY, 3), now=TOMORROW)
    assert {row.id for row in wake_ups.open_ones(db_session)} == {promised, ahead}
    assert db_session.get(CoachWakeUp, own).ended == "reviewed"


# ── what the coach reads ──────────────────────────────────────────────────────────────────────────────────────
def test_a_wake_up_reads_as_it_was_set_and_its_note_stays_out_of_the_system_line(world):  # noqa: F811
    _question(world, "q_calf", "scale_0_10")
    waits = _set(world, "session", _sid(THURSDAY), awaited=True)
    asked = _set(world, "answer", "q_calf", ">=4", latest=THURSDAY)
    first, second = wake_ups.standing(world, now=TOMORROW)
    assert wake_ups.view(first) == {
        "id": asked, "note": "Settle Saturday once Thursday is in.", "latest": "2026-10-15", "check_in": "q_calf",
        "answer": ">=4", "athlete_waits": False, "set_on": "2026-10-14",
        "now": "Check-in q_calf has had no answer at >=4 since.", "due_since": "2026-10-15"}
    assert wake_ups.view(second)["session"] == _sid(THURSDAY) and "due_since" not in wake_ups.view(second)
    assert wake_ups.in_brief(first) == (
        f"{asked} (Thursday 2026-10-15 at the latest, sooner with an answer to check-in q_calf at >=4, due since "
        "Thursday 2026-10-15)")
    assert wake_ups.in_brief(second) == (
        f"{waits} (Monday 2026-10-19 at the latest, sooner with session {_sid(THURSDAY)}, the athlete waits)")
