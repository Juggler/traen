"""The athlete's input channel on the MCP surface (the MCP pivot, WP5).

``list_interactions`` is the one read of what the athlete said; ``create_check_in``,
``update_check_in`` and ``answer_check_in`` schedule, move, end and answer a daily
check-in for the athlete's own Claude, without the input router or the question
register.
The runbook is ``b5ff3d60:wiki/overall-project/mcp-pivot/implementation.md`` §6 WP5.

Every call here is the athlete's own Claude's (``mcp``), on a frozen clock at noon UTC,
with the athlete's calendar pinned to Copenhagen — the same day as UTC at that hour, so
each day named below is one unambiguous day.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time

import anyio
import pytest
import time_machine
from sqlalchemy import event, func, select
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session as SASession

from tests.traen.activity_fixtures import add_activity
from traen.app import tools
from traen.app.mcp.budget import tool_cap
from traen.app.mcp.toolspec import build_specs, description_for, schema_for
from traen.app.surface import use_tool_caller
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.interactions_models import Answer, AnswerHistory, Question
from traen.db.models import RawActivity
from traen.db.session import get_engine, open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions import store
from traen.interactions.athlete_input import energy_words, health_words
from traen.timezone import use_athlete_zone

EMAIL = "checkins@example.com"
#: A Thursday, in ISO week 2026-W37 (Monday 7 September).
TODAY = dt.date(2026, 9, 10)
NOON = dt.datetime(2026, 9, 10, 12, 0, tzinfo=dt.UTC)


def _day(offset: int) -> str:
    return (TODAY + dt.timedelta(days=offset)).isoformat()


@pytest.fixture(autouse=True)
def _the_athletes_own_claude():
    """A tool call names its surface: these are the athlete's own Claude's, on /mcp."""
    with use_tool_caller("mcp"), use_athlete_zone("Europe/Copenhagen"), time_machine.travel(NOON, tick=False):
        yield


@pytest.fixture
def aid():
    return provision_user(EMAIL)


def _count(aid, model) -> int:
    with use_athlete(aid), open_session() as s:
        return s.execute(select(func.count()).select_from(model)).scalar_one()


def _question(aid, question_id: str) -> Question:
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(Question).where(Question.id == question_id)).scalar_one()
        s.expunge(row)
        return row


def _answers(aid, question_id: str) -> list[Answer]:
    with use_athlete(aid), open_session() as s:
        rows = s.execute(select(Answer).where(Answer.question_id == question_id).order_by(Answer.answer_date)).scalars()
        out = list(rows)
        for row in out:
            s.expunge(row)
        return out


def _stored_answer(s, question_id: str, value: str, day: str) -> None:
    """An answer already on record for ``day``, seeded as a row (the athlete's, as the
    dashboard stored them before WP31), so the reads below see stored data and the tool's
    own writes are the only ones under test."""
    s.add(Answer(question_id=question_id, answer_date=day, value=value, source="athlete",
                 created_at=dt.datetime.now(dt.UTC).isoformat()))
    s.flush()


def _activity(s, day: str, *, sport=SportType.RUN, title="Easy run", minutes=40, steps=None, sets=None,
              key=None) -> RawActivity:
    activity = add_activity(
        s, dt.datetime.combine(dt.date.fromisoformat(day), dt.time(7), tzinfo=dt.UTC), sport=sport, minutes=minutes,
        key=key or f"g-{day}-{sport.value}", processed=False, generated_by="test",
        raw_data={"activityType": {"typeKey": "running"}} if sport is SportType.RUN else {},
        title=title, steps=steps, distance_km=8.0 if sport is SportType.RUN else None, strength_sets=sets,
    )
    return s.get(RawActivity, activity.raw_activity_id)


# ── list_interactions ────────────────────────────────────────────────────────


def test_it_reads_two_weeks_back_on_the_athletes_calendar_by_default(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-20))
    with use_athlete(aid), open_session() as s:
        for offset in (-15, -14, -1):
            _stored_answer(s, check_in["id"], "2", _day(offset))
    with use_subject(EMAIL):
        default = tools.list_interactions()
        wider = tools.list_interactions(since=_day(-15))
    assert default["since"] == _day(-14)
    # The answer FOR day -15 was given today, so the default read holds it too, saying when
    # it was given (the 2026-11-26 review): today's input, whatever day it is for.
    assert [a["date"] for a in default["answers"]] == [_day(-1), _day(-14), _day(-15)]
    assert [a.get("given_on") for a in default["answers"]][-1] is not None
    assert [a["date"] for a in wider["answers"]] == [_day(-1), _day(-14), _day(-15)]


def test_the_default_window_is_on_the_athletes_calendar_not_utcs(aid):
    """At 12:00 UTC on 10 September an athlete in Kiritimati (UTC+14) is on the 11th. The
    window starts 14 of THEIR days back (28 August), at their midnight — so a comment
    written at 12:00 UTC on 27 August, 02:00 on the 28th for them, is inside it and one an
    hour before their midnight is not — and a check-in's missing days run through their
    yesterday, the 10th."""
    with use_athlete_zone("Pacific/Kiritimati"):
        with use_athlete(aid), open_session() as s:
            for instant, body in (("2026-08-27T09:00", "before their window"), ("2026-08-27T12:00", "inside it")):
                with time_machine.travel(dt.datetime.fromisoformat(instant).replace(tzinfo=dt.UTC), tick=False):
                    store.add_comment(s, "s_kiritimati1", body)
        with use_subject(EMAIL):
            check_in = tools.create_check_in("Any pain?", "bool", active_to="2026-09-20", active_from="2026-09-08")
            out = tools.list_interactions()
    assert out["since"] == "2026-08-28"
    assert [c["body"] for c in out["comments"]] == ["inside it"]
    [listed] = [c for c in out["check_ins"] if c["id"] == check_in["id"]]
    assert listed["missing_days"] == ["2026-09-08", "2026-09-09", "2026-09-10"]


def test_check_ins_carry_their_window_status_and_missing_days(aid):
    with use_athlete(aid), open_session() as s:
        active = store.create_question(s, "Achilles stiffness 0-10?", "scale_0_10", _day(-3), _day(3), "daily",
                                       why="the left achilles flared on Sunday")
        pending = store.create_question(s, "Slept badly?", "bool", _day(2), _day(9), "daily")
        ended = store.create_question(s, "Calf tight?", "bool", _day(-10), _day(-6), "daily")
        gone = store.create_question(s, "Hip sore?", "bool", _day(-40), _day(-20), "daily")
        s.flush()
        _stored_answer(s, active.id, "3", _day(-3))
        _stored_answer(s, active.id, "2", _day(-1))
        _stored_answer(s, ended.id, "no", _day(-8))
    with use_subject(EMAIL):
        by_id = {c["id"]: c for c in tools.list_interactions()["check_ins"]}

    assert gone.id not in by_id  # its window ended before the read's range
    assert by_id[active.id] == {
        "id": active.id, "prompt": "Achilles stiffness 0-10?", "kind": "scale_0_10", "active_from": _day(-3),
        "active_to": _day(3), "why": "the left achilles flared on Sunday", "status": "active", "asked": "daily",
        # Up to yesterday: today is not missing yet, the athlete may still answer.
        "missing_days": [_day(-2)],
    }
    assert (by_id[pending.id]["status"], by_id[pending.id]["missing_days"]) == ("pending", [])
    assert by_id[ended.id]["status"] == "ended"
    assert by_id[ended.id]["missing_days"] == [_day(-10), _day(-9), _day(-7), _day(-6)]


def test_a_comment_carries_the_session_it_is_on_and_says_so_when_that_is_gone(aid):
    with use_athlete(aid), open_session() as s:
        s.add(PlanWeek(iso_week="2026-W37", revision=1))
        s.flush()
        s.add(PlanSession(id="s_tempo00001", iso_week="2026-W37", ordinal=0, day="tue", sport="run",
                          title="Tempo 3x10", prescription={}, revision=1))
        s.flush()
        store.add_comment(s, "s_tempo00001", "legs heavy from the start")
        store.add_comment(s, "s_gone000001", "swapped it for a swim")
    with use_subject(EMAIL):
        comments = {c["session_id"]: c for c in tools.list_interactions()["comments"]}
    on = comments["s_tempo00001"]
    assert (on["session_date"], on["session_title"], on["sport"], on["body"]) == (
        "2026-09-08", "Tempo 3x10", "run", "legs heavy from the start",
    )
    assert isinstance(on["id"], int) and on["created_at"].startswith("2026-09-10T12:00")
    # A session no longer on the plan: the comment stands, its session's fields are absent.
    assert set(comments["s_gone000001"]) == {"id", "session_id", "body", "created_at"}


def test_session_reports_are_the_windows_activities_with_their_day_and_sport(aid):
    with use_athlete(aid), open_session() as s:
        inside = _activity(s, _day(-2), title="Hill run", key="g-inside")
        before = _activity(s, _day(-30), title="Old run", key="g-before")
        unreported = _activity(s, _day(-1), title="Commute", sport=SportType.BIKE, key="g-unreported")
        s.add(SessionReport(raw_activity_id=inside.id, session_rpe=7, feel=2, notes="calves burning",
                            source="dashboard"))
        # Written the day of that old run, so neither the run nor the words are in the window
        # (a report written today about it would be: test_session_report_window.py).
        written = NOON - dt.timedelta(days=30)
        s.add(SessionReport(raw_activity_id=before.id, session_rpe=3, source="dashboard",
                            created_at=written, updated_at=written))
        assert unreported.id
    with use_subject(EMAIL):
        [report] = tools.list_interactions()["session_reports"]
    assert report["activity_key"] == "g-inside"
    assert (report["date"], report["sport"], report["title"]) == (_day(-2), "run", "Hill run")
    assert (report["session_rpe"], report["feel"], report["notes"], report["source"]) == (
        7, 2, "calves burning", "dashboard",
    )


def test_the_flags_name_health_and_energy_words_and_skip_what_the_words_negate(aid):
    with use_athlete(aid), open_session() as s:
        text = store.create_question(s, "How are you?", "text", _day(-5), _day(5), "daily")
        s.flush()
        store.add_comment(s, "s_flagged001", "Felt a chest pain on the last climb")
        store.add_comment(s, "s_flagged002", "No fever, legs fine, not dizzy")
        _stored_answer(s, text.id, "fever since last night", _day(-1))
        _stored_answer(s, text.id, "knee pain 0/10 today", _day(-2))
        mine = _activity(s, _day(-3), key="g-words")
        theirs = _activity(s, _day(-4), key="g-routine")
        s.add(SessionReport(raw_activity_id=mine.id, notes="dizzy at the end, I have lost weight",
                            source="dashboard"))
        # A deleted agent's transcription is listed, but it is not the athlete's own words.
        s.add(SessionReport(raw_activity_id=theirs.id, notes="athlete reported a fever", source="routine"))
    with use_subject(EMAIL):
        out = tools.list_interactions()

    flags = {(f["flag"], f["source"], f["date"]): f for f in out["flags"]}
    assert set(flags) == {
        ("health", "comment", _day(0)), ("health", "answer", _day(-1)), ("energy", "session_report", _day(-3)),
    }
    assert flags[("health", "comment", _day(0))]["words"] == ["chest pain"]  # a red flag reads as itself
    assert flags[("health", "answer", _day(-1))] == {
        "flag": "health", "date": _day(-1), "source": "answer", "ref": text.id, "words": ["fever"],
    }
    assert flags[("energy", "session_report", _day(-3))]["words"] == ["dizzy", "lost weight"]
    assert flags[("energy", "session_report", _day(-3))]["ref"] == "g-words"
    assert [f["date"] for f in out["flags"]] == sorted((f["date"] for f in out["flags"]), reverse=True)
    assert {r["activity_key"] for r in out["session_reports"]} == {"g-words", "g-routine"}


#: What the athlete writes, in both their languages, and what each flag reads in it.
FLAGGED = [
    # English: the health-report reader's words, its red flags, and the energy signs.
    ("knee hurts going down stairs", "health", ["hurts"]),
    ("the climb hurt my knee", "health", ["hurt"]),
    ("the intervals were painful on my achilles", "health", ["painful"]),  # an effort's hurt with a site
    ("intervals hurt in the calf", "health", ["hurt"]),
    ("I have temperature and a headache", "health", ["temperature"]),
    ("temperature 38.5 this morning", "health", ["temperature"]),
    ("No fever. Pain in my calf", "health", ["pain"]),
    ("no fever and pain in my calf", "health", ["pain"]),
    ("palpitations on the climb", "health", ["palpitations"]),
    ("fainted after the race", "health", ["fainted"]),
    ("tightness in my chest on the hill", "health", ["tightness in my chest"]),
    ("shortness of breath walking up stairs", "health", ["shortness of breath"]),
    ("pins and needles in my hand", "health", ["pins and needles"]),
    ("dark brown urine after the marathon", "health", ["dark brown urine"]),
    ("felt a pop in my calf", "health", ["felt a pop"]),
    ("can't shake the flu", "health", ["flu"]),  # a modal's "n't" negates nothing here
    ("both knees? the left one hurts", "health", ["hurts"]),
    ("no improvement in the pain", "health", ["pain"]),  # a negation of the change, not the pain
    ("shoulder pain freestyle, fine on backstroke", "health", ["pain"]),  # "freestyle" is no "pain free"
    ("starving after every session lately", "energy", ["starving"]),
    ("missed my period again this month", "energy", ["missed my period"]),
    # The running-problem words and a man's energy signs (WORKLOG D258).
    ("a dull ache in my left shin", "health", ["ache"]),
    ("calf aching on the warm-up", "health", ["aching"]),
    ("my legs ache in the knees", "health", ["ache"]),  # a site after it: a report
    ("tender spot on the shin", "health", ["tender"]),
    ("knee gave way on the descent", "health", ["knee gave way"]),
    ("my knee keeps locking up", "health", ["knee keeps locking up"]),
    ("morning stiffness in the achilles again", "health", ["morning stiffness"]),
    ("low libido for a few weeks", "energy", ["low libido"]),
    ("fewer morning erections lately", "energy", ["fewer morning erections"]),
    ("my knee feels unstable on descents", "health", ["knee feels unstable"]),
    ("instability in my left ankle since the trail race", "health", ["instability in my left ankle"]),
    ("knee gave out on the stairs", "health", ["knee gave out"]),
    ("achilles stiff in the mornings", "health", ["achilles stiff"]),
    ("quads ache above my knee", "health", ["ache"]),  # a body part after the preposition: a report
    # The code review's cases: a shoulder, a muscle with its site, a joint locked in a movement.
    ("my shoulder aches when I swim", "health", ["aches"]),
    ("aching shoulder after the masters set", "health", ["aching"]),
    ("arms ache in the elbow", "health", ["ache"]),
    ("calf muscle aches since Sunday", "health", ["aches"]),
    ("my calf muscles ache", "health", ["ache"]),
    ("hamstring muscle aching on the run", "health", ["aching"]),
    ("my knee locked in a squat yesterday", "health", ["knee locked"]),
    # Danish.
    ("Jeg har feber", "health", ["feber"]),
    ("ondt i knæet på nedløbet", "health", ["ondt"]),
    ("brystsmerter under intervallerne", "health", ["brystsmerter"]),
    ("ingen feber, men ondt i knæet", "health", ["ondt"]),
    ("senebetændelse i akillessenen", "health", ["senebetændelse"]),
    ("bakken gjorde ondt i knæet", "health", ["ondt"]),
    ("intervallerne gjorde ondt på ydersiden af knæet", "health", ["ondt"]),
    ("ingen bedring i smerterne", "health", ["smerterne"]),
    ("har lidt temperatur i dag", "health", ["har lidt temperatur"]),
    ("hjertebanken på bakken, besvimede næsten", "health", ["hjertebanken", "besvimede"]),
    ("svimmel efter træningen", "energy", ["svimmel"]),
    ("har tabt mig 3 kg", "energy", ["tabt mig"]),
    ("har ikke fået min menstruation i to måneder", "energy", ["ikke fået min menstruation"]),
    ("det murrer i knæet efter løbet", "health", ["murrer"]),
    ("trykøm på skinnebenet", "health", ["trykøm"]),
    ("morgenstivhed i akillessenen", "health", ["morgenstivhed"]),
    ("knæet svigtede på trappen", "health", ["knæet svigtede"]),
    ("knæet låste på trappen", "health", ["knæet låste"]),
    ("knæet har låst", "health", ["knæet har låst"]),
    ("nedsat sexlyst den sidste måned", "energy", ["nedsat sexlyst"]),
    ("færre morgenrejsninger", "energy", ["færre morgenrejsninger"]),
    ("knæet føles ustabilt", "health", ["knæet føles ustabilt"]),
    ("achillessenen er stiv om morgenen", "health", ["achillessenen er stiv"]),
]

#: Negated, scored zero, or training talk: neither flag reads anything in these.
NOT_FLAGGED = [
    # Negations, in the word's own clause.
    "no chest pain", "my knee doesn't hurt anymore", "knee doesn’t hurt", "didn't have a fever",
    "no sign of chest pain",  # the phrase is negated, so the word inside it is too
    "neither fever nor pain", "free of pain since Monday", "wasn't dizzy at all", "knee pain 0/10 today",
    "tested negative for covid", "ingen smerter i dag", "ikke syg længere", "knæet gør ikke ondt",
    "hverken feber eller smerter", "fri for smerter", "smerter 0/10", "ikke svimmel",
    # Training talk: effort, the weather and the water, prehab, slang, one big session.
    "Hot one, temperature was 31 degrees", "water temperature 17C, wetsuit on",
    "went deep into the pain cave on the last rep", "the last interval really hurt", "intervals hurt like hell",
    "the intervals were really painful", "did my injury prevention routine", "got my flu jab this morning",
    "sick workout, best one in months", "starving after the long ride", "chest strap kept dropping out",
    "breathless at the top of the climb", "no period of easy running this week",
    "intervallerne gjorde virkelig ondt", "det skader ikke at tage en hviledag", "sygt god tur i dag",
    "hurtig tur i regnvejr", "temperaturen var 30 grader", "hævet puls i dag", "skadesforebyggende øvelser",
    # The soreness after a session, and the running-problem words used for something else (WORKLOG D258).
    "legs ache after the squats", "quads still aching from Tuesday", "aching legs after the long run",
    "muscle aches after the gym", "whole body aches after the race", "no ache in the shin today",
    "no morning stiffness this week", "gave way to a car at the roundabout", "locked in the pace for 5 km",
    "back locked out on the deadlift", "ømme ben efter styrketræning", "motivationen svigtede i dag",
    "ingen morgenstivhed", "headache after work",
    "legs ached on the last climb", "legs aching for the final 5 km", "legs ache at the end of long runs",
    "no loss of libido", "my legs gave out on the last climb", "the knee is not unstable anymore",
    "pace was unstable in the wind", "stiff legs after the long ride", "knæet er ikke ustabilt",
    "the trail gave way under my foot", "arms ache after the swim", "knæet svigtede ikke på trappen",
    "det murrer ikke i knæet",
]


@pytest.mark.parametrize(("text", "flag", "words"), FLAGGED)
def test_each_flag_reads_the_athletes_words_in_either_language(text, flag, words):
    found = {"health": health_words(text), "energy": energy_words(text)}
    assert found[flag] == words
    assert not found["energy" if flag == "health" else "health"]


@pytest.mark.parametrize("text", NOT_FLAGGED)
def test_negations_and_training_talk_raise_no_flag(text):
    assert (health_words(text), energy_words(text)) == ([], [])


def test_a_session_reports_fields_are_read_apart(aid):
    """The notes, the fuelling note and the GI note are three statements: a negation
    closing the notes does not reach the GI note."""
    with use_athlete(aid), open_session() as s:
        raw = _activity(s, _day(-1), key="g-fields")
        s.add(SessionReport(raw_activity_id=raw.id, notes="legs fine, no issues", gi_note="stomach pain at 30k",
                            source="dashboard"))
    with use_subject(EMAIL):
        [flag] = tools.list_interactions()["flags"]
    assert (flag["flag"], flag["ref"], flag["words"]) == ("health", "g-fields", ["pain"])


def test_the_health_screen_illness_replies_and_holds_are_no_longer_carried(aid):
    with use_subject(EMAIL):
        out = tools.list_interactions()
    assert set(out) == {"since", "check_ins", "answers", "comments", "session_reports", "flags"}


def test_flags_come_before_the_items_they_point_at(aid):
    # The science pre-review of the athlete-notes skill asked for the flags first (WP42, W7).
    with use_subject(EMAIL):
        out = tools.list_interactions()
    assert list(out)[:2] == ["since", "flags"]


# ── create_check_in ─────────────────────────────────────────────────────────


def test_create_check_in_puts_a_daily_card_on_the_dashboard_from_today(aid):
    with use_subject(EMAIL):
        out = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(13),
                                    why="  the knee swelled after Sunday's long run ")
    assert out == {
        "id": out["id"], "prompt": "Left knee pain 0-10?", "kind": "scale_0_10", "active_from": _day(0),
        "active_to": _day(13), "status": "active", "why": "the knee swelled after Sunday's long run",
        "asked": "daily", "existing": False,
    }
    row = _question(aid, out["id"])
    assert (row.cadence, row.channel, row.source, row.home, row.injury_id) == ("daily", "card", "mcp", None, None)
    with use_athlete(aid), open_session() as s:
        [due] = store.get_state(s, _day(0))["due_questions"]
    assert (due["id"], due["why"], due["answer"]) == (out["id"], "the knee swelled after Sunday's long run", None)


def test_the_same_question_again_returns_the_one_already_scheduled(aid):
    with use_subject(EMAIL):
        first = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(13))
        again = tools.create_check_in("  left knee   PAIN 0-10 ", "scale_0_10", active_to=_day(13))
        moved = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(20))
        other_kind = tools.create_check_in("Left knee pain 0-10?", "text", active_to=_day(13))
    assert again["id"] == moved["id"] == first["id"] and again["existing"] and moved["existing"]
    assert "note" not in again
    # A different window is not applied by a create: the check-in keeps its own.
    assert moved["active_to"] == _day(13) and "update_check_in" in moved["note"]
    assert other_kind["id"] != first["id"] and not other_kind["existing"]
    # Once it has ended, asking again is a new check-in.
    with use_subject(EMAIL):
        tools.update_check_in(first["id"], end=True)
        anew = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(13))
    assert anew["id"] != first["id"] and not anew["existing"]


def test_the_same_question_twice_at_once_is_scheduled_once(aid):
    """A retried call overlapping the first: the second waits on the athlete's check-in lock
    (``store.create_check_in``) until the first commits, then finds its row and returns it."""

    def _create(s) -> bool:
        _row, created = store.create_check_in(
            s, prompt="Left knee pain 0-10?", kind="scale_0_10", active_from=_day(0), active_to=_day(13), why=None,
            source="mcp", today=TODAY,
        )
        return created

    assert _overlapping(aid, _create, _create) is False
    assert _count(aid, Question) == 1


@pytest.mark.parametrize(("kwargs", "match"), [
    ({"active_to": _day(3), "active_from": _day(5)}, "before active_from"),
    ({"active_to": _day(-1), "active_from": _day(-5)}, "has passed"),
    ({"active_to": "next week"}, "ISO date"),
    ({"active_to": _day(3), "prompt": "   "}, "prompt"),
    ({"active_to": _day(3), "kind": "stars"}, "kind"),
])
def test_create_check_in_refuses_a_window_it_cannot_ask_and_writes_nothing(aid, kwargs, match):
    args = {"prompt": "Any pain?", "kind": "bool"} | kwargs
    with use_subject(EMAIL), pytest.raises(ValueError, match=match):
        tools.create_check_in(**args)
    assert _count(aid, Question) == 0


def test_a_compact_or_week_date_is_stored_as_the_iso_day(aid):
    with use_subject(EMAIL):
        out = tools.create_check_in("Any pain?", "bool", active_to="20260917", active_from="2026-W37-4")
    assert (out["active_from"], out["active_to"]) == (_day(0), _day(7))


@pytest.mark.parametrize(("given", "stored"), [
    ("2026W384", "2026-09-17"),
    ("2026-W53-5", "2027-01-01"),  # 2026 has 53 ISO weeks; its last ones fall in 2027
    ("2027-W01-1", "2027-01-04"),
    ("2026-12-31", "2026-12-31"),
])
def test_week_dates_resolve_across_the_year_boundary(aid, given, stored):
    with use_subject(EMAIL):
        assert tools.create_check_in("Any pain?", "bool", active_to=given)["active_to"] == stored


@pytest.mark.parametrize("given", [
    "2025-W53-1",  # 2025 has 52 ISO weeks
    "2026-W00-1", "2026-W38-0", "2026-W38-8", "2026-02-30", "2026-09-17T00:00", " 2026-09-17",
    "2026-W38", "2026W38",  # a week names no day; read as its Monday, "through week 38" would end on it
])
def test_a_value_that_names_no_single_day_is_refused(aid, given):
    with use_subject(EMAIL), pytest.raises(ValueError, match="ISO date|not a week"):
        tools.create_check_in("Any pain?", "bool", active_to=given)
    assert _count(aid, Question) == 0


# ── update_check_in ─────────────────────────────────────────────────────────


def test_update_check_in_moves_the_window_and_keeps_the_answers(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Any pain?", "bool", active_to=_day(3), active_from=_day(-3))
        tools.answer_check_in(check_in["id"], "yes", date=_day(-2))
        longer = tools.update_check_in(check_in["id"], active_to=_day(10))
        later = tools.update_check_in(check_in["id"], active_from=_day(-1))
    assert (longer["active_from"], longer["active_to"], longer["status"]) == (_day(-3), _day(10), "active")
    assert (later["active_from"], later["active_to"]) == (_day(-1), _day(10))
    assert [a.value for a in _answers(aid, check_in["id"])] == ["yes"]


def test_ending_a_check_in_stamps_nothing_else_so_a_repeat_changes_nothing(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Any pain?", "bool", active_to=_day(10), active_from=_day(-5))
        first = tools.update_check_in(check_in["id"], end=True)
        second = tools.update_check_in(check_in["id"], end=True)
    assert first == second == {
        "id": check_in["id"], "prompt": "Any pain?", "kind": "bool", "active_from": _day(-5),
        "active_to": _day(-1), "status": "ended", "asked": "daily",
    }
    row = _question(aid, check_in["id"])
    assert row.promoted_at is None and row.active_to == _day(-1)
    with use_athlete(aid), open_session() as s:
        assert store.get_state(s, _day(0))["due_questions"] == []  # off the dashboard today


@pytest.mark.parametrize(("kwargs", "match"), [
    ({"end": True, "active_to": _day(3)}, "not both"),
    ({}, "nothing to change"),
    ({"active_to": _day(-9)}, "before active_from"),
    ({"active_from": "soon"}, "ISO date"),
])
def test_update_check_in_refuses_an_ambiguous_or_empty_change(aid, kwargs, match):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Any pain?", "bool", active_to=_day(3), active_from=_day(-3))
        with pytest.raises(ValueError, match=match):
            tools.update_check_in(check_in["id"], **kwargs)
    row = _question(aid, check_in["id"])
    assert (row.active_from, row.active_to) == (_day(-3), _day(3))


def test_an_ended_check_in_is_not_re_opened_over_the_days_it_stopped_asking(aid):
    """Ended five days ago and moved to end ten days ahead, it would list the four days
    between as missing — days the dashboard never asked. Refused, pointing at a new
    check-in. An end of yesterday may move: re-opening it loses no day."""
    with use_subject(EMAIL):
        old = tools.create_check_in("Any pain?", "bool", active_to=_day(3), active_from=_day(-10))
        tools.update_check_in(old["id"], active_to=_day(-5))  # an earlier end is a move, not a re-opening
        with pytest.raises(ValueError, match="never asked them") as refused:
            tools.update_check_in(old["id"], active_to=_day(10))
        with pytest.raises(ValueError, match="never asked them"):
            tools.update_check_in(old["id"], active_to=_day(-2))  # still later than its end, still days it skipped
        just_ended = tools.create_check_in("Calf tight?", "bool", active_to=_day(3), active_from=_day(-3))
        tools.update_check_in(just_ended["id"], end=True)
        reopened = tools.update_check_in(just_ended["id"], active_to=_day(10))
        listed = {c["id"]: c for c in tools.list_interactions()["check_ins"]}
    assert "create_check_in" in str(refused.value)
    assert _question(aid, old["id"]).active_to == _day(-5)
    assert listed[old["id"]]["missing_days"] == [_day(d) for d in range(-10, -4)]
    assert (reopened["active_to"], reopened["status"]) == (_day(10), "active")
    assert listed[just_ended["id"]]["missing_days"] == [_day(-3), _day(-2), _day(-1)]


def test_update_check_in_refuses_an_unknown_id(aid):
    with use_subject(EMAIL), pytest.raises(ValueError, match="no check-in"):
        tools.update_check_in("q_0000000000", end=True)


# ── answer_check_in ─────────────────────────────────────────────────────────


def test_an_answer_lands_on_today_without_waking_anything(aid):
    """A score at the old urgent floor and a fever named in words: said to the athlete's
    own Claude, it is recorded and nothing else — the conversation recording it is the
    reader."""
    with use_subject(EMAIL):
        score = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5))
        words = tools.create_check_in("How do you feel?", "text", active_to=_day(5))
        high = tools.answer_check_in(score["id"], "8")
        ill = tools.answer_check_in(words["id"], "  woke up with a fever  ")
    assert high == {"question_id": score["id"], "date": _day(0), "value": "8", "prompt": "Left knee pain 0-10?",
                    "kind": "scale_0_10", "changed": True}
    assert ill["value"] == "woke up with a fever"
    assert [(a.answer_date, a.value, a.source) for a in _answers(aid, score["id"])] == [(_day(0), "8", "mcp")]


@pytest.mark.parametrize(("kind", "given", "stored"), [
    ("scale_0_10", "07", "7"), ("scale_0_10", " 10 ", "10"), ("scale_0_10", "0", "0"),
    ("bool", "Yes", "yes"), ("bool", "n", "no"), ("bool", "TRUE", "yes"),
    ("text", " sore on the stairs ", "sore on the stairs"),
])
def test_a_value_is_stored_as_the_dashboard_stores_its_kind(aid, kind, given, stored):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Q?", kind, active_to=_day(5))
        assert tools.answer_check_in(check_in["id"], given)["value"] == stored


@pytest.mark.parametrize(("kind", "given", "match"), [
    ("scale_0_10", "11", "0 to 10"), ("scale_0_10", "3.5", "0 to 10"), ("scale_0_10", "three", "0 to 10"),
    ("scale_0_10", "-1", "0 to 10"), ("bool", "maybe", "yes or no"), ("text", "   ", "empty"),
])
def test_a_value_that_does_not_fit_the_kind_is_refused(aid, kind, given, match):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Q?", kind, active_to=_day(5))
        with pytest.raises(ValueError, match=match):
            tools.answer_check_in(check_in["id"], given)
    assert _answers(aid, check_in["id"]) == []


@pytest.mark.parametrize(("day", "match"), [
    (_day(-4), "outside the check-in's window"),
    (_day(1), "has not happened yet"),
    ("yesterday", "ISO date"),
])
def test_the_day_must_be_in_the_window_and_not_ahead(aid, day, match):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Any pain?", "bool", active_to=_day(5), active_from=_day(-3))
        with pytest.raises(ValueError, match=match):
            tools.answer_check_in(check_in["id"], "no", date=day)


def test_a_repeat_changes_nothing_and_a_revision_names_what_it_replaced(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    # An answer already stored for yesterday, as the dashboard stored them before WP31.
    with use_athlete(aid), open_session() as s:
        _stored_answer(s, check_in["id"], "4", _day(-1))
    [before] = _answers(aid, check_in["id"])
    with use_subject(EMAIL), time_machine.travel(NOON + dt.timedelta(hours=1), tick=False):
        same = tools.answer_check_in(check_in["id"], "4", date=_day(-1))
        [after_same] = _answers(aid, check_in["id"])
        revised = tools.answer_check_in(check_in["id"], "3", date=_day(-1))
    assert same["changed"] is False and "previous" not in same
    assert (after_same.value, after_same.source, after_same.created_at) == ("4", "athlete", before.created_at)
    assert revised["changed"] is True and revised["previous"] == "4"
    [row] = _answers(aid, check_in["id"])
    assert (row.value, row.source) == ("3", "mcp")


def test_a_same_day_change_overwrites_the_answer_in_place(aid):
    """C6, a characterization test of the plan-store redesign, rewritten on purpose by its package 1
    (the answer history). A different answer for the same question and day still overwrites the
    stored row's value, source and ``created_at`` in place (``store.record_check_in_answer``), and
    one ``answers`` row remains. What changed: the earlier value is no longer lost. Its value,
    source and ``created_at`` (verbatim, as ``answered_at``) are now one ``answer_history`` row."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    first_at, second_at = NOON - dt.timedelta(hours=3), NOON - dt.timedelta(hours=1)
    with time_machine.travel(first_at, tick=False), use_athlete(aid), open_session() as s:
        store.record_check_in_answer(s, check_in["id"], "6", _day(-1), source="athlete", today=TODAY)
        s.commit()
    with time_machine.travel(second_at, tick=False), use_athlete(aid), open_session() as s:
        out = store.record_check_in_answer(s, check_in["id"], "2", _day(-1), source="mcp", today=TODAY)
        s.commit()
    assert (out["changed"], out["previous"], out["value"]) == (True, "6", "2")
    [row] = _answers(aid, check_in["id"])
    assert (row.answer_date, row.value, row.source, row.created_at) == (_day(-1), "2", "mcp", second_at.isoformat())
    assert _history(aid) == [(check_in["id"], _day(-1), "6", "athlete", first_at.isoformat())]


# ── the answer history (plan-store package 1) ───────────────────────────────


def _history(aid) -> list[tuple[str, str, str, str, str]]:
    """Every ``answer_history`` row the athlete sees, oldest replacement first:
    ``(question_id, answer_date, value, source, answered_at)``."""
    with use_athlete(aid), open_session() as s:
        rows = s.execute(select(AnswerHistory).order_by(AnswerHistory.replaced_at, AnswerHistory.answered_at))
        return [(h.question_id, h.answer_date, h.value, h.source, h.answered_at) for h in rows.scalars()]


def _answer_at(aid, at: dt.datetime, question_id: str, value: str, day: str, *, source: str = "athlete") -> dict:
    """One answer through the writer, in its own committed transaction, on the clock at ``at``."""
    with time_machine.travel(at, tick=False), use_athlete(aid), open_session() as s:
        return store.record_check_in_answer(s, question_id, value, day, source=source, today=TODAY)


def test_the_same_answer_again_keeps_no_history(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
        tools.answer_check_in(check_in["id"], "4", date=_day(-1))
        again = tools.answer_check_in(check_in["id"], "04", date=_day(-1))
    assert again["changed"] is False
    assert _history(aid) == []


def test_three_different_answers_keep_the_two_earlier_ones_in_order(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    qid = check_in["id"]
    at = [NOON - dt.timedelta(hours=h) for h in (3, 2, 1)]
    _answer_at(aid, at[0], qid, "6", _day(-1), source="athlete")
    _answer_at(aid, at[1], qid, "4", _day(-1), source="dashboard")
    _answer_at(aid, at[2], qid, "2", _day(-1), source="mcp")
    assert _history(aid) == [
        (qid, _day(-1), "6", "athlete", at[0].isoformat()),
        (qid, _day(-1), "4", "dashboard", at[1].isoformat()),
    ]
    [row] = _answers(aid, qid)
    assert (row.value, row.source, row.created_at) == ("2", "mcp", at[2].isoformat())


def test_a_change_leaves_another_day_and_another_question_untouched(aid):
    with use_subject(EMAIL):
        knee = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
        sleep = tools.create_check_in("Slept well?", "bool", active_to=_day(5), active_from=_day(-3))
    first = NOON - dt.timedelta(hours=3)
    _answer_at(aid, first, knee["id"], "6", _day(-1))
    _answer_at(aid, first, knee["id"], "5", _day(-2))
    _answer_at(aid, first, sleep["id"], "yes", _day(-1))
    _answer_at(aid, NOON, knee["id"], "2", _day(-1), source="mcp")
    assert _history(aid) == [(knee["id"], _day(-1), "6", "athlete", first.isoformat())]
    assert [(a.answer_date, a.value, a.source, a.created_at) for a in _answers(aid, knee["id"])] == [
        (_day(-2), "5", "athlete", first.isoformat()), (_day(-1), "2", "mcp", NOON.isoformat()),
    ]
    assert [(a.answer_date, a.value, a.source, a.created_at) for a in _answers(aid, sleep["id"])] == [
        (_day(-1), "yes", "athlete", first.isoformat()),
    ]


def test_an_answer_changed_through_the_mcp_tool_keeps_the_earlier_one(aid):
    """Through the handler ``/mcp`` builds for ``answer_check_in``: the earlier answer is kept."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5))
    first = _answer_through_a_handler(check_in["id"], caller="mcp", value="7")
    with time_machine.travel(NOON + dt.timedelta(minutes=5), tick=False):
        second = _answer_through_a_handler(check_in["id"], caller="mcp", value="3")
    assert not first.is_error and not second.is_error, (first.output, second.output)
    assert _history(aid) == [(check_in["id"], TODAY.isoformat(), "7", "mcp", NOON.isoformat())]
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("3", "mcp")]


def test_another_athlete_sees_none_of_the_answer_history(aid):
    other = provision_user("other-checkins@example.com")
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    _answer_at(aid, NOON - dt.timedelta(hours=1), check_in["id"], "6", _day(-1))
    _answer_at(aid, NOON, check_in["id"], "2", _day(-1))
    assert len(_history(aid)) == 1
    assert _history(other) == []
    assert _count(other, AnswerHistory) == 0


def _overlapping(aid, first, second):
    """Two real, overlapping transactions: ``first(s)`` runs and holds its transaction open;
    ``second(s)`` must wait on a lock the first holds (seen in ``pg_locks`` as an ungranted lock in
    this database) until the first commits, then proceed. Returns what ``second`` returned."""
    holding, release = threading.Event(), threading.Event()
    errors: list[BaseException] = []
    second_out: list = []

    def _first() -> None:
        try:
            with use_athlete(aid), open_session() as s:
                first(s)
                holding.set()
                release.wait(timeout=20)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)
            holding.set()

    def _second() -> None:
        try:
            with use_athlete(aid), open_session() as s:
                second_out.append(second(s))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    one, two = threading.Thread(target=_first), threading.Thread(target=_second)
    one.start()
    try:
        assert holding.wait(timeout=10)
        two.start()
        waited = False
        for _ in range(100):
            with get_engine().connect() as c:
                if c.execute(sa_text(
                    "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
                    " WHERE NOT l.granted AND a.datname = current_database()"
                )).scalar_one():
                    waited = True
                    break
            time.sleep(0.05)
        assert waited, "the second request never waited on the first one's lock"
        assert two.is_alive()
    finally:
        release.set()
        one.join(timeout=20)
        if two.ident is not None:
            two.join(timeout=20)
    assert not errors, errors
    return second_out[0]


def _overlapping_changes(aid, question_id: str, first: str, second: str) -> dict:
    """Two overlapping answers for one day (:func:`_overlapping`): the first changes it to ``first``,
    the second, sending ``second``, waits on the answer's row lock. Returns the second's result."""
    return _overlapping(
        aid,
        lambda s: store.record_check_in_answer(s, question_id, first, _day(-1), source="dashboard", today=TODAY),
        lambda s: store.record_check_in_answer(s, question_id, second, _day(-1), source="mcp", today=TODAY),
    )


def test_two_overlapping_changes_keep_each_replaced_answer_once(aid):
    """A stored A, a change to B still uncommitted, and a change to C that arrives meanwhile: C
    waits on B's lock, then replaces B. The history is A then B, and the answer is C."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    first = NOON - dt.timedelta(hours=1)
    _answer_at(aid, first, check_in["id"], "6", _day(-1))
    out = _overlapping_changes(aid, check_in["id"], "4", "2")
    assert (out["changed"], out["previous"]) == (True, "4")
    assert [(h[2], h[3], h[4]) for h in _history(aid)] == [
        ("6", "athlete", first.isoformat()), ("4", "dashboard", NOON.isoformat()),
    ]
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("2", "mcp")]


def test_the_same_change_sent_twice_at_once_keeps_one_history_row(aid):
    """A double tap: the second B waits on the first, then finds B stored and changes nothing."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    first = NOON - dt.timedelta(hours=1)
    _answer_at(aid, first, check_in["id"], "6", _day(-1))
    out = _overlapping_changes(aid, check_in["id"], "4", "4")
    assert out["changed"] is False
    assert [(h[2], h[3], h[4]) for h in _history(aid)] == [("6", "athlete", first.isoformat())]
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("4", "dashboard")]


def test_two_first_answers_at_once_for_a_new_day_both_land(aid):
    """No answer stored for the day, and two first answers overlap: the second waits on the
    first's insert (``uq_answer_question_date``), then replaces it as it would any stored answer,
    rather than failing on the unique key. The history keeps the first."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    out = _overlapping_changes(aid, check_in["id"], "4", "2")
    assert (out["changed"], out["previous"]) == (True, "4")
    assert [(h[2], h[3]) for h in _history(aid)] == [("4", "dashboard")]
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("2", "mcp")]


def test_the_same_first_answer_sent_twice_at_once_lands_once(aid):
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    out = _overlapping_changes(aid, check_in["id"], "4", "4")
    assert out["changed"] is False
    assert _history(aid) == []
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("4", "dashboard")]


def test_the_history_row_and_the_overwrite_land_or_fail_together(aid, monkeypatch):
    """The history row is flushed to the database before the answer's UPDATE is sent; an
    exception raised between the two (here, from the overwrite's timestamp) rolls the
    transaction back, so no history row is left and the stored answer is as it was."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5), active_from=_day(-3))
    first = NOON - dt.timedelta(hours=1)
    _answer_at(aid, first, check_in["id"], "6", _day(-1))
    inserted: list[AnswerHistory] = []

    def _note_history_inserts(session, _context, _instances) -> None:
        inserted.extend(o for o in session.new if isinstance(o, AnswerHistory))

    def _fail_the_overwrite() -> str:
        raise RuntimeError("the overwrite failed")

    event.listen(SASession, "before_flush", _note_history_inserts)
    monkeypatch.setattr(store, "utc_stamp", _fail_the_overwrite)
    try:
        with use_subject(EMAIL), pytest.raises(RuntimeError, match="the overwrite failed"):
            tools.answer_check_in(check_in["id"], "2", date=_day(-1))
    finally:
        event.remove(SASession, "before_flush", _note_history_inserts)
    assert len(inserted) == 1, "the failure must come after the history row was sent to the database"
    assert _history(aid) == []
    [row] = _answers(aid, check_in["id"])
    assert (row.value, row.source, row.created_at) == ("6", "athlete", first.isoformat())


def test_answer_check_in_refuses_an_unknown_id(aid):
    with use_subject(EMAIL), pytest.raises(ValueError, match="no check-in"):
        tools.answer_check_in("q_0000000000", "3")


def _answer_through_a_handler(question_id: str, *, caller: str, value: str = "3"):
    """The answer verb exactly as a surface calls it — through the handler built for
    that caller, with no allow-list in front of it."""
    (spec,) = [s for s in build_specs(EMAIL, caller=caller) if s.name == "answer_check_in"]
    return anyio.run(spec.handler, {"question_id": question_id, "value": value})


@pytest.mark.parametrize("caller", ["mcp"])
def test_the_attended_surfaces_record_the_athletes_answer(aid, caller):
    """The athlete's own Claude is a conversation the athlete is in: the answer is
    theirs, recorded with the surface it came through."""
    with use_subject(EMAIL):
        check_in = tools.create_check_in("Left knee pain 0-10?", "scale_0_10", active_to=_day(5))
    result = _answer_through_a_handler(check_in["id"], caller=caller)
    assert not result.is_error, result.output
    assert [(a.value, a.source) for a in _answers(aid, check_in["id"])] == [("3", caller)]


# ── the registry ────────────────────────────────────────────────────────────

CHECK_IN_VERBS = ("create_check_in", "update_check_in", "answer_check_in")
WP5_TOOLS = ("list_interactions", *CHECK_IN_VERBS)


def test_the_check_in_verbs_are_published_and_the_question_verbs_are_not():
    published = dict(tools.iter_tools())
    optional = dict(tools.iter_optional_tools())
    assert set(WP5_TOOLS) <= set(published)
    assert not {"list_questions", "create_question", "reschedule_question", "end_question"} & set(published)
    assert not {"checkin_load_history", "rehab_load_history"} & (set(optional) | set(published))
    hints = {name: tools.tool_annotations(published[name]) for name in WP5_TOOLS}
    assert hints["list_interactions"]["readOnlyHint"] is True
    assert hints["create_check_in"] | {} == {
        "readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,
    }
    for name in ("update_check_in", "answer_check_in"):  # each can replace what is there
        assert (hints[name]["destructiveHint"], hints[name]["idempotentHint"]) == (True, True), name


def test_each_definition_fits_its_cap_and_names_only_published_tools():
    published = dict(tools.iter_tools())
    named = [(name, published[name]) for name in WP5_TOOLS]
    # Every adapter a registry module holds, published or not, and every tool name the
    # registry has ever held: a description naming an unpublished one sends the caller to a
    # tool it does not have.
    from tests.traen.app.tool_sets import DROPPED_TOOLS, MERGED_AWAY

    adapters = {
        obj.__name__ for obj in vars(tools).values()
        if callable(obj) and getattr(obj, "__module__", "").startswith("traen.app.tools.")
    } | DROPPED_TOOLS | MERGED_AWAY
    unpublished = adapters - set(published)
    assert {"create_question", "list_questions", "rehab_load_history", "checkin_load_history"} <= unpublished
    for name, fn in named:
        description, schema = description_for(fn), schema_for(fn)
        size = len(description) + len(json.dumps(schema, ensure_ascii=False))
        assert size <= tool_cap(name), (name, size)
        assert len(description) <= 400, (name, len(description))  # one tight paragraph (the runbook's §2)
        texts = [description] + [p.get("description", "") for p in schema["properties"].values()]
        for text in texts:
            assert not set(re.findall(r"\b[a-z]+(?:_[a-z0-9]+)+\b", text)) & unpublished, (name, text)
        for param, spec in schema["properties"].items():
            assert len(spec.get("description", "")) <= 100, (name, param)
