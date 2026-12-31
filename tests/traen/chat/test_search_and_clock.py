"""The coach's own reads of the thread (``search_conversation``, ``read_conversation``), the clock line it reads
after each athlete message, and the pages the screen reads.
"""

from __future__ import annotations

import datetime as dt
from typing import get_args

import pytest
from pydantic import ValidationError
from sqlalchemy import update

from traen.chat import display, prompt, store, tools
from traen.chat.clock import clock_line, gap_text
from traen.db.coach_chat_models import CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session

pytestmark = pytest.mark.fail_closed


def _say(s, thread, kind: str, words: str, turn=None) -> CoachMessage:
    role = "user" if kind == "athlete" else "assistant"
    return store.append(s, thread, role=role, kind=kind, content=[{"type": "text", "text": words}],
                        search_text=words, turn_id=turn)


@pytest.fixture
def thread(athlete):
    with use_athlete(athlete), open_session() as s:
        t = CoachThread()
        s.add(t)
        s.flush()
        _say(s, t, "athlete", "My left knee aches after long runs on the road.")
        _say(s, t, "reply", "Let us keep the long run on trails this month.")
        _say(s, t, "athlete", "I have a marathon on 2027-04-11.")
        _say(s, t, "reply", "Noted: eighteen weeks out.")
        return t.id


def _search(athlete, thread_id, **kw) -> dict:
    with use_athlete(athlete):
        return tools.search_conversation(thread_id, tools.SearchConversation(**kw))


def test_search_finds_every_word_and_falls_back_to_parts_of_words(athlete, thread):
    found = _search(athlete, thread, query="knee long")
    assert found["matched"] == 1 and found["hits"][0]["message"] == 1 and found["hits"][0]["who"] == "athlete"
    assert _search(athlete, thread, query="marath")["hits"][0]["message"] == 3  # no whole word: a substring
    assert _search(athlete, thread, query="long", who="coach")["hits"][0]["message"] == 2
    assert _search(athlete, thread, query="swimming")["matched"] == 0


def test_read_conversation_shows_a_message_with_its_neighbours(athlete, thread):
    with use_athlete(athlete):
        shown = tools.read_conversation(thread, tools.ReadConversation(message=3, before=1, after=1))
    assert [m["message"] for m in shown["messages"]] == [2, 3, 4]
    assert shown["messages"][1]["text"] == "I have a marathon on 2027-04-11."


def test_the_evidence_tool_offers_each_theme_the_skill_holds_and_names_it():
    """``read_training_evidence`` lists its themes (D315): the skill's files, each with its gloss, and no other."""
    assert get_args(tools.EvidenceTheme) == prompt.evidence_themes()
    (definition,) = [d for d in tools.CHAT_DEFINITIONS if d["name"] == "read_training_evidence"]
    theme = definition["input_schema"]["properties"]["theme"]
    assert theme["enum"] == list(prompt.evidence_themes())
    assert all(name in theme["description"] for name in prompt.evidence_themes())
    with pytest.raises(ValidationError):
        tools.ReadTrainingEvidence(theme="nutrition")


def test_the_clock_line_names_the_time_the_gap_and_what_changed():
    zone = dt.timezone.utc
    now = dt.datetime(2026, 12, 19, 21, 36, tzinfo=zone)
    assert clock_line(None, now=now, zone=zone, zone_name="UTC", previous=None) == (
        "Now: Saturday 2026-12-19, 21:36 (UTC). This is the first message here.")
    assert gap_text(7 * 3600 + 12 * 60) == "7 h 12 min"


def test_the_clock_line_names_what_it_counted_when_none_of_it_changed(athlete):
    now = dt.datetime.now(dt.timezone.utc)
    with use_athlete(athlete), open_session() as s:
        line = clock_line(s, now=now, zone=dt.timezone.utc, zone_name="UTC", previous=now - dt.timedelta(hours=3))
    # Never "nothing changed": sleep, wellness and settings are not counted.
    assert line.endswith(", 3 h ago. Since then in traen: no new activity, plan change by others, change of a goal or "
                         "their week by the athlete, check-in answer, session comment or session report.")


def test_a_page_pairs_each_athlete_message_with_its_answer_and_says_when_older_ones_exist(athlete):
    with use_athlete(athlete), open_session() as s:
        t = CoachThread()
        s.add(t)
        s.flush()
        for i in range(3):
            turn = CoachTurn(thread_id=t.id, athlete_seq=store.last_seq(s, t) + 1, status="done")
            s.add(turn)
            s.flush()
            _say(s, t, "athlete", f"Question {i}", turn.id)
            _say(s, t, "reply", f"Answer {i}", turn.id)
        s.execute(update(CoachTurn).values(finished_at=dt.datetime(2026, 12, 19)))
        newest, more = display.page(s, t, limit=2)
        assert more and [m["parts"][0]["text"] for m in newest] == ["Question 1", "Answer 1", "Question 2",
                                                                    "Answer 2"]
        older, more = display.page(s, t, before=newest[0]["seq"], limit=2)
        assert not more and [m["parts"][0]["text"] for m in older] == ["Question 0", "Answer 0"]
        replay, _ = display.page(s, t, after=4)
        assert [m["parts"][0]["text"] for m in replay] == ["Question 2", "Answer 2"]
