"""``put_sessions`` answers with the training dose first (review items 1 and 1b, WORKLOG D198, D201).

Driven through the handler ``/mcp`` runs, so the answer is the JSON the athlete's Claude reads:
``dose`` comes first, for every ISO week the call named a session in (at most four, the rest named
on one line), also when the write changed nothing; it opens with what the write changed, the store
before the write against the store after it, on one read of everything else, so an activity that
syncs while the write runs is not the write's; a dose read that raises leaves the write standing and
answers one line. Invented data only.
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
    # What this write changed first, then the state with the goal and phase first in it, then the weeks.
    assert list(out["dose"]) == ["changed", "state", "weeks"]
    assert list(out["dose"]["state"])[:2] == ["goal", "phase"]
    assert out["dose"]["changed"] == [
        "2026-W43 run: planned 45 → 140 min (+95) · sessions 1 → 2 · longest 45 → 95 min · low 45 → 140 min",
        "2026-W43 run spike: 44 % under the 30d longest, projected → 19 % over the 30d longest, projected, "
        "by minutes",
        "2026-W43: planned rest days 5 → 4",
        dose.LATER_WEEKS,
    ]
    state, (week,) = out["dose"]["state"], out["dose"]["weeks"]
    assert "more" not in out["dose"]
    assert week["iso_week"] == NEXT
    assert week["week"] == ("i_doseweek0001 step · 2-3 h · planned 3.6 h · baseline projected: 4 of its 28d planned "
                            "· load at low confidence: 3 of 3 sessions (anchor_unusable 3)")
    # Each day as planned; nothing is planned this week, so the run of training days starts on Tuesday (D223).
    assert week["days"] == [
        "planned rest days 4 · training days in a row (done to yesterday, then planned): 1",
        "Mon 2026-10-19 rest", "Tue 2026-10-20 run 45 easy = 45 min, load 37", "Wed 2026-10-21 rest",
        "Thu 2026-10-22 bike 75 quality = 75, load 101", "Fri 2026-10-23 rest", "Sat 2026-10-24 rest",
        "Sun 2026-10-25 run 95 easy = 95, load 78"]
    run, bike = _rows(week["sports"])["run"], _rows(week["sports"])["bike"]
    assert (run["sessions"], run["planned_min"], run["longest_planned_min"]) == ("2", "140", "95")
    assert run["longest_30d_min"] == "80 projected; 80 done 2026-10-04"
    assert bike["prev_week_min"] == "60 done+planned"
    # By minutes and by distance (WORKLOG D229): no lap is on record, so the long run has no estimate, and why;
    # the flag then compares minutes on either basis, and they come first.
    assert week["run_spike"] == ("by minutes: 19 % over the 30d longest, projected; "
                                 "by distance: no estimate for the 2026-10-25 run (too few laps)")
    # The plan check's warning on the week, dated, last in the week (WORKLOG D231).
    assert list(week)[-1] == "audit_flags" and week["audit_flags"] == "LONG_RUN_SPIKE 2026-10-25"
    # No anchor is on record: each is named, unsupported (WORKLOG D230); the run calibration is the brief's alone.
    assert state["anchors"] == ("threshold_pace unsupported, lthr_run unsupported, ftp unsupported, lthr_bike "
                                "unsupported, css unsupported")
    assert "calibration" not in state
    assert week["hard"].startswith("none · quality, not hard: bike 2026-10-22")
    assert state["deviations_28d"] == "1 review: illness 0 · injury 0 · fatigue 1 · life 0 · choice 0 · plan_changed 0"
    # The latest readings as values (D232): no illness or wellness on record; the ride's watch rating, unlinked.
    # No easy runs' HR at pace: a write cannot move it, so its answer does not read it (D235).
    assert state["latest"] == ("no illness in 28d · HRV, resting HR and sleep none in 28d · RPE/feel "
                               "(feel 1 very weak, 5 very strong) 5/- bike 60 min 2026-10-13 · check-in answer "
                               "2026-10-12")
    assert state["goal"] == "i_dosegoal0001 A 2026-12-06 Autumn 10k (7w 4d)"
    assert state["phase"] == "i_dosephase001 Base, to 2026-11-22"
    # The time in zone done sits after the 28 days done against planned (WORKLOG D224), the anchors after it
    # (D230): the run and the ride carry no zone minutes.
    assert list(state) == ["goal", "phase", "absorbed_28d", "time_in_zone_28d", "anchors", "deviations_28d", "latest"]
    # The domains head it, for its minutes and the week's planned_time_in_zone, which names what it counts (D274).
    assert state["time_in_zone_28d"] == (
        "low Z1-2, mid Z3-4 (swim Tempo-Threshold), high Z5+; one basis per activity; HR lags short reps, drifts up "
        "on long work: run 80 min unzoned; bike 60 min unzoned")
    assert "planned_time_in_zone" in week and "intensity" not in week and "planned_intensity" not in week
    absorbed = _rows(state["absorbed_28d"])
    assert (absorbed["run"]["unplanned_min"], absorbed["bike"]["unplanned_min"]) == ("80", "60")
    assert len(pushes) == 1


def test_an_unchanged_write_answers_with_the_dose_and_cuts_nothing(pushes):
    item = _tool("plan_session", {"session_id": EASY})
    out = _put([item])
    assert list(out)[0] == "dose" and out["changed"] is False and "write_id" not in out
    assert out["dose"]["changed"] == [dose.CHANGED_NOTHING]
    assert dose.CHANGED_NOTHING == "nothing: every session matched the store"
    assert [s["status"] for s in out["sessions"]] == ["unchanged"]
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == [NEXT]
    assert pushes == []


def test_a_move_answers_the_week_it_left_and_the_week_it_reached(pushes):
    item = _tool("plan_session", {"session_id": EASY})
    moved = yaml.safe_load(item["session_yaml"])
    moved["day"] = "2026-10-27"
    out = _put([{"session_yaml": yaml.safe_dump(moved, sort_keys=False), "base_revision": item["base_revision"]}])
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == [NEXT, "2026-W44"]
    # The move counts in both weeks: the run leaves one and reaches the other.
    assert [line.split(":")[0] for line in out["dose"]["changed"]] == [
        "2026-W43 run", "2026-W43 run spike", "2026-W43", "2026-W44 run", "2026-W44 run spike", "2026-W44",
        "later weeks"]
    left, left_spike, _, reached, reached_spike, _, _ = out["dose"]["changed"]
    assert left.startswith("2026-W43 run: planned 45 → 0 min (-45) · sessions 1 → 0")
    assert left_spike == "2026-W43 run spike: 44 % under the 30d longest, projected → no run planned, by minutes"
    assert reached.startswith("2026-W44 run: planned 0 → 45 min (+45) · sessions 0 → 1")
    assert reached_spike == "2026-W44 run spike: no run planned → 44 % under the 30d longest, projected, by minutes"
    removed = _put(remove=[{"session_id": RIDE, "base_revision": _tool("plan_session", {"session_id": RIDE})[
        "base_revision"]}])
    assert [w["iso_week"] for w in removed["dose"]["weeks"]] == [NEXT]
    assert removed["dose"]["changed"][:2] == [
        "2026-W43 bike: planned 75 → 0 min (-75) · sessions 1 → 0 · longest 75 min → none · mid 75 → 0 min",
        "2026-W43: quality (not hard) removed bike 2026-10-22 sweet_spot · planned rest days 6 → 7 · training days "
        "in a row 1 → 0",
    ]


def test_an_edit_answers_its_week_and_sport_before_and_after(pushes):
    item = _tool("plan_session", {"session_id": EASY})
    out = _put([{"session_yaml": run_yaml("2026-10-20", sid=EASY, minutes=60), "base_revision": item["base_revision"]}])
    assert [s["status"] for s in out["sessions"]] == ["updated"]
    assert out["dose"]["changed"][0] == (
        "2026-W43 run: planned 45 → 60 min (+15) · sessions 1 → 1 · longest 45 → 60 min · low 45 → 60 min")
    # The table says the same 60 minutes, once: the line's planned figure is the table's planned_min.
    assert _rows(out["dose"]["weeks"][0]["sports"])["run"]["planned_min"] == "60"


def test_before_and_after_are_each_changed_session_as_the_write_read_and_stored_it(monkeypatch, pushes):
    """Before: an updated session as stored before the write, a removed one likewise, a created one
    None. After: the same ids as the write stored them, None for the removed one. An unchanged one is
    in neither."""
    seen: list[tuple[dict, dict]] = []
    read = dose.read_dose

    def recording(session, iso_weeks, *, today, before=None, after=None):
        seen.append((before, after))
        return read(session, iso_weeks, today=today, before=before, after=after)

    monkeypatch.setattr(dose, "read_dose", recording)
    item = _tool("plan_session", {"session_id": EASY})
    ride = _tool("plan_session", {"session_id": RIDE})
    out = _put([{"session_yaml": run_yaml("2026-10-20", sid=EASY, minutes=60), "base_revision": item["base_revision"]},
                _new("2026-10-24")], remove=[{"session_id": RIDE, "base_revision": ride["base_revision"]}])
    created = next(s["session_id"] for s in out["sessions"] if s["status"] == "created")
    ((before, after),) = seen
    assert set(before) == set(after) == {EASY, RIDE, created} and before[created] is None
    assert (before[EASY]["iso_week"], before[EASY]["day"]) == (NEXT, "tue")
    assert before[EASY]["prescription"]["general_info"]["estimated_duration_minutes"] == 45
    assert before[RIDE]["sport"] == "bike" and after[RIDE] is None
    assert after[EASY]["prescription"]["general_info"]["estimated_duration_minutes"] == 60
    assert (after[created]["iso_week"], after[created]["day"]) == (NEXT, "sat")
    # An unchanged re-send changes nothing, so nothing is before or after it.
    seen.clear()
    _put([_tool("plan_session", {"session_id": EASY})])
    assert seen == [({}, {})]


def test_a_second_writers_edit_between_the_commit_and_the_dose_read_is_not_the_writes(_athlete, monkeypatch,
                                                                                        pushes):
    """This write sets the easy run to 60 minutes; another writer sets it to 90 after the commit and
    before the dose is read. ``changed`` says what this write did, 45 → 60; the week as stored says 90."""
    announce = plan_tools._announce_sessions
    edited = yaml.safe_load(run_yaml("2026-10-20", sid=EASY, minutes=90))["prescription"]

    def second_writer(athlete_id, result, reason):
        announce(athlete_id, result, reason)
        with use_athlete(_athlete), open_session() as s:
            row = s.execute(select(PlanSession).where(PlanSession.id == EASY)).scalar_one()
            row.prescription, row.revision = edited, row.revision + 1

    monkeypatch.setattr(plan_tools, "_announce_sessions", second_writer)
    item = _tool("plan_session", {"session_id": EASY})
    out = _put([{"session_yaml": run_yaml("2026-10-20", sid=EASY, minutes=60), "base_revision": item["base_revision"]}])
    assert out["dose"]["changed"][0] == (
        "2026-W43 run: planned 45 → 60 min (+15) · sessions 1 → 1 · longest 45 → 60 min · low 45 → 60 min")
    assert _rows(out["dose"]["weeks"][0]["sports"])["run"]["planned_min"] == "90"


def test_an_activity_that_syncs_while_the_write_runs_is_not_the_writes(_athlete, monkeypatch, pushes):
    """A 120-minute run syncs after the write committed and before its dose is read: it moves next
    week's 30-day longest from 80 to 120 on both sides, so ``changed`` holds the ride the write changed
    and no run spike, while the week as stored shows the run."""
    announce = plan_tools._announce_sessions

    def sync_lands(athlete_id, result, reason):
        announce(athlete_id, result, reason)
        with use_athlete(_athlete), open_session() as s:
            add_activity(s, dt.datetime(2026, 10, 14, 7, tzinfo=dt.timezone.utc), minutes=120, key="dose-run-sync",
                         distance_km=20.0, load_score=100.0)

    monkeypatch.setattr(plan_tools, "_announce_sessions", sync_lands)
    ride = yaml.safe_load(_tool("plan_session", {"session_id": RIDE})["session_yaml"])
    ride["day"] = "2026-10-23"
    out = _put([{"session_yaml": yaml.safe_dump(ride, sort_keys=False),
                 "base_revision": _tool("plan_session", {"session_id": RIDE})["base_revision"]}])
    changed = out["dose"]["changed"]
    assert [line.split(":")[0] for line in changed] == ["2026-W43 bike", "2026-W43", "later weeks"]
    assert changed[1].startswith("2026-W43: quality (not hard) moved bike 2026-10-22 → 2026-10-23 sweet_spot")
    assert "run" not in " ".join(changed[:2]).replace("bike", "")
    run = _rows(out["dose"]["weeks"][0]["sports"])["run"]
    assert run["longest_30d_min"] == "120 projected; 120 done 2026-10-14"


def test_more_than_four_weeks_shows_the_first_four_and_names_the_rest(pushes):
    days = ["2026-10-20", "2026-10-27", "2026-11-03", "2026-11-10", "2026-11-17", "2026-12-01"]
    out = _put([_new(day, title=f"Run {i}") for i, day in enumerate(days)])
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == ["2026-W43", "2026-W44", "2026-W45", "2026-W46"]
    assert out["dose"]["more"] == (
        "2 more ISO weeks this write named, not shown here: 2026-W47, 2026-W49; plan_audit reads them")


def test_a_hard_session_moved_to_a_week_past_the_shown_four_reads_moved_and_names_the_week(pushes):
    """One write names five weeks: it moves a threshold run from the first to the fifth and adds a run to
    each week between. The first week's line says where the run went, never that it was removed, and
    the fifth week is named before what later weeks are measured against."""
    threshold = run_yaml("2026-10-21", title="Threshold", minutes=40, target="{percent: 105, of: threshold_pace}")
    threshold = threshold.replace("workout_type: easy", "workout_type: threshold")
    (made,) = _put([{"session_yaml": threshold, "base_revision": "new"}])["sessions"]
    item = _tool("plan_session", {"session_id": made["session_id"]})
    moved = yaml.safe_load(item["session_yaml"])
    moved["day"] = "2026-11-17"
    out = _put([{"session_yaml": yaml.safe_dump(moved, sort_keys=False), "base_revision": item["base_revision"]},
                *(_new(day, title=f"Run {i}") for i, day in enumerate(["2026-10-27", "2026-11-03", "2026-11-10"]))])
    assert [w["iso_week"] for w in out["dose"]["weeks"]] == ["2026-W43", "2026-W44", "2026-W45", "2026-W46"]
    assert out["dose"]["more"] == "1 more ISO week this write named, not shown here: 2026-W47; plan_audit reads them"
    changed = out["dose"]["changed"]
    assert not any("removed" in line for line in changed)
    (left,) = [line for line in changed if line.startswith("2026-W43: ")]
    assert left.startswith("2026-W43: hard moved run 2026-10-21 threshold to 2026-11-17, not shown · ")
    assert changed[-2:] == ["also changed, not shown: 2026-W47; plan_audit reads them", dose.LATER_WEEKS]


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
