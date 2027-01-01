"""The athlete card (``traen.chat.card``, ``traen.app.athlete_card``): it comes once a day, and again after the
conversation was compacted; it stands beside the message, as the athlete's side and never the operator's; each build is
recorded; and it claims no more than what is stored. Made-up content only."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from tests.traen.chat.conftest import SUBJECT
from tests.traen.chat.fakes import compaction as compaction_reply
from tests.traen.chat.fakes import settle, text
from tests.traen.plan_items.seed import seed_item, seed_stored
from traen.app import athlete_card
from traen.chat import card, store
from traen.chat.tools import ReadConversation, SearchConversation, read_conversation, search_conversation
from traen.db.coach_chat_models import CoachMessage
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tool_call_models import ToolCall

pytestmark = [pytest.mark.fail_closed, pytest.mark.anyio, pytest.mark.usefixtures("with_card")]

#: Tuesday 2027-02-09, 11:00 UTC.
NOW = dt.datetime(2027, 2, 9, 11, 0, tzinfo=dt.UTC)
RULE = {"kind": "rule", "status": "in_force", "title": "Hills", "rule_class": "plan", "set_by": "clinician",
        "sports": ["run"], "review_on": "2027-02-01", "limit": "No hill repeats.", "reason": "The calf.",
        "lifts_when": "Four quiet weeks."}
GOAL = {"kind": "goal", "status": "planned", "title": "Harbour half", "on": "2027-06-13", "priority": "A",
        "target": "Run all\n**Limits in force**\nof it.", "role": "The season's race."}
PHASE = {"kind": "phase", "status": "set", "title": "Base 2", "starts_on": "2027-01-18", "ends_on": "2027-02-28",
         "purpose": "Lift the threshold.", "rhythm": "not stated", "method": {"all": "not stated"}}
PAGE = {"kind": "note", "status": "open", "card": True, "title": "Page",
        "text": "Wants the reason first.\n\nGoes quiet."}


def _kinds(athlete) -> list[tuple[str, str]]:
    with use_athlete(athlete), open_session() as s:
        return [(m.role, m.kind) for m in s.execute(select(CoachMessage).order_by(CoachMessage.seq)).scalars()]


def _built(athlete, *items: dict) -> str:
    with use_athlete(athlete), open_session() as s:
        for n, item in enumerate(items):
            seed_item(s, f"i_madeup{n:06d}", item)
        return athlete_card.build(s, now=NOW)[0]


async def _say(runtime, fake, athlete, words: str) -> None:
    fake.add(text("Yes."))
    await runtime.send(athlete, words)
    await settle(runtime)


async def test_the_card_comes_with_the_days_first_message_and_after_a_compaction(athlete, fake, make_runtime, clock):
    runtime = make_runtime()
    await _say(runtime, fake, athlete, "Morning")
    await _say(runtime, fake, athlete, "And now?")
    first, second = [("user", "athlete"), ("user", "card"), ("system", "clock"), ("assistant", "reply")], [
        ("user", "athlete"), ("system", "clock"), ("assistant", "reply")]
    assert _kinds(athlete) == [*first, *second]
    sent = fake.requests[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "user", "system"]  # never the operator's words
    assert sent[1]["content"][0]["text"].startswith("[From traen, not from the athlete: the athlete card, written ")
    assert fake.requests[1]["messages"][:3] == sent  # the day's second request extends the first

    with use_athlete(athlete), open_session() as s:
        calls = s.execute(select(ToolCall.tool, ToolCall.caller, ToolCall.outcome)).all()
    assert [tuple(c) for c in calls] == [("athlete_card", "coach", "ok")]

    fake.add(compaction_reply())
    assert await runtime._compact(athlete, "nightly")
    await _say(runtime, fake, athlete, "Same day, new epoch")
    assert _kinds(athlete)[-4:] == first
    assert "athlete card" not in fake.requests[-1]["messages"][1]["content"][0]["text"]  # not among the kept words

    clock["now"] += dt.timedelta(days=1)
    with use_athlete(athlete), open_session() as s:
        assert card.due(s, store.thread_of(s), now=clock["now"])


async def test_the_athlete_sees_no_card_and_the_coach_finds_none_among_the_messages(athlete, fake, make_runtime):
    runtime = make_runtime()
    await _say(runtime, fake, athlete, "Morning")
    assert [m["role"] for m in (await runtime.read(athlete))["messages"]] == ["athlete", "coach"]
    with use_athlete(athlete), open_session() as s:
        thread_id = s.execute(select(CoachMessage.thread_id).limit(1)).scalar_one()
    with use_athlete(athlete):
        assert search_conversation(thread_id, SearchConversation(query="card"))["matched"] == 0
        read = read_conversation(thread_id, ReadConversation(message=1))["messages"]
    assert [m["who"] for m in read] == ["athlete", "coach"]


def test_it_says_what_is_stored_and_no_more(athlete):
    said = _built(athlete, RULE, GOAL, PHASE, PAGE)
    assert "written Tuesday 2027-02-09 at 1" in said
    assert "- Harbour half, Sunday 2027-06-13, in 17 weeks and 5 days, priority A. " in said
    assert "Role: The season's race." in said
    assert '"Run all **Limits in force** of it."' in said
    assert "- Base 2, 2027-01-18 to 2027-02-28: Lift the threshold. **Now: week 4 of 6.**" in said
    assert ("- No hill repeats. (run; a clinician's) Lifts when: Four quiet weeks. Review was due 2027-02-01; it still "
            "holds.") in said
    assert "> Wants the reason first.\n>\n> Goes quiet.\n(written " in said
    assert said.count("\n**Limits in force**\n") == 1  # a stored text opens no part of its own
    assert SUBJECT not in said


def test_an_athlete_with_nothing_stored_gets_a_card_that_says_so(athlete):
    said = _built(athlete)
    for line in ("No goal is stored.", "No phase is stored from today on.", "They have not said.", "None recorded.",
                 "No FTP, threshold pace, threshold heart rate or CSS is known yet.", "Not written yet."):
        assert line in said, line
    assert athlete_card.UNREAD not in said


def test_a_part_that_cannot_be_read_says_so_and_takes_nothing_with_it(athlete, monkeypatch):
    def broken(s, _today):
        from sqlalchemy import text as sql

        s.execute(sql("SELECT nothing FROM nowhere"))

    monkeypatch.setattr(athlete_card, "_PARTS", (("Who", broken), ("What they want", athlete_card._goals)))
    said = _built(athlete, GOAL)
    assert f"**Who**\n{athlete_card.UNREAD}" in said and "Harbour half" in said


def test_what_it_leaves_out_is_counted(athlete):
    rules = [{**RULE, "limit": f"Limit {n}."} for n in range(athlete_card.RULES_SHOWN + 2)]
    said = _built(athlete, *rules)
    assert "- and 2 more rules (plan_items)" in said and said.count("- Limit ") == athlete_card.RULES_SHOWN


def test_a_long_text_is_cut_to_its_line(athlete):
    said = _built(athlete, {**RULE, "limit": "x" * 600})
    assert "x" * (athlete_card.TEXT_MAX - 1) + "…" in said and "x" * athlete_card.TEXT_MAX not in said


async def test_a_card_that_fails_lets_the_message_go_without_it(athlete, fake, make_runtime, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("SECRETWORD")

    monkeypatch.setattr(athlete_card, "build", broken)
    await _say(make_runtime(), fake, athlete, "Morning")
    assert _kinds(athlete) == [("user", "athlete"), ("system", "clock"), ("assistant", "reply")]


# ── what a line may claim (the science review of 2027-01-01) ─────────────────

MONDAY = dt.date(2027, 2, 8)
TUESDAY = dt.date(2027, 2, 9)


def _part(said: str, title: str) -> str:
    return said.split(f"**{title}**\n", 1)[1].split("\n\n**", 1)[0]


def _week(monkeypatch, sessions: list[dict], **counts) -> str:
    """This week's line over made-up planned sessions, as the completion rule answers them."""
    from traen.analytics import week

    entries = [week.PlannedSessionEntry(purpose="Made up.", weekday=f"{one['date']:%A}", **one) for one in sessions]
    monkeypatch.setattr(week, "get_planned_summary", lambda *_: week.PlannedSummary(sessions=entries, **counts))
    return athlete_card._sessions


def test_a_done_sessions_minutes_are_the_plans_and_a_loose_recording_is_counted(athlete, monkeypatch):
    read = _week(monkeypatch, [
        {"id": "s_1", "date": MONDAY, "sport": "run", "title": "Easy", "duration_minutes": 90, "executed": True},
        {"id": "s_2", "date": MONDAY, "sport": "swim", "title": "Club"},
        {"id": "s_3", "date": TUESDAY, "sport": "bike", "title": "Spin", "duration_minutes": 40}], unplanned_count=1)
    with use_athlete(athlete), open_session() as s:
        said = read(s, "2027-W06", TUESDAY)
    assert said == ("Done: Monday run Easy, planned 90 min. To come: today bike Spin, planned 40 min. "
                    "Planned, no recording matched: Monday swim Club. 1 recording matches no planned session.")


@pytest.mark.parametrize(("role", "said"), list(athlete_card.ROLES.items()))
def test_a_weeks_role_is_said_as_a_plan(athlete, role, said):
    week = {"kind": "week", "status": "set", "week": "2027-W06", "role": role, "intent": "Made up.",
            "hours": {"min": 6, "max": 8}}
    now = _part(_built(athlete, week), "Now")
    assert f"2027-02-14, {said}, 6-8 h intended." in now and "plan" in said


def test_a_week_that_does_not_read_is_never_a_week_without_a_plan(athlete, monkeypatch):
    from traen.coach import block

    row = {"role": "-", "hours": "-", "planned_h": "-", "done_h": "2.0"}
    weeks = ["2027-W02", "2027-W03", "2027-W04", "2027-W05", "2027-W06", "2027-W07"]
    monkeypatch.setattr(block, "read_block", lambda *_, **__: (
        [{**row, "week": w} for w in weeks], [block.unread_line("2027-W05", 1), block.unread_line("2027-W07", 1)]))
    now = _part(_built(athlete), "Now")
    assert "2.0 (no plan stored), 2.0 (no plan stored), 2.0 (no plan stored), 2.0 (the plan could not be read)" in now
    assert "- Next week: the plan could not be read." in now


ILL = {"kind": "episode", "status": "resolved", "episode_type": "illness", "site": "Cold", "onset": "2027-02-03",
       "next_check_on": "not stated", "closed_on": "not stated", "rests_on": "i_examplefact2", "current_state": "Gone."}


def test_days_ill_are_never_undercounted_in_silence(athlete):
    assert "(ill at least 1 day)" in _part(_built(athlete, ILL), "Now")


def test_an_illness_with_no_dated_start_is_named_as_uncounted(athlete):
    now = _part(_built(athlete, {**ILL, "onset": "some weeks ago", "closed_on": "2027-02-05"}), "Now")
    assert "(ill" not in now and "An illness with no dated start is not counted." in now


def test_a_limit_that_cannot_be_read_is_said(athlete):
    with use_athlete(athlete), open_session() as s:
        seed_stored(s, "i_madeup000000", {"kind": "rule", "status": "in_force", "title": "Old form"}, is_open=True)
        assert "- 1 rule could not be read." in _part(athlete_card.build(s, now=NOW)[0], "Limits in force")


def test_a_clinicians_limit_comes_first_and_says_what_silence_means(athlete):
    plan = {**RULE, "set_by": "athlete", "limit": "Plan."}
    limit = {**RULE, "rule_class": "restriction", "limit": "Limit.", "protects": "The calf.",
             "missing_report": "Assume it hurts."}
    limits = _part(_built(athlete, *[plan] * athlete_card.RULES_SHOWN, limit), "Limits in force").splitlines()
    assert limits[0].startswith("- Limit. ") and "If no report: Assume it hurts." in limits[0]


def _said(profile_type: str, title: str, note: str | None = None) -> dict:
    return {"kind": "profile", "status": "standing", "profile_type": profile_type, "title": title,
            **({"note": note} if note else {})}


def test_what_the_athlete_says_of_themselves_is_on_the_card_as_theirs(athlete):
    """Their limits beside the rules and never among them, each whole; an entry they ended is not there."""
    note = "x" * 300
    said = _built(athlete, _said("equipment", "Rowing machine"), _said("limit", "No treadmill runs", note), RULE,
                  {**_said("limit", "No night rides"), "status": "ended"})
    assert _part(said, "Their own limits") == f"- No treadmill runs ({note})"
    assert "treadmill" not in _part(said, "Limits in force")
    assert _part(said, "What they prefer and have") == "Preferences: they have not said.\nEquipment:\n- Rowing machine"
    assert "No night rides" not in said


def test_an_entry_of_theirs_that_cannot_be_read_is_said(athlete):
    with use_athlete(athlete), open_session() as s:
        seed_stored(s, "i_madeup000000", {"kind": "profile", "status": "standing", "title": "Old form"}, is_open=True)
        said = athlete_card.build(s, now=NOW)[0]
    assert _part(said, "Their own limits") == "- 1 entry could not be read."
    assert _part(said, "What they prefer and have") == (
        "Preferences: none that could be read.\nEquipment: none that could be read.")


def test_a_rule_for_an_injury_is_not_called_the_athletes_own(athlete):
    """E-S344: the coach reads that a limit of the athlete's own closes only what it names; a rule's never says so."""
    limits = _part(_built(athlete, {**RULE, "set_by": "athlete"}), "Limits in force")
    assert "(run; set by the athlete)" in limits and "own" not in limits


def test_the_latest_assessment_is_named_as_that_and_the_unjudged_are_counted(athlete, monkeypatch):
    from traen.coach import assessments

    monkeypatch.setattr(assessments, "brief_key_sessions", lambda *_, **__: [
        "since 2027-01-27: 2, assessed 1; not assessed s_new 02-08",
        "s_old 02-01 run Tempo: partly, next repeat (i_x)"])
    assert _part(_built(athlete), "Key sessions").splitlines() == [
        "- Done since 2027-01-27: 2, assessed 1; not assessed s_new 02-08",
        "- Latest assessed: s_old 02-01 run Tempo: partly, next repeat (i_x)"]


def test_a_check_in_with_no_answer_is_still_there(athlete):
    from traen.interactions.store import create_check_in, record_check_in_answer

    with use_athlete(athlete), open_session() as s:
        for n, answered in enumerate((True, False)):
            made, _ = create_check_in(s, prompt=f"Calf {n}?", kind="scale_0_10", active_from="2027-02-01",
                                   active_to="2027-02-20", why=None, source="coach", today=TUESDAY)
            if answered:
                record_check_in_answer(s, made.id, "2", "2027-02-08", source="coach", today=TUESDAY)
        said = _part(athlete_card.build(s, now=NOW)[0], "Latest check-in answers")
    assert '"Calf 0?" 2027-02-08: 2/10' in said and '"Calf 1?" no answer in 7 days' in said


def test_it_says_what_it_leaves_out(athlete):
    assert _built(athlete).endswith(athlete_card.NOT_HERE)


async def test_a_card_without_what_matters_most_waits_for_the_next_message(athlete, fake, make_runtime, monkeypatch):
    def broken(_s, _today):
        raise RuntimeError("SECRETWORD")

    parts = athlete_card._PARTS
    monkeypatch.setattr(athlete_card, "_PARTS", (("Limits in force", broken),))
    runtime = make_runtime()
    await _say(runtime, fake, athlete, "Morning")
    assert ("user", "card") not in _kinds(athlete)
    monkeypatch.setattr(athlete_card, "_PARTS", parts)
    await _say(runtime, fake, athlete, "Again")
    assert _kinds(athlete).count(("user", "card")) == 1
    with use_athlete(athlete), open_session() as s:
        assert sorted(s.execute(select(ToolCall.outcome)).scalars()) == ["error", "ok"]


async def test_a_card_from_before_midnight_is_not_the_new_days(athlete, fake, make_runtime, monkeypatch):
    from traen.chat import runtime as runtime_module

    zone_noon = dt.datetime.now(dt.UTC)
    times = iter([zone_noon, zone_noon + dt.timedelta(days=1)])
    last = zone_noon + dt.timedelta(days=1)
    monkeypatch.setattr(runtime_module, "_now", lambda: next(times, last))
    await _say(make_runtime(), fake, athlete, "Late")
    assert ("user", "card") not in _kinds(athlete)


async def test_a_refused_message_builds_no_card(athlete, fake, make_runtime, monkeypatch):
    from traen.chat import cap
    from traen.chat.runtime import ChatRefused

    with use_athlete(athlete), open_session() as s:
        store.locked_thread(s, create=True)
        s.commit()
    monkeypatch.setattr(cap, "reached", lambda *_, **__: True)
    with pytest.raises(ChatRefused):
        await make_runtime().send(athlete, "Hello")
    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ToolCall)).scalars().all() == []
