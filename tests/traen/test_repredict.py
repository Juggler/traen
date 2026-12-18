"""`traen db repredict` (WORKLOG D170): a fix to the rules that issue a prediction reaches the
sessions still to come, and nothing else.

A record is frozen on the revision that issued it (session stimulus W2c), so the RPE fix of
2026-11-23 left every easy run planned before it reading tempo. The repredict cuts one system
revision per session dated today or later with no activity whose expectation the current rules
issue differently, content unchanged; it edits no record and touches no past or done session.
"""

from __future__ import annotations

import datetime as dt
from datetime import UTC

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import write_week
from traen.analytics.forecast import estimator
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.app.surface import use_tool_caller
from traen.coach.write import REPREDICT_AUTHOR, repredict_sessions
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.scoped import get_plan_session
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user, use_subject

SUBJECT = "repredict@example.com"
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)  # Monday; the week written is 2026-W40
WEEK = "2026-W40"
EASY = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: easy\n"
    "          prescription: {mode: time, time_minutes: 20}\n"
    "          targets: {rpe: {min: 2, max: 3}}\n"
)
ANCHORS = {"threshold_speed": 4.0}


def _snapshot() -> AnchorSnapshot:
    return AnchorSnapshot.from_values(dict(ANCHORS), read_on=CLOCK.date(), build="test")


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user(SUBJECT)
    # The week is written under the old reading (a range's top), as production's plan was.
    monkeypatch.setattr(estimator, "authored_rpe", lambda low, high: high if high is not None else low)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="thu", minutes=20, workout_type="easy", sid="s_repred0001",
                              structure_yaml=EASY),
            endurance_session(sport="run", day="sat", minutes=20, workout_type="easy", sid="s_repred0002",
                              structure_yaml=EASY),
        ]), base_revision="new", reason="the athlete asked for next week")
    monkeypatch.undo()
    return aid


def _revisions(aid, sid: str) -> list[PlanRevision]:
    with use_athlete(aid), open_session() as s:
        rows = s.execute(select(PlanRevision).where(PlanRevision.entity_id == sid).order_by(PlanRevision.revision))
        out = rows.scalars().all()
        s.expunge_all()
        return out


def _run(aid, *, dry_run: bool, done: frozenset[str] = frozenset(), day: dt.datetime = CLOCK):
    with time_machine.travel(day, tick=False), use_athlete(aid):
        return repredict_sessions(
            get_engine(), reason="test: rules changed", dry_run=dry_run,
            read_anchors=_snapshot, read_executed=lambda _s, ids: {sid for sid in ids if sid in done},
        )


def test_the_old_reading_issued_tempo(athlete):
    (first,) = _revisions(athlete, "s_repred0001")
    assert first.prediction["analysis"]["computed_class"] == "tempo"


def test_a_dry_run_lists_the_change_and_writes_nothing(athlete):
    result = _run(athlete, dry_run=True)
    assert [(o.session_id, o.class_before, o.class_after) for o in result.sessions] == [
        ("s_repred0001", "tempo", "endurance"), ("s_repred0002", "tempo", "endurance"),
    ]
    assert result.write_id is None and len(_revisions(athlete, "s_repred0001")) == 1


def test_a_repredict_cuts_one_system_revision_with_the_content_unchanged(athlete):
    result = _run(athlete, dry_run=False, done=frozenset({"s_repred0002"}))
    assert [o.session_id for o in result.sessions] == ["s_repred0001"] and result.done == 1
    first, second = _revisions(athlete, "s_repred0001")
    assert second.author == REPREDICT_AUTHOR and second.write_id == result.write_id
    assert second.content == first.content
    assert second.prediction["analysis"]["computed_class"] == "endurance"
    assert first.prediction["analysis"]["computed_class"] == "tempo"  # the old record is never edited
    with use_athlete(athlete), open_session() as s:
        assert get_plan_session(s, "s_repred0001").revision == second.revision
    # A done session keeps the record it is scored against.
    assert len(_revisions(athlete, "s_repred0002")) == 1
    # Run again: nothing left to re-issue.
    again = _run(athlete, dry_run=False, done=frozenset({"s_repred0002"}))
    assert again.sessions == [] and again.unchanged == 1 and again.write_id is None


def test_a_past_session_is_not_a_candidate(athlete):
    saturday_after = dt.datetime(2026, 10, 4, 12, 0, tzinfo=UTC)  # both sessions are before this Sunday
    result = _run(athlete, dry_run=False, day=saturday_after)
    assert result.sessions == [] and result.unchanged == 0


def test_a_moved_anchor_alone_issues_nothing(athlete):
    """D1: once the record reads what today's rules decide, a new threshold (which moves the load and
    every pace) re-issues nothing."""
    _run(athlete, dry_run=False)
    faster = AnchorSnapshot.from_values({"threshold_speed": 4.6}, read_on=CLOCK.date(), build="test")
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete):
        result = repredict_sessions(get_engine(), reason="test: anchors moved", dry_run=False,
                                    read_anchors=lambda: faster, read_executed=lambda _s, ids: set())
    assert result.sessions == [] and result.unchanged == 2


def test_a_prediction_that_fails_now_never_replaces_a_record(athlete, monkeypatch):
    from traen.analytics.prediction import record as R

    monkeypatch.setattr(R, "predict", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    result = _run(athlete, dry_run=False)
    assert result.sessions == [] and result.failed == 2
    assert len(_revisions(athlete, "s_repred0001")) == 1


def test_one_athletes_integrity_error_is_its_own_error_and_the_others_still_run(monkeypatch):
    """`traen db repredict --all-athletes` records one athlete's failure and goes on. A write's
    integrity error other than the create race now surfaces as itself (not PlanWriteConflict), and
    it must still be that athlete's error, not the end of the loop."""
    import json

    import psycopg
    from sqlalchemy.exc import IntegrityError
    from typer.testing import CliRunner

    from traen.cli import app
    from traen.coach import write as coach_write
    from traen.coach.write import RepredictResult
    from traen.db.context import current_athlete_id

    first, second = provision_user("repredict-a@example.com"), provision_user("repredict-b@example.com")

    def repredict(engine, **kwargs):
        if current_athlete_id() == first:
            raise IntegrityError("INSERT ...", {}, psycopg.errors.ForeignKeyViolation("a row it refused"))
        return RepredictResult(sessions=[], unchanged=0, done=0, dry_run=kwargs["dry_run"])

    monkeypatch.setattr(coach_write, "repredict_sessions", repredict)
    answer = CliRunner().invoke(app, ["db", "repredict", "--all-athletes"])
    assert answer.exit_code == 3, answer.output
    out = json.loads(answer.stdout)
    assert out[str(first)] == {"error": "IntegrityError"}
    assert "error" not in out[str(second)]


def test_one_athletes_lock_wait_running_out_is_its_own_busy_error(athlete, monkeypatch):
    """`traen db repredict --all-athletes` while another connection holds the first athlete's week:
    that athlete's write waits no longer than the plan writes' bound (``db.scoped.LOCK_WAIT``), and
    the wait running out (SQLSTATE 55P03) is that athlete's error, by type and SQLSTATE alone, not
    the end of the loop: the next athlete still runs and the report is printed."""
    import json

    from typer.testing import CliRunner

    from traen.analytics import zones_view
    from traen.cli import app
    from traen.db import scoped
    from traen.db.scoped import lock_week

    second = provision_user("repredict-busy-b@example.com")
    monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
    monkeypatch.setattr(zones_view, "anchor_reader", lambda engine, build: _snapshot)
    with use_athlete(athlete), open_session() as holder:
        assert lock_week(holder, WEEK) is not None
        with time_machine.travel(CLOCK, tick=False):
            answer = CliRunner().invoke(app, ["db", "repredict", "--all-athletes"])
    assert answer.exit_code == 3, answer.output
    out = json.loads(answer.stdout)
    assert out[str(athlete)] == {"error": "LockNotAvailable", "sqlstate": "55P03"}
    assert "error" not in out[str(second)]
    assert len(_revisions(athlete, "s_repred0001")) == 1


# ── WORKLOG D255: what the RPE rules of 2026-12-10 move, and what the dry run says of it ──────────


def _segment(name: str, minutes: float, rpe: tuple[int, int], *, indent: str = "        ") -> str:
    return (
        f"{indent}- type: segment\n"
        f"{indent}  intent: work\n"
        f"{indent}  name: {name}\n"
        f"{indent}  prescription: {{mode: time, time_minutes: {minutes}}}\n"
        f"{indent}  targets: {{rpe: {{min: {rpe[0]}, max: {rpe[1]}}}}}\n"
    )


def _reps(count: int, minutes: float, rpe: int) -> str:
    return (
        "        - type: repeat\n"
        "          name: reps\n"
        f"          repeat: {{count: {count}}}\n"
        "          children:\n"
        + _segment("rep", minutes, (rpe, rpe), indent="            ")
        + "            - type: segment\n"
        "              intent: recovery\n"
        "              name: jog\n"
        "              prescription: {mode: time, time_minutes: 2}\n"
    )


def _written_under(monkeypatch, sid: str, structure: str, minutes: int, **old_rules) -> str:
    """One easy run on Thursday of ``WEEK``, written with ``old_rules`` (module attribute -> value) in
    force, as production's plan was before D255."""
    aid = provision_user(SUBJECT)
    for target, value in old_rules.items():
        monkeypatch.setattr(target, value)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="thu", minutes=minutes, workout_type="easy", sid=sid,
                              structure_yaml=structure),
        ]), base_revision="new", reason="the athlete asked for next week")
    monkeypatch.undo()
    return aid


def test_a_dry_run_names_the_effective_intensity_a_rule_raised(monkeypatch):
    """6 x 4 min at RPE 10 under an easy label read easy before D255 and reads hard by its authored
    rating now: the dry run lists it with its effective intensity before and after."""
    aid = _written_under(
        monkeypatch, "s_repred0011", _segment("warm-up", 15, (2, 3)) + _reps(6, 4, 10), 51,
        **{"traen.analytics.prescription.analysis.HARD_AUTHORED_RPE": 11.0},
    )
    (outcome,) = _run(aid, dry_run=True).sessions
    assert (outcome.session_id, outcome.intensity_before, outcome.intensity_after) == ("s_repred0011", "easy", "hard")


def test_a_rule_that_moves_only_the_load_is_re_issued(monkeypatch):
    """Two 3-min bouts at RPE 6 inside an easy hour read VO2max before D255(b) and threshold now: the
    class and the effective intensity stay, the planned load falls, and the dry run lists it."""
    aid = _written_under(
        monkeypatch, "s_repred0012", _segment("easy", 60, (2, 3)) + _reps(2, 3, 6), 70,
        **{"traen.rpe.VO2MAX_ABOVE_RPE": 5.9},
    )
    (outcome,) = _run(aid, dry_run=True).sessions
    assert outcome.class_before == outcome.class_after and outcome.intensity_before == outcome.intensity_after
    assert outcome.load_after < outcome.load_before
