"""The coach's assessment of a completed session: what the write accepts, what it keeps, and what came in later.

The owner's rule (roadmap idea 5): traen measures, the coach judges, and missing data is never a failure. So an
assessment needs a session that was done; one nobody recorded or described takes ``cannot_tell`` alone (E-S314); the
purpose and the facts it was judged on are stamped in the write; a comment, a record or another recording that lands
later is named beside it, never folded into it. The brief counts the key sessions done and names those with none.

A made-up week, 2026-W48, read on its Wednesday (``CLOCK``). A revision's time is the database's own clock, so what
lands "after" it is written an hour from now.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.item_writes import CLOCK, TODAY, create, item_row, new, put, refused, revisions
from tests.traen.plan_items.measure_rows import seed_activity
from tests.traen.plan_seed import seed_week
from traen.analytics import plan_measures as pm
from traen.coach import assessments
from traen.coach.assessments import assessments_for, brief_key_sessions
from traen.coach.items.undo import revert_item, undo_item_write
from traen.coach.items.write import PlanItemsRefused
from traen.db.session import session_scope
from traen.interactions.completion import complete_session
from traen.interactions.input_log import APP
from traen.interactions.session_report_write import put_session_report
from traen.interactions.store import add_comment
from traen.schemas.session_report import SessionReportPatch
from traen.sync.manual import remove_completion

WEEK = "2026-W48"
#: Monday's tempo run, recorded; Tuesday's threshold ride, ticked; today's run, not done; next Monday's too.
RUN, RIDE, TODAYS = "s_asrun00001", "s_asride0001", "s_astoday001"
RUN_KEY = "asmt-run-1"


@pytest.fixture
def week(engine):
    """The week planned, the run recorded and the ride ticked with nothing said."""
    with time_machine.travel(CLOCK - dt.timedelta(days=9), tick=False):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="mon", minutes=45, workout_type="tempo", sid=RUN, title="Tempo run",
                              difficulty=7),
            endurance_session(sport="bike", day="tue", minutes=60, workout_type="threshold", sid=RIDE,
                              title="Threshold ride", difficulty=7),
            endurance_session(sport="run", day="wed", minutes=30, workout_type="tempo", sid=TODAYS, title="Tempo two",
                              difficulty=7),
        ]))
    with session_scope(engine) as s:
        seed_activity(s, day=dt.date(2026, 11, 23), minutes=46, key=RUN_KEY, distance_km=9.0, planned_session_id=RUN)
    _at(engine, CLOCK, lambda s: complete_session(s, RIDE, strength=None))
    return engine


def _at(engine, clock, call):
    with time_machine.travel(clock, tick=False), session_scope(engine) as s:
        return call(s)


def _judgement(session: str = RUN, **changed) -> dict:
    return {"kind": "assessment", "status": "written", "session": session, "outcome": "partly", "next": "repeat",
            "why": "made-up evidence"} | changed


def _tick_key(engine) -> str:
    """The key of the ticked ride's own activity."""
    with session_scope(engine) as s, time_machine.travel(CLOCK, tick=False):
        return pm.assessed_session(s, RIDE, today=TODAY).activity_key


def _view(engine, session: str = RUN, key: str | None = RUN_KEY):
    with session_scope(engine) as s:
        return assessments_for(s, {session: key}).get(session)


def _later() -> dt.datetime:
    return dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)


# ── what the write keeps ─────────────────────────────────────────────────────


def test_an_assessment_keeps_the_purpose_and_the_facts_it_was_judged_on(week):
    """The stamp is the session as it stood: its purpose, its recording and the facts every reader serves."""
    result = put(week, new(_judgement()))
    judged = result.items[0].measures["assessment"]
    assert (judged["title"], judged["purpose"], judged["day"]) == ("Tempo run", "test", "2026-11-23")
    assert (judged["status"], judged["activity_key"]) == ("completed", RUN_KEY)
    assert judged["key_part"]["evidence"] == "partly_measured"
    assert judged["key_part"]["work"] == [
        "The whole recording is 46 min against 45 planned, warm-up and cool-down included."]
    assert revisions(week, result.items[0].id)[0].measures["assessment"] == judged
    assert item_row(week, result.items[0].id).is_open is False


def test_a_later_look_revises_or_confirms_it_and_stamps_the_facts_anew(week):
    item_id, token = create(week, _judgement())
    with session_scope(week) as s:
        put_session_report(s, RUN_KEY, SessionReportPatch(session_rpe=8), source=APP)
    revised = put(week, ({**_judgement(outcome="achieved", next="progress"), "id": item_id}, token)).items[0]
    assert "The whole session was rated 8 of 10" in revised.measures["assessment"]["key_part"]["effort"][0]
    confirmed = put(week, confirm=[item_id], reason=f"looked again at {item_id}")
    assert confirmed.confirmed == [item_id]
    assert len(revisions(week, item_id)) == 3
    assert revisions(week, item_id)[-1].measures["assessment"] == revised.measures["assessment"]


# ── what it refuses: no false failure ────────────────────────────────────────


@pytest.mark.parametrize("said", [None, SessionReportPatch(session_rpe=7), SessionReportPatch(feel=2)],
                         ids=["a tick", "a rating alone", "a feel alone"])
@pytest.mark.parametrize("outcome", ["achieved", "partly", "not_achieved"])
def test_a_session_nobody_recorded_or_described_takes_cannot_tell_alone(week, said, outcome):
    """The science pre-review's case: a tick with RPE 7 and no words says nothing of the key part, so neither a
    success nor a failure may rest on it."""
    if said is not None:
        with session_scope(week) as s:
            put_session_report(s, _tick_key_in(s), said, source=APP)
    message = refused(week, new(_judgement(RIDE, outcome=outcome)), code="VERDICT_NO_EVIDENCE")
    assert "cannot_tell" in message
    assert put(week, new(_judgement(RIDE, outcome="cannot_tell"))).items[0].status == "created"


def _tick_key_in(s) -> str:
    with time_machine.travel(CLOCK, tick=False):
        return pm.assessed_session(s, RIDE, today=TODAY).activity_key


def test_a_ticked_session_the_athlete_described_may_be_judged(week):
    """The near miss: their comment is a word on how it went."""
    _at(week, CLOCK, lambda s: add_comment(s, RIDE, "made-up words"))
    result = put(week, new(_judgement(RIDE, outcome="not_achieved"))).items[0]
    assert result.measures["assessment"]["key_part"]["evidence"] == "reported"


def test_a_question_asked_the_day_before_is_no_word_on_how_it_went(week):
    """"Can I move this to Friday?" and then a tick: nothing said how the ride went."""
    _at(week, CLOCK - dt.timedelta(days=2), lambda s: add_comment(s, RIDE, "made-up question"))
    refused(week, new(_judgement(RIDE, outcome="achieved")), code="VERDICT_NO_EVIDENCE")
    _at(week, CLOCK - dt.timedelta(days=1), lambda s: add_comment(s, RIDE, "made-up words"))
    assert put(week, new(_judgement(RIDE, outcome="achieved"))).items[0].status == "created"


@pytest.mark.parametrize(("clock", "status"), [(CLOCK, "today"), (CLOCK + dt.timedelta(days=1), "missed")])
def test_a_session_not_done_is_not_assessed(week, clock, status):
    """One missed is missed, whatever the outcome said of it; "cannot tell" is no way round it."""
    for outcome in ("not_achieved", "cannot_tell"):
        message = refused(week, new(_judgement(TODAYS, outcome=outcome)), code="FORMAT", clock=clock)
        assert f"is {status}" in message


def test_a_session_the_plan_does_not_hold_is_unknown(week):
    refused(week, new(_judgement("s_nosuch0001")), code="UNKNOWN_ID")


def test_what_could_not_be_told_is_no_reason_to_progress(week):
    refused(week, new(_judgement(outcome="cannot_tell", next="progress")), code="FORMAT")


def test_one_written_assessment_a_session_and_its_session_is_sealed(week):
    item_id, token = create(week, _judgement())
    message = refused(week, new(_judgement(outcome="achieved", why="another")), code="STALE_ITEM", tool="plan_items")
    assert item_id in message
    refused(week, ({**_judgement(RIDE, outcome="cannot_tell"), "id": item_id}, token), code="SEALED")
    refused(week, new(_judgement(RIDE, outcome="cannot_tell")),
            new(_judgement(RIDE, outcome="cannot_tell", why="twice")), code="FORMAT")
    # Withdrawn, it frees the session for another.
    put(week, ({**_judgement(status="withdrawn"), "id": item_id}, token))
    assert create(week, _judgement(why="written afresh"))[0] != item_id


# ── undo and restore: the same guard on the same read ────────────────────────


def _undo(engine, write_id: str):
    with time_machine.travel(CLOCK, tick=False):
        return undo_item_write(engine, write_id, author="mcp", reason="made-up undo", stamp_measures=pm.stamp)


def test_an_undo_withdraws_it_and_an_undone_undo_brings_it_back_stamped(week):
    write = put(week, new(_judgement()))
    item_id = write.items[0].id
    undone = _undo(week, write.write_id)
    assert item_row(week, item_id).status == "withdrawn" and _view(week) is None
    _undo(week, undone.write_id)
    assert _view(week).outcome == "partly"
    assert revisions(week, item_id)[-1].measures["assessment"]["key_part"]["evidence"] == "partly_measured"


def test_a_restore_passes_the_guard_the_write_passed(week):
    """The words it rested on are gone with the tick; bringing the old judgement back would state a failure on
    nothing, so the restore is refused whole."""
    _at(week, CLOCK, lambda s: put_session_report(
        s, _tick_key_in(s), SessionReportPatch(notes="made-up words"), source=APP))
    item_id, token = create(week, _judgement(RIDE, outcome="not_achieved"))
    _at(week, CLOCK, lambda s: put_session_report(s, _tick_key_in(s), SessionReportPatch(notes=None), source=APP))
    put(week, ({**_judgement(RIDE, outcome="cannot_tell"), "id": item_id}, token))
    with time_machine.travel(CLOCK, tick=False), pytest.raises(PlanItemsRefused) as caught:
        revert_item(week, item_id, 1, author="mcp", reason="made-up restore", stamp_measures=pm.stamp)
    assert caught.value.code == "VERDICT_NO_EVIDENCE"
    assert item_row(week, item_id).content["outcome"] == "cannot_tell"


# ── what came in after it ────────────────────────────────────────────────────


def test_a_comment_or_a_record_from_before_it_is_no_news(week):
    _at(week, dt.datetime.now(dt.UTC) - dt.timedelta(hours=1), lambda s: add_comment(s, RUN, "made-up words"))
    create(week, _judgement())
    assert _view(week).came_in_since == []


def test_what_came_in_later_is_named_and_a_second_look_clears_it(week):
    item_id, _ = create(week, _judgement())
    _at(week, _later(), lambda s: add_comment(s, RUN, "made-up words"))
    _at(week, _later(), lambda s: put_session_report(s, RUN_KEY, SessionReportPatch(session_rpe=8), source=APP))
    view = _view(week)
    assert view.came_in_since == ["a comment", "the session record"]
    assert (view.outcome, view.why) == ("partly", "made-up evidence")  # it stands as written
    # The words are not the item's: nothing of them is served beside it.
    assert "made-up words" not in str(view.view())


def test_another_recording_or_none_is_named(week):
    create(week, _judgement())
    assert _view(week, key="asmt-run-2").came_in_since == ["another recording"]
    assert _view(week, key=None).came_in_since == ["its recording gone"]


def test_a_tick_taken_back_leaves_the_assessment_and_says_so(week):
    create(week, _judgement(RIDE, outcome="cannot_tell"))
    _at(week, CLOCK, lambda s: remove_completion(s, RIDE))
    assert _view(week, RIDE, None).came_in_since == ["its recording gone"]


# ── the brief's key sessions ─────────────────────────────────────────────────


@pytest.fixture
def from_the_start(monkeypatch):
    monkeypatch.setattr(assessments, "ASSESSED_FROM", dt.date(2026, 11, 2))


def _brief_lines(engine, today: dt.date = TODAY) -> list[str]:
    with time_machine.travel(CLOCK, tick=False), session_scope(engine) as s:
        return brief_key_sessions(s, today=today)


def test_the_brief_names_the_key_sessions_nobody_assessed_and_says_what_was_judged(week, from_the_start):
    """Two key sessions done (today's is not), the newest first; one assessed, its line says what was judged."""
    assert _brief_lines(week) == [f"since 2026-11-12: 2, assessed 0; not assessed {RIDE} 11-24, {RUN} 11-23"]
    item_id, _ = create(week, _judgement())
    _at(week, _later(), lambda s: add_comment(s, RUN, "made-up words"))
    assert _brief_lines(week) == [
        f"since 2026-11-12: 2, assessed 1; not assessed {RIDE} 11-24",
        f"{RUN} 11-23 run Tempo run: partly achieved, next repeat ({item_id}); since then a comment",
    ]


def test_no_session_from_before_assessments_began_is_asked_for(week, monkeypatch):
    monkeypatch.setattr(assessments, "ASSESSED_FROM", dt.date(2026, 11, 24))
    assert _brief_lines(week) == [f"since 2026-11-24: 1, assessed 0; not assessed {RIDE} 11-24"]
    monkeypatch.setattr(assessments, "ASSESSED_FROM", dt.date(2026, 11, 25))
    assert _brief_lines(week) == ["since 2026-11-25: none"]


def test_the_names_are_capped_and_the_rest_counted(week, from_the_start, monkeypatch):
    monkeypatch.setattr(assessments, "LACKING_NAMED", 1)
    assert _brief_lines(week) == [f"since 2026-11-12: 2, assessed 0; not assessed {RIDE} 11-24, +1"]
