"""The coach's ``wake_ups`` tool, and a wake-up from the reply it is set in to the look it starts.

What wakes the coach has its own tests (``tests/traen/test_coach_wake_ups.py``), and so have the looks
(``test_looks.py``), whose made-up week this module goes on from: a Wednesday at 10:00 with looks on."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import select
from sqlalchemy import text as sql

from tests.traen.activity_fixtures import add_activity
from tests.traen.chat.conftest import SUBJECT
from tests.traen.chat.fakes import compaction as compaction_reply
from tests.traen.chat.fakes import settle, status_error, text, tool_call
from tests.traen.chat.night import next_monday_night, switch_on
from tests.traen.chat.test_looks import (  # noqa: F401 - fixtures among them
    HOUR,
    MINUTE,
    _add,
    _due,
    _event,
    _look,
    _looked,
    _naive,
    _next,
    happened,
    looking,
    told,
)
from traen.chat import admin, looks, store
from traen.chat.tools import NOTHING_WAKES, CoachTools
from traen.coach import wake_ups
from traen.coach.events import Event
from traen.db.coach_chat_models import CoachThread, CoachWakeUp
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall
from traen.timezone import athlete_day

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio]


@pytest.fixture
def tools(athlete):
    with use_athlete(athlete), open_session() as s:
        thread = store.locked_thread(s, create=True)
        thread.between_reviews = True
        thread_id = thread.id
        s.commit()
    return CoachTools(athlete_id=athlete, subject=SUBJECT, thread_id=thread_id, pubmed_url="")


def _ahead(days: int) -> str:
    return (athlete_day(dt.datetime.now(dt.UTC)) + dt.timedelta(days=days)).isoformat()


async def _call(tools, **arguments) -> dict:
    outcome = await tools.call("wake_ups", arguments)
    assert not outcome.is_error, outcome.text
    return json.loads(outcome.text)


def _stored(athlete) -> list[tuple[str, str | None]]:
    with use_athlete(athlete), open_session() as s:
        return [(row.note, row.ended) for row in s.scalars(select(CoachWakeUp).order_by(CoachWakeUp.created_at))]


async def test_set_close_and_list_always_answer_with_every_open_wake_up(athlete, tools):
    assert await _call(tools) == {"open": [], "room_for": wake_ups.AT_ONCE}
    first = await _call(tools, set={"note": "See if the calf held.", "latest": _ahead(3), "athlete_waits": True,
                                    "next_session": "run/long"})
    (one,) = first["open"]
    assert first["set"] == one["id"] and first["room_for"] == wake_ups.AT_ONCE - 1
    assert (one["note"], one["latest"], one["next_session"], one["athlete_waits"], one["now"]) == (
        "See if the calf held.", _ahead(3), "run/long", True, "No run/long session has come in since.")

    replaced = await _call(tools, close=[one["id"]], set={"note": "Look at the week.", "latest": _ahead(5),
                                                          "athlete_waits": False})
    assert replaced["closed"] == [one["id"]] and [o["note"] for o in replaced["open"]] == ["Look at the week."]
    again = await _call(tools, close=[one["id"]])
    assert (again["closed"], again["had_ended"]) == ([], [one["id"]])
    assert _stored(athlete) == [("See if the calf held.", "closed"), ("Look at the week.", None)]


@pytest.mark.parametrize(("arguments", "said", "code"), [
    ({"set": {"note": "x", "latest": "today", "athlete_waits": False}}, "latest is a day from", "REFUSED"),
    ({"set": {"note": "x", "latest": "soon", "athlete_waits": False, "session": "s_made_up"}}, "no session 's_made_up'",
     "NO_SUCH_SESSION"),
    ({"set": {"note": "x", "latest": "soon", "athlete_waits": False, "session": "s_1", "check_in": "q_1"}},
     "takes one of session, next_session and check_in", "INVALID_ARGUMENTS"),
    ({"set": {"note": "x", "latest": "soon", "athlete_waits": False, "answer": ">=4"}}, "answer goes with check_in",
     "INVALID_ARGUMENTS"),
    ({"set": {"note": "x", "latest": "soon"}}, "athlete_waits", "INVALID_ARGUMENTS"),
    ({"close": ["wake_made_up"]}, "no wake-up with id wake_made_up", "NO_SUCH_WAKE_UP"),
    ({"set": {"note": "a\x00b", "latest": "soon", "athlete_waits": False}}, "cannot be stored", "FORMAT"),
])
async def test_a_refusal_says_why_changes_nothing_and_is_recorded_by_its_code(athlete, tools, arguments, said, code):
    held = (await _call(tools, set={"note": "Keep me.", "latest": _ahead(2), "athlete_waits": False}))["set"]
    if wanted := arguments.get("set"):
        wanted = wanted | {"latest": {"today": _ahead(0), "soon": _ahead(4)}[wanted["latest"]]}
        arguments = {"set": wanted, "close": [held]}

    outcome = await tools.call("wake_ups", arguments)

    assert outcome.is_error and outcome.text.startswith("ERROR: ") and said in outcome.text
    assert _stored(athlete) == [("Keep me.", None)]
    with use_athlete(athlete), open_session() as s:
        assert [(c.outcome, c.refusal_code) for c in s.scalars(select(ToolCall).where(
            ToolCall.tool == "wake_ups").order_by(ToolCall.called_at))] == [("ok", None), ("refused", code)]


async def test_where_nobody_looks_between_reviews_the_tool_says_that_nothing_wakes_it(athlete, tools):
    with use_athlete(athlete), open_session() as s:
        s.scalar(select(CoachThread)).between_reviews = False
        s.commit()
    assert (await _call(tools))["note"] == NOTHING_WAKES


# ── from the reply it is set in to the look it starts ─────────────────────────────────────────────────────────
def _wakes(athlete) -> list[CoachWakeUp]:
    with use_athlete(athlete), open_session() as s:
        return list(s.scalars(select(CoachWakeUp).order_by(CoachWakeUp.id)))


def _wake(ref: str, latest: dt.datetime, *, awaited: bool = False, days_ago: int = 3) -> CoachWakeUp:
    """One set ``days_ago`` before its latest day, whose morning it waits for alone."""
    return CoachWakeUp(id=ref, note="Look at the week.", awaited=awaited, latest=athlete_day(latest),
                       created_at=_naive(latest - dt.timedelta(days=days_ago)))


async def test_what_the_coach_said_it_would_look_at_wakes_it_once_and_the_athlete_hears(
        athlete, fake, looking, clock, happened, told):  # noqa: F811
    """The next run settles Saturday: it comes in before the latest day and is left 45 minutes for their word on it;
    nothing changes, and they are told."""
    fake.add(tool_call("wake_ups", {"set": {"note": "Does Saturday stand after the next run?", "athlete_waits": True,
                                            "latest": athlete_day(clock["now"] + 48 * HOUR).isoformat(),
                                            "next_session": "run"}}),
             text("I'll look at your next run before I settle Saturday."))
    await looking.send(athlete, "Does Saturday stand?")
    await settle(looking)
    told.clear()  # the reply's own push
    [one] = _wakes(athlete)
    clock["now"] += 3 * HOUR
    await looking.sweep_once()
    assert _looked(athlete) == [], "nothing has come yet"

    with use_athlete(athlete), open_session() as s:
        add_activity(s, _naive(clock["now"] - HOUR), key="act-run", raw_fields={"ingested_at": _naive(clock["now"])})
        s.commit()
    clock["now"] += 40 * MINUTE
    assert _due(athlete, clock["now"]) == [], "their word on it may still come"
    clock["now"] += 5 * MINUTE
    fake.add(tool_call("close_look", {"mattered": [1], "asks_athlete": False}), text("It held. Saturday stands."))
    await looking.sweep_once()
    await settle(looking)

    said, line = (block["content"] for block in fake.requests[-1]["messages"][-4:-2])
    assert f"because you asked to be woken now. I may not be reading along. What is new, by fixed rules:\n\n1. Your " \
           f"wake-up {one.id}, set " in said[0]["text"]
    assert '"Does Saturday stand after the next run?" The next run session is in: activity act-run, ' in said[0]["text"]
    assert "You told me that you would look." in said[0]["text"] and "wake-ups" not in line, "it is over by then"
    [look] = _looked(athlete)
    assert (look.outcome, [e["kind"] for e in look.events]) == ("no_change", ["promise"])
    assert told == [("notify_coach_look", {"changed": False, "asks": False})]
    shown = (await looking.read(athlete))["messages"][-2]
    assert (shown["about"], shown["quiet"]) == (["a follow-up your coach had promised"], False)
    assert [(w.ended, w.turn_id) for w in _wakes(athlete)] == [("sooner", look.turn_id)]

    clock["now"] += 24 * HOUR
    await looking.sweep_once()
    assert len(_looked(athlete)) == len(told) == 1


async def test_the_system_line_names_what_is_open_at_every_message_and_never_the_note(
        athlete, fake, looking, clock, monkeypatch):  # noqa: F811
    _add(athlete, _wake("wake_a", clock["now"] + 48 * HOUR), _wake("wake_b", clock["now"] - 24 * HOUR, awaited=True))
    fake.add(text("Yes."), text("Yes."))
    await looking.send(athlete, "Are you there?")
    await settle(looking)
    line = fake.requests[-1]["messages"][-1]["content"]
    assert "Look at the week" not in line
    day, before = (athlete_day(clock["now"] + n * HOUR) for n in (48, -24))
    assert line.endswith(f" Your open wake-ups: wake_b ({before:%A} {before} at the latest, the athlete waits, due "
                         f"since {before:%A} {before}); wake_a ({day:%A} {day} at the latest).")

    monkeypatch.setattr(wake_ups, "in_brief", lambda _one: 1 / 0)
    await looking.send(athlete, "And now?")
    await settle(looking)
    line = fake.requests[-1]["messages"][-1]["content"]
    assert "Since then in traen: " in line and line.endswith(" Not read: your wake-ups.")


async def test_the_latest_day_wakes_it_from_six_and_what_is_open_goes_along(
        athlete, looking, clock, happened):  # noqa: F811
    _add(athlete, _wake("wake_a", clock["now"] + 24 * HOUR), _wake("wake_b", clock["now"] + 48 * HOUR))
    morning = _next(2, 6) + 24 * HOUR
    assert _due(athlete, morning - 5 * MINUTE) == []
    assert _due(athlete, morning) == ["wake_a"]
    assert _due(athlete, morning + 24 * HOUR) == ["wake_a", "wake_b"], "one that could not be sent stays open"


@pytest.mark.parametrize("one", ["promise", "own", "check", "short"])
@pytest.mark.parametrize(("ran", "starts"), [
    ([], {"promise", "own", "check", "short"}),
    ([["wake_up"]], {"promise", "short"}),
    ([["due"]], {"promise", "short"}),
    ([["wake_up"], ["promise"]], {"short"}),
    ([["short"]], {"promise", "own", "check"}),
    ([["comment", "wake_up"]], {"promise", "own", "check", "short"}),
])
async def test_what_the_coach_set_starts_one_look_a_day_and_a_second_where_the_athlete_waits(
        athlete, looking, clock, happened, ran, starts, one):  # noqa: F811
    """``ran``: the kinds each look of today held. What is only measured has its own limit, and a look that held the
    athlete's words counts in neither."""
    now = clock["now"]
    for n, kinds in enumerate(ran):
        _look(athlete, now - (n + 2) * HOUR, *((kind, f"x{n}") for kind in kinds))
    if one in ("promise", "own"):
        _add(athlete, _wake(one, now, awaited=one == "promise"))
    else:
        happened.append(_event("due" if one == "check" else one, one, now - HOUR))
    assert _due(athlete, now) == ([one] if one in starts else [])


async def test_a_busy_week_of_measured_looks_holds_no_wake_up_back(athlete, looking, clock, happened):  # noqa: F811
    now = clock["now"]
    for days in (1, 2, 3):
        _look(athlete, now - days * 24 * HOUR, ("short", f"s_{days}"))
    happened.append(_event("short", "s_new", now - HOUR))
    assert _due(athlete, now) == [], "three in seven days"
    _add(athlete, _wake("wake_a", now))
    assert _due(athlete, now) == ["wake_a", "s_new"], "and what waited goes along"


async def test_a_session_that_just_came_in_goes_along_with_a_look_that_starts_anyway(
        athlete, looking, clock, happened):  # noqa: F811
    now = clock["now"]
    waits = _wake("wake_a", now + 48 * HOUR)
    waits.sooner, waits.sooner_ref = "next", "run"
    _add(athlete, waits)
    with use_athlete(athlete), open_session() as s:
        add_activity(s, _naive(now - HOUR), raw_fields={"ingested_at": _naive(now - 5 * MINUTE)})
    assert _due(athlete, now) == []
    happened.append(_event("short", "s_1", now - HOUR))
    assert _due(athlete, now) == ["wake_a", "s_1"]


async def test_on_the_eve_of_the_review_only_what_the_athlete_waits_for_wakes_it(
        athlete, looking, clock, happened):  # noqa: F811
    switch_on(athlete)
    sunday = _next(6, 15)
    _add(athlete, _wake("wake_own", sunday))
    happened.append(_event("comment", "81", sunday - HOUR))
    assert _due(athlete, sunday) == []
    _add(athlete, _wake("wake_told", sunday, awaited=True))
    assert _due(athlete, sunday) == ["81", "wake_told", "wake_own"]
    assert _due(athlete, sunday + 16 * HOUR) == [], "Monday at 7: the review may still run"


async def test_a_look_that_failed_leaves_its_wake_up_open_and_is_tried_again(
        athlete, fake, looking, clock, happened, told):  # noqa: F811
    _add(athlete, _wake("wake_a", clock["now"], awaited=True))
    fake.add(status_error(400), status_error(400))
    await looking.sweep_once()
    await settle(looking)
    assert [one.outcome for one in _looked(athlete)] == ["failed"]
    assert [(w.ended, w.turn_id) for w in _wakes(athlete)] == [(None, None)]

    clock["now"] += 3 * HOUR
    fake.add(tool_call("close_look", {"mattered": [], "asks_athlete": False}), text("The week stands."))
    await looking.sweep_once()
    await settle(looking)
    assert [one.outcome for one in _looked(athlete)] == ["failed", "no_change"]
    assert [w.ended for w in _wakes(athlete)] == ["latest"]
    assert told == [("notify_coach_look", {"changed": False, "asks": False})]


@pytest.mark.parametrize("answered", [True, False])
async def test_a_weekly_review_ends_what_was_due_as_it_began_but_what_the_athlete_waits_for(
        athlete, fake, make_runtime, clock, pushes, answered):
    """The database stamps the review's turn today, so what was due by then is of yesterday."""
    runtime = make_runtime(coach_review_check=False)
    fake.add(text("Hello."))
    await runtime.send(athlete, "Hello coach")
    await settle(runtime)
    switch_on(athlete)
    today = clock["now"]
    _add(athlete, _wake("wake_ahead", today + 9 * 24 * HOUR), _wake("wake_own", today - 24 * HOUR),
         _wake("wake_told", today - 24 * HOUR, awaited=True))
    clock["now"] = next_monday_night(today)
    fake.add(compaction_reply(), *([text("The week stands.")] if answered else [status_error(400), status_error(400)]))
    await runtime.sweep_once()
    await settle(runtime)
    assert [(w.id, w.ended) for w in _wakes(athlete)] == [
        ("wake_ahead", None), ("wake_own", "reviewed" if answered else None), ("wake_told", None)]


def _unreadable(s, *, now):
    """A read the database fails, which spoils its transaction where no savepoint holds it."""
    s.execute(sql("SELECT 1 / 0"))


async def test_a_wake_up_that_cannot_be_read_fails_no_review(athlete, fake, make_runtime, clock, pushes, monkeypatch):
    runtime = make_runtime(coach_review_check=False)
    fake.add(text("Hello."))
    await runtime.send(athlete, "Hello coach")
    await settle(runtime)
    switch_on(athlete)
    today = clock["now"]
    _add(athlete, _wake("wake_own", today - 24 * HOUR))
    monkeypatch.setattr(wake_ups, "standing", _unreadable)
    clock["now"] = next_monday_night(today)
    fake.add(compaction_reply(), text("The week stands."))
    await runtime.sweep_once()
    await settle(runtime)
    with use_athlete(athlete), open_session() as s:
        assert store.latest_turn(s, store.thread_of(s)).status == "done"
    assert [w.ended for w in _wakes(athlete)] == [None], "still open, so it wakes the coach later"


async def test_a_wake_up_that_cannot_be_read_holds_back_nothing_the_athlete_wrote(
        athlete, looking, clock, happened, monkeypatch):  # noqa: F811
    monkeypatch.setattr(wake_ups, "standing", _unreadable)
    happened.append(_event("comment", "81", clock["now"] - HOUR))
    assert _due(athlete, clock["now"]) == ["81"]


async def test_status_counts_what_was_set_how_it_ended_and_what_came_of_it(athlete, looking, clock):  # noqa: F811
    now = clock["now"]
    with use_athlete(athlete), open_session() as s:
        assert admin._wake_up_lines(s, now=now) == []
    turn = _look(athlete, now - 24 * HOUR, ("promise", "wake_a"))
    old, ended = _wake("wake_z", now - 40 * 24 * HOUR), _wake("wake_a", now, awaited=True)
    ended.ended, ended.ended_at, ended.turn_id = "sooner", _naive(now - 24 * HOUR), turn
    ended.sooner, ended.sooner_ref = "next", "run"
    _add(athlete, old, ended, _wake("wake_b", now))
    with use_athlete(athlete), open_session() as s:
        assert admin.status_lines(s, now=now)[-2:] == [
            "wake-ups, the last 28 days: 2 set, 1 the athlete waits for; sooner on: next 1, nothing 1",
            "  ended: sooner 1, still open 1; their looks: no_change 1"]


# ── what the coach is told ────────────────────────────────────────────────────────────────────────────────────
def _woken(kind: str, line: str, by: str = "latest") -> Event:
    return Event(kind, "wake_a", dt.date(2026, 10, 16), dt.datetime(2026, 10, 15, 22), line, by=by)


def test_the_message_says_why_it_comes_and_weighs_a_session_with_no_trace_as_one():
    own = _woken("wake_up", "Your wake-up wake_a.")
    short = _event("short", "s_1", dt.datetime(2026, 10, 14, 8, tzinfo=dt.UTC))
    alone, both = looks.message([own], reviewed=True), looks.message([own, short], reviewed=True)
    assert "because you asked to be woken now. I may" in alone and "Settle what your note asks" in alone
    assert "because you asked to be woken now, and something else happened that may bear on" in both
    for said in ("told me that you would look", "only means that nothing was matched", "not squeezed into"):
        assert said not in alone
    assert "Where you told me that you would look, say what you found" in looks.message(
        [_woken("promise", "Your wake-up wake_a.")], reviewed=True)
    untraced = looks.message([_woken("wake_up", f"Session s_1 {wake_ups.NO_TRACE}.")], reviewed=True)
    assert "only means that nothing was matched" in untraced and "not squeezed into" in untraced
