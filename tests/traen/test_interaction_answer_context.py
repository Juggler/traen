"""An answer carries the question that makes it readable (issue #215).

``list_interactions`` used to project ``question_id``/``answer_date``/``value``,
so a stored ``"1"`` was uninterpretable until the reader called
``list_questions`` and joined the two ledgers by hand — the extra lookup 19 of 20
recorded daily-routine retrospectives made. These tests pin the four properties
that fix costs: the context is really there and really paired, it is joined in a
bounded query rather than one per answer, it stays inside the athlete's RLS
scope, and an answer whose question is not visible is neither guessed at nor
dropped. Since the MCP pivot the schedule rides on the same read, as ``check_ins``, and
since WORKLOG D203 the tool names each question once: on its check-in when that is listed
beside the answer, on the answer otherwise.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import event

from tests.traen.activity_fixtures import add_activity
from traen.app.tools import interactions as tools
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.interactions_models import Answer
from traen.db.session import get_engine, session_scope
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.interactions import athlete_input, store

STIFFNESS = "Right achilles morning stiffness (0-10)?"
SLEPT_BADLY = "Did you sleep badly?"
WINDOW = ("2026-06-01", "2026-07-31")
DAY = "2026-06-21"
#: The athlete's today for the answers written here: after every day they answer.
TODAY = dt.date(2026, 6, 30)


def _counting(engine):
    counter = {"n": 0}

    def _count(conn, cursor, statement, parameters, context, executemany):
        counter["n"] += 1

    event.listen(engine, "before_cursor_execute", _count)
    return counter, lambda: event.remove(engine, "before_cursor_execute", _count)


def _two_questions(s) -> tuple[str, str]:
    """Two differently-typed questions, both answered "1" on the same day —
    the issue's reproduction: identical values, incompatible meanings."""
    scale = store.create_question(s, STIFFNESS, "scale_0_10", *WINDOW, "daily")
    yes_no = store.create_question(s, SLEPT_BADLY, "bool", *WINDOW, "daily")
    store.record_check_in_answer(s, scale.id, "1", DAY, source="dashboard", today=TODAY)
    # Seeded as a row: the gated writer stores a yes/no answer as "yes", but a "1" on a
    # yes/no check-in is on record (the dashboard stored values unchecked before WP31),
    # and the read must still tell it from the 0-10 "1".
    s.add(Answer(question_id=yes_no.id, answer_date=DAY, value="1", source="athlete",
                 created_at="2026-06-21T06:00:00+00:00"))
    s.flush()
    return scale.id, yes_no.id


def test_a_value_of_one_reads_on_its_own_without_a_second_question_lookup():
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        scale_id, bool_id = _two_questions(s)

    with use_subject("luka@example.com"):
        out = tools.list_interactions(since="2026-06-01")

    by_id = {a["question_id"]: a for a in out["answers"]}
    asked = {c["id"]: c for c in out["check_ins"]}
    assert set(by_id) == {scale_id, bool_id}
    # Same value on both — the question each answers is the whole difference
    # between a low symptom score and a yes. Both check-ins are listed in the same
    # result, so each answer names its question by question_id alone (WORKLOG D203).
    assert by_id[scale_id]["value"] == by_id[bool_id]["value"] == "1"
    assert (asked[scale_id]["prompt"], asked[scale_id]["kind"]) == (STIFFNESS, "scale_0_10")
    assert (asked[bool_id]["prompt"], asked[bool_id]["kind"]) == (SLEPT_BADLY, "bool")
    # The stable handle and the date survive: they are what the write verbs take
    # and what dates the evidence.
    assert by_id[scale_id]["date"] == DAY


def test_the_schedule_rides_on_the_same_read_as_check_ins():
    """Reading an answer needs no second call, and since the MCP pivot neither does
    reading the schedule: the check-ins carry the window, the answers what interprets
    them — never an injury link or an activity key, which left with the agents."""
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        scale_id, _bool_id = _two_questions(s)

    with use_subject("luka@example.com"):
        out = tools.list_interactions(since="2026-06-01")

    # ``given_on`` is there only for an answer given on another day than its own (the seeded
    # rows here: the gated writer stamps the real clock), never a second lookup's key. Each
    # check-in is listed, so its question's prompt and kind are on it alone.
    keys = {"question_id", "date", "value"}
    assert len(out["answers"]) == 2
    assert all(keys <= set(a) <= keys | {"given_on"} for a in out["answers"])
    [check_in] = [c for c in out["check_ins"] if c["id"] == scale_id]
    assert (check_in["active_from"], check_in["active_to"], check_in["kind"]) == (*WINDOW, "scale_0_10")
    assert {"status", "missing_days", "prompt"} <= set(check_in)


def test_an_answer_names_its_question_once_and_keeps_it_when_its_check_in_is_not_listed():
    """An answer to a check-in listed beside it carries its question_id, date and value; one
    whose check-in is not listed (its window ended before ``since``: a late answer given in the
    window to a day before it) keeps the question's prompt and kind (WORKLOG D203). The view
    inside traen keeps every answer paired."""
    athlete = provision_user("luka@example.com")
    with use_athlete(athlete), session_scope(get_engine()) as s:
        scale_id, bool_id = _two_questions(s)
        ended = store.create_question(s, "Calf tightness (0-10)?", "scale_0_10", "2026-05-01", "2026-05-31", "daily")
        s.flush()
        # Given on 2026-06-21 for a May day: in the window by when it was given, its check-in not.
        s.add(Answer(question_id=ended.id, answer_date="2026-05-30", value="4", source="athlete",
                     created_at="2026-06-21T06:00:00+00:00"))
        s.flush()

    with use_subject("luka@example.com"):
        out = tools.list_interactions(since="2026-06-01")

    listed = {c["id"] for c in out["check_ins"]}
    by_id = {a["question_id"]: a for a in out["answers"]}
    assert scale_id in listed and ended.id not in listed and set(by_id) == {scale_id, bool_id, ended.id}
    assert {"prompt", "kind"}.isdisjoint(by_id[scale_id]) and {"prompt", "kind"}.isdisjoint(by_id[bool_id])
    assert (by_id[ended.id]["prompt"], by_id[ended.id]["kind"]) == ("Calf tightness (0-10)?", "scale_0_10")
    assert by_id[ended.id]["given_on"] == "2026-06-21" and by_id[ended.id]["value"] == "4"

    with use_athlete(athlete), session_scope(get_engine()) as s:
        view = athlete_input.list_interactions(s, dt.date(2026, 6, 1), today=TODAY)
    assert all(a.prompt is not None and a.kind is not None for a in view.answers)


def _seed_everything(s, question_id: str, days: range) -> None:
    """Answers on ``days`` of June, and per day a comment on a planned session and a
    reported activity — every half of the read with rows in it. The week is seeded by
    the caller."""
    for day in days:
        on = dt.date(2026, 6, day)
        store.record_check_in_answer(s, question_id, "1", on.isoformat(), source="dashboard", today=TODAY)
        session_id = f"s_bound{day:05d}"
        s.add(PlanSession(id=session_id, iso_week="2026-W25", ordinal=day, day="tue", sport="run",
                          title=f"Run {day}", prescription={}, revision=1))
        s.flush()
        store.add_comment(s, session_id, f"felt fine on day {day}")
        raw_id = add_activity(s, dt.datetime.combine(on, dt.time(7), tzinfo=dt.UTC), minutes=40, key=f"g-bound-{day}",
                              title=f"Run {day}").raw_activity_id
        s.add(SessionReport(raw_activity_id=raw_id, session_rpe=4, notes="steady", source="dashboard"))
        s.flush()


def test_the_read_is_bounded_not_one_query_per_item():
    """A fixed number of statements however many items the window holds: the
    check-ins and their answer days, the answers WITH their questions, the comments
    and their planned sessions, the window's activities and their reports. A per-item
    lookup would grow with the archive, which is the regression this repo has paid for
    before."""
    athlete = provision_user("luka@example.com")
    engine = get_engine()
    with use_athlete(athlete), session_scope(engine) as s:
        question = store.create_question(s, STIFFNESS, "scale_0_10", *WINDOW, "daily")
        s.add(PlanWeek(iso_week="2026-W25", revision=1))
        s.flush()
        _seed_everything(s, question.id, range(1, 3))

    def count():
        with use_athlete(athlete), session_scope(engine) as s:
            s.connection()  # begin the transaction (the tenant stamp) OUTSIDE the window
            counter, remove = _counting(engine)
            try:
                view = athlete_input.list_interactions(s, dt.date(2026, 6, 1), today=dt.date(2026, 6, 30))
            finally:
                remove()
            return counter["n"], view

    few_statements, few = count()
    assert (len(few.answers), len(few.comments), len(few.session_reports)) == (2, 2, 2)

    with use_athlete(athlete), session_scope(engine) as s:
        _seed_everything(s, question.id, range(3, 21))

    many_statements, many = count()
    assert (len(many.answers), len(many.comments), len(many.session_reports)) == (20, 20, 20)
    assert many_statements == few_statements
    # Every one of the twenty is still fully readable from the one join.
    assert all(a.prompt == STIFFNESS and a.kind == "scale_0_10" for a in many.answers)
    assert all(c.session_title and c.sport == "run" for c in many.comments)


def test_answers_and_their_question_context_stay_inside_the_athletes_scope():
    """Two athletes, and the join rides RLS on both sides.

    ``answers.question_id`` is a plain FK to ``questions.id``, which is unique per
    ROW rather than per athlete — so the data model permits an answer pointing at
    a question this athlete cannot see. The write verb refuses to create one; the
    read still has to behave if one exists, and "behave" means keeping the
    athlete's own answer while disclosing nothing of the other athlete's prompt.
    """
    alice = provision_user("alice@example.com")
    bob = provision_user("bob@example.com")

    with use_athlete(bob), session_scope(get_engine()) as s:
        bobs = store.create_question(s, "Bob's own wording (0-10)?", "scale_0_10", *WINDOW, "daily")
        store.record_check_in_answer(s, bobs.id, "7", DAY, source="dashboard", today=TODAY)

    with use_athlete(alice), session_scope(get_engine()) as s:
        # The write path is closed: an answer to a question outside this scope
        # would insert under the caller and never surface.
        with pytest.raises(ValueError):
            store.record_check_in_answer(s, bobs.id, "1", DAY, source="dashboard", today=TODAY)

    # Reach past the write path the way the FK allows, then read. (A different
    # date because ``uq_answer_question_date`` is unique per question, not per
    # athlete — which is only reachable at all through this same back door.)
    with use_athlete(alice), session_scope(get_engine()) as s:
        s.add(Answer(question_id=bobs.id, answer_date="2026-06-22", value="1",
                     source="athlete", created_at="2026-06-22T06:00:00+00:00"))

    with use_athlete(alice), session_scope(get_engine()) as s:
        alices = athlete_input.list_interactions(s).answers
    # Kept, not dropped by an inner join; unlabelled, not guessed at; and it
    # carries none of Bob's wording.
    assert [(a.question_id, a.value, a.prompt, a.kind) for a in alices] == [(bobs.id, "1", None, None)]

    with use_athlete(bob), session_scope(get_engine()) as s:
        his = athlete_input.list_interactions(s).answers
    # Bob sees his own answer, with his own prompt, and never Alice's row.
    assert [(a.value, a.prompt, a.kind) for a in his] == [("7", "Bob's own wording (0-10)?", "scale_0_10")]
