"""``put_sessions`` answers with the training dose first (review item 1, WORKLOG D198).

Driven through the handler ``/mcp`` runs, so the answer is the JSON the athlete's Claude reads:
``dose`` comes first, for every ISO week the call named a session in (at most four, the rest named
on one line), also when the write changed nothing; a dose read that raises leaves the write
standing and answers one line. Invented data only.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine
import yaml
from sqlalchemy import select
from structlog.testing import capture_logs

from tests.traen.activity_fixtures import add_activity
from tests.traen.app.plan_tool_calls import run_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from traen.app.tools import plan as plan_tools
from traen.coach import dose
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions.store import create_check_in, record_check_in_answer

SUBJECT = "github|put-sessions-dose"
#: Wednesday 2026-10-14 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)
TODAY = CLOCK.date()
NEXT = "2026-W43"  # Monday 2026-10-19
EASY, RIDE = "s_dosetool01", "s_dosetool02"
#: A made-up marker that must never reach the answer.
SECRET = "Quokka-Zebra-0420"


@pytest.fixture(autouse=True)
def _athlete():
    """Next week holds an easy run and a sweet-spot ride; a long run was done 10 days ago, a ride with
    the watch's RPE yesterday; a goal, a phase, a review and next week's item are on record, and a
    check-in was answered on Monday."""
    aid = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(NEXT, [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=EASY, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=75, workout_type="sweet_spot", sid=RIDE,
                              title="Sweet spot", percent=90.0),
        ]))
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime(2026, 10, 4, 7, tzinfo=dt.timezone.utc), minutes=80, key="dose-run-1",
                     distance_km=14.0, load_score=70.0)
        add_activity(s, dt.datetime(2026, 10, 13, 17, tzinfo=dt.timezone.utc), minutes=60, key="dose-ride-1",
                     load_score=55.0, workout_rpe=50, sport=SportType.BIKE)
        seed_item(s, "i_dosegoal0001", {"kind": "goal", "status": "planned", "title": "Autumn 10k", "on": "2026-12-06",
                                        "priority": "A", "target": "made-up", "role": "made-up"})
        seed_item(s, "i_dosephase001", {"kind": "phase", "status": "set", "title": "Base", "starts_on": "2026-09-28",
                                        "ends_on": "2026-11-22", "purpose": "made-up", "rhythm": "made-up",
                                        "method": {"run": "made-up"}})
        seed_item(s, "i_dosereview01", {"kind": "review", "status": "written", "about": "2026-W41", "on": "2026-10-12",
                                        "what_happened": "made-up", "deviations": [
                                            {"cause": "fatigue", "note": "made-up"}]})
        seed_item(s, "i_doseweek0001", {"kind": "week", "status": "set", "week": NEXT, "role": "step",
                                        "hours": {"min": 2, "max": 3}, "intent": "made-up"})
        question, _ = create_check_in(s, prompt="Legs today, 0-10?", kind="scale_0_10", active_from="2026-10-01",
                                      active_to="2026-10-31", why=None, source="agent", today=TODAY)
        record_check_in_answer(s, question.id, "6", "2026-10-12", source="agent", today=TODAY)
    return aid


@pytest.fixture
def pushes(monkeypatch) -> list[tuple]:
    sent: list[tuple] = []
    monkeypatch.setattr(plan_tools, "notify_later", lambda *args, **kwargs: sent.append(args))
    return sent


def _tool(name: str, args: dict):
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _put(items=(), remove=(), reason: str = "made-up reason") -> dict:
    args: dict = {"reason": reason}
    if items:
        args["items"] = list(items)
    if remove:
        args["remove"] = list(remove)
    return _tool("put_sessions", args)


def _new(day: str, title: str = "Tempo", minutes: float = 50) -> dict:
    return {"session_yaml": run_yaml(day, title=title, minutes=minutes), "base_revision": "new"}


def _rows(table: str) -> dict[str, dict[str, str]]:
    head, *lines = table.split("\n")
    columns = head.split("\t")
    return {cells[0]: dict(zip(columns, cells, strict=True)) for cells in (line.split("\t") for line in lines)}


def test_the_answer_opens_with_the_dose_of_the_week_it_wrote(pushes):
    out = _put([_new("2026-10-25", title="Long run", minutes=95)])
    assert list(out) == ["dose", "sessions", "changed", "write_id"]
    state, (week,) = out["dose"]["state"], out["dose"]["weeks"]
    assert "more" not in out["dose"]
    assert week["iso_week"] == NEXT
    assert week["week"] == "i_doseweek0001 step · 2-3 h · planned 3.6 h"
    assert week["baseline"] == "projected, 4 of 28 days planned"
    run, bike = _rows(week["sports"])["run"], _rows(week["sports"])["bike"]
    assert (run["sessions"], run["planned_min"], run["longest_planned_min"]) == ("2", "140", "95")
    assert run["longest_30d_min"] == "80 projected; 80 done 2026-10-04"
    assert bike["prev_week_min"] == "60 done+planned"
    assert week["run_spike"] == "19 % over the 30-day longest (80 projected; 80 done 2026-10-04), by minutes"
    assert week["hard"].startswith("none · quality, not hard: bike 2026-10-22")
    assert state["deviations_28d"] == "1 review: illness 0 · injury 0 · fatigue 1 · life 0 · choice 0 · plan_changed 0"
    assert state["latest"] == "session RPE 2026-10-13 · check-in answer 2026-10-12"
    assert state["goal"] == "i_dosegoal0001 A 2026-12-06 Autumn 10k (7 weeks 4 days)"
    assert state["phase"] == "i_dosephase001 Base, to 2026-11-22"
    absorbed = _rows(state["absorbed_28d"])
    assert (absorbed["run"]["unplanned_min"], absorbed["bike"]["unplanned_min"]) == ("80", "60")
    assert len(pushes) == 1


def test_an_unchanged_write_answers_with_the_dose_and_cuts_nothing(pushes):
    item = _tool("plan_session", {"session_id": EASY})
    out = _put([item])
    assert list(out)[0] == "dose" and out["changed"] is False and "write_id" not in out
    assert [s["status"] for s in out["sessions"]] == ["unchanged"]
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == [NEXT]
    assert pushes == []


def test_a_move_answers_the_week_it_left_and_the_week_it_reached(pushes):
    item = _tool("plan_session", {"session_id": EASY})
    moved = yaml.safe_load(item["session_yaml"])
    moved["day"] = "2026-10-27"
    out = _put([{"session_yaml": yaml.safe_dump(moved, sort_keys=False), "base_revision": item["base_revision"]}])
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == [NEXT, "2026-W44"]
    removed = _put(remove=[{"session_id": RIDE, "base_revision": _tool("plan_session", {"session_id": RIDE})[
        "base_revision"]}])
    assert [w["iso_week"] for w in removed["dose"]["weeks"]] == [NEXT]


def test_more_than_four_weeks_shows_the_first_four_and_names_the_rest(pushes):
    days = ["2026-10-20", "2026-10-27", "2026-11-03", "2026-11-10", "2026-11-17", "2026-12-01"]
    out = _put([_new(day, title=f"Run {i}") for i, day in enumerate(days)])
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == ["2026-W43", "2026-W44", "2026-W45", "2026-W46"]
    assert out["dose"]["more"] == (
        "2 more ISO weeks this write named, not shown here: 2026-W47, 2026-W49; plan_audit reads them")


@pytest.mark.parametrize("message", [f"{SECRET} at postgresql://user:pw@db/traen", f"input_value='{SECRET}'"])
def test_a_dose_read_that_raises_leaves_the_write_standing_with_one_line(monkeypatch, pushes, message):
    """The log names the error's type alone: a validation error's text can quote a stored title."""
    def broken(*args, **kwargs):
        raise RuntimeError(message)

    monkeypatch.setattr(dose, "read_dose", broken)
    with capture_logs() as logs:
        out = _put([_new("2026-10-24")])
    (failed,) = [e for e in logs if e["event"] == "put_sessions dose read failed"]
    assert failed["error_type"] == "RuntimeError" and "exc_info" not in failed
    assert SECRET not in repr(logs)
    assert list(out) == ["dose_unreadable", "sessions", "changed", "write_id"]
    assert out["dose_unreadable"] == dose.DOSE_UNREADABLE
    assert SECRET not in json.dumps(out) and "postgresql" not in json.dumps(out)
    (created,) = out["sessions"]
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        assert s.execute(select(PlanSession.id).where(PlanSession.id == created["session_id"])).scalar_one()
    assert len(pushes) == 1


def test_weeks_far_apart_are_read_in_runs_one_audit_can_hold():
    assert dose._spans(["2026-W43", "2026-W44", "2026-W46", "2026-W47", "2026-W52"]) == [
        ["2026-W43", "2026-W44", "2026-W46"], ["2026-W47"], ["2026-W52"]]


#: The evening of today's FTP test, done at 07:00: the ride is written after it.
EVENING = dt.datetime(2026, 10, 14, 19, 0, tzinfo=dt.timezone.utc)


def test_a_ride_for_tonight_is_dosed_as_it_is_stored_after_a_test_this_morning(_athlete, pushes):
    """A first FTP test at 07:00 sets 285 W; an HR-targeted ride is then written for tonight. The dose costs
    it on the set the write stores its prediction on, the one tonight's activity is scored on (E-S185): HR,
    with no FTP before today. On the FTP now, its load would be the power mapping's, another number."""
    from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.prediction.models import PredictionRecord
    from traen.analytics.zones_view import build_threshold_dict, resolver_inputs
    from traen.coach.draft import stored_session
    from traen.coach.write.revisions import latest_revision_prediction

    with use_athlete(_athlete), open_session() as s:
        protocol_activity(s, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
                          channel="power", main_value=300.0, started_at=dt.datetime(2026, 10, 14, 7, 0))
    ride = run_yaml("2026-10-14", title="HR ride", minutes=60, target="{percent: 80, of: lthr_bike}")
    ride = ride.replace("sport: run", "sport: bike").replace("workout_type: easy", "workout_type: endurance")
    out = mcp_call(SUBJECT, "put_sessions", {"items": [{"session_yaml": ride, "base_revision": "new"}],
                                             "reason": "made-up reason"}, clock=EVENING)
    (week,) = out["dose"]["weeks"]
    dosed = _rows(week["sports"])["bike"]["planned_load"]
    (written,) = out["sessions"]
    with time_machine.travel(EVENING, tick=False), use_athlete(_athlete), open_session() as s:
        assert build_threshold_dict(s)["ftp"] == 285.0
        record = PredictionRecord.model_validate(latest_revision_prediction(s, written["session_id"]))
        session = stored_session(
            s.execute(select(PlanSession).where(PlanSession.id == written["session_id"])).scalar_one())
        now = estimate_session_tss(session, *resolver_inputs(s)).tss
    assert record.inputs.instrument == "hr" and "ftp" not in record.inputs.anchors
    assert dosed.split(" ")[0] == f"{record.load.tss:.0f}" != f"{now:.0f}"
