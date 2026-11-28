"""An answer given today to an older day is today's input (the 2026-11-26 review).

``list_interactions`` read answers by the day they are FOR alone, so an answer the athlete
gave today to a check-in day before the window, or a correction of one, never reached the
opening read. The read now also takes an answer given or last changed in the range
(``Answer.created_at``, which an overwrite resets), and such an answer says the day it was
given (``given_on``), as a session report written today about an old run is listed (BH-15).
"""

from __future__ import annotations

import datetime as dt

from traen.db.context import use_athlete
from traen.db.interactions_models import Answer
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import provision_user
from traen.interactions import athlete_input, store

TODAY = dt.date(2026, 6, 30)
SINCE = TODAY - dt.timedelta(days=14)
OLD_DAY = "2026-06-02"  # before the 14-day window


def _question(s) -> str:
    qid = store.create_question(s, "Legs heavy (0-10)?", "scale_0_10", "2026-06-01", "2026-07-31", "daily").id
    s.flush()
    return qid


def _answer(s, qid: str, day: str, value: str, given: str) -> None:
    s.add(Answer(question_id=qid, answer_date=day, value=value, source="athlete", created_at=given))
    s.flush()


def test_an_answer_given_today_to_an_old_day_is_in_the_read_and_says_when():
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        qid = _question(s)
        _answer(s, qid, OLD_DAY, "7", given="2026-06-30T07:00:00+00:00")
        view = athlete_input.list_interactions(s, SINCE, today=TODAY)
    [answer] = view.answers
    assert (answer.date, answer.value, answer.given_on) == (OLD_DAY, "7", "2026-06-30")


def test_an_old_answer_given_long_ago_stays_out():
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        qid = _question(s)
        _answer(s, qid, OLD_DAY, "3", given="2026-06-02T07:00:00+00:00")
        assert athlete_input.list_interactions(s, SINCE, today=TODAY).answers == []


def test_an_answer_given_on_its_own_day_has_no_given_on():
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        qid = _question(s)
        _answer(s, qid, "2026-06-29", "2", given="2026-06-29T06:00:00+00:00")
        [answer] = athlete_input.list_interactions(s, SINCE, today=TODAY).answers
    assert answer.given_on is None
    assert "given_on" not in answer.model_dump(exclude_none=True)


def test_a_correction_today_of_an_old_answer_brings_it_back_with_its_new_value():
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        qid = _question(s)
        _answer(s, qid, OLD_DAY, "3", given="2026-06-02T07:00:00+00:00")
        # The gated writer overwrites in place and stamps the real clock, which is after TODAY.
        store.record_check_in_answer(s, qid, "8", OLD_DAY, source="athlete", today=TODAY)
        [answer] = athlete_input.list_interactions(s, SINCE, today=TODAY).answers
    assert (answer.date, answer.value) == (OLD_DAY, "8")
    assert answer.given_on is not None and answer.given_on > OLD_DAY
