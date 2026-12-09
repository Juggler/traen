"""``training_forecast(draft?)`` — the load projection without the season plan (the MCP
pivot, WP3b).

Driven through the handler ``/mcp`` runs. The projection runs from the athlete's today to
the last planned session, stored or drafted; a draft is laid over the stored sessions as
``put_sessions`` would leave them and nothing is written; blocks and races decorate
nothing; the standing commitments' expected load stays (D1, option B).
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.analytics.prescription.builders import seg, session_dict
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for
from traen.coach.commitments import put_commitment
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.commitments import StandingCommitment

SUBJECT = "github|forecast-dated"
#: Wednesday 2026-10-14 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)
TODAY = CLOCK.date()
RUN, RIDE, LONG = "s_forecast01", "s_forecast02", "s_forecast03"


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W43", [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance", sid=RIDE,
                              title="Endurance ride"),
        ]))
        seed_week(week_yaml("2026-W44", [
            endurance_session(sport="run", day="sat", minutes=90, workout_type="long", sid=LONG, title="Long run"),
        ]))


def _forecast(**args) -> dict:
    return mcp_call(SUBJECT, "training_forecast", args, clock=CLOCK)


def _week(payload: dict, iso: str) -> dict:
    return next(w for w in payload["weeks"] if w["iso_week"] == iso)


def test_the_published_definition_is_a_draft_within_its_budget():
    schema = schema_for(tools.training_forecast)
    assert set(schema["properties"]) == {"draft"}
    description = description_for(tools.training_forecast)
    assert len(description) <= 400
    assert len(schema["properties"]["draft"]["description"]) <= 100
    assert len(description) + len(json.dumps(schema, ensure_ascii=False)) <= 1_000
    for gone in ("put_week", "week_yaml", "macro", "anchor_date"):
        assert gone not in description


def test_it_needs_no_season_plan_and_runs_from_today_to_the_last_planned_session():
    payload = _forecast()
    assert payload["seed"]["anchor_date"] == TODAY.isoformat()
    assert [w["iso_week"] for w in payload["weeks"]] == ["2026-W42", "2026-W43", "2026-W44"]
    assert payload["coverage"] == "projected 2026-W42 - 2026-W44, to 2026-10-31"
    for week in payload["weeks"]:
        assert "block" not in week and "block_focus" not in week
        assert "flag_codes" not in week  # numbers, never a flag (D4's principle)
        assert not {key for key in week if "ramp" in key or "acwr" in key}  # no ratio (WORKLOG D227)
    assert "flags" not in payload
    assert "days" not in payload  # the dashboard's daily points are in no published output
    assert _week(payload, "2026-W42")["planned_tss"] == 0.0
    assert _week(payload, "2026-W43")["session_tss"] > 0 and _week(payload, "2026-W44")["session_tss"] > 0


def test_a_draft_is_projected_as_put_sessions_would_leave_it_and_nothing_is_written():
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        before = {r.id: (r.iso_week, r.day, r.revision) for r in s.execute(select(PlanSession)).scalars()}
    later = session_dict("run", "easy", seg(min_=60, pct=70), sid="s_forecast04", day="2026-11-04", title="Later")
    longer = _forecast(draft={"items": [json.dumps(later)]})
    assert [w["iso_week"] for w in longer["weeks"]][-1] == "2026-W45"
    assert longer["coverage"].endswith("to 2026-11-04")
    shorter = _forecast(draft={"remove": [LONG]})
    assert [w["iso_week"] for w in shorter["weeks"]] == ["2026-W42", "2026-W43"]
    assert shorter["coverage"].endswith("to 2026-10-22")  # the ride, now the last session
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        after = {r.id: (r.iso_week, r.day, r.revision) for r in s.execute(select(PlanSession)).scalars()}
    assert after == before


def test_a_draft_that_cannot_be_laid_over_the_plan_is_refused():
    with pytest.raises(ToolError, match="not on record"):
        _forecast(draft={"remove": ["s_nosuchxxxx"]})


def test_with_nothing_planned_ahead_there_is_nothing_to_project():
    payload = _forecast(draft={"remove": [RUN, RIDE, LONG]})
    assert payload["weeks"] == []
    assert payload["coverage"] == "nothing planned after 2026-10-14"


def test_the_commute_load_stays_beside_the_sessions():
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "id": "c_00000000aa", "label": "Bike commute", "sport": "bike", "active_from": "2026-01-01",
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
            "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "estimated_load": 17.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
        }), today=TODAY)
    payload = _forecast()
    # W42: Thursday and Friday after today; W43: all five weekdays; W44: to Saturday.
    assert _week(payload, "2026-W42")["commitment_tss"] == pytest.approx(2 * 2 * 17.0)
    w43 = _week(payload, "2026-W43")
    assert w43["commitment_tss"] == pytest.approx(5 * 2 * 17.0)
    assert w43["planned_tss"] == pytest.approx(w43["session_tss"] + w43["commitment_tss"])


# ── per sport (WORKLOG D227, E-S213) ─────────────────────────────────────────


def _history() -> None:
    """Sixty days of runs, rides every other day and a weekly strength routine, to yesterday."""
    from tests.traen.activity_fixtures import add_activity
    from traen.enums import SportType

    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        for i in range(1, 61):
            noon = dt.datetime.combine(TODAY - dt.timedelta(days=i), dt.time(12), tzinfo=dt.timezone.utc)
            add_activity(s, noon, minutes=50, key=f"hist-run-{i}", load_score=45.0 + i % 7)
            if i % 2:
                add_activity(s, noon, sport=SportType.BIKE, minutes=90, key=f"hist-ride-{i}", load_score=70.0)
            if i % 7 == 3:
                add_activity(s, noon, sport=SportType.STRENGTH, minutes=30, key=f"hist-gym-{i}", load_score=20.0)


def test_each_sport_starts_from_its_row_of_the_fitness_table_on_the_anchor_date(monkeypatch):
    """The seeds ``build_forecast`` hands the projection are the ``fitness`` table's per-sport
    columns on today, unrounded: one rule (``sport_seed_states``), read where
    ``query_training_data`` reads it."""
    from traen.coach import forecast_read

    _history()
    seen: dict = {}
    real = forecast_read.assemble_forecast

    def spied(**kwargs):
        seen.update(kwargs["sport_seeds"])
        return real(**kwargs)

    monkeypatch.setattr(forecast_read, "assemble_forecast", spied)
    _forecast()
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        answer = tools.query_training_data(f"SELECT * FROM fitness WHERE date = '{TODAY.isoformat()}'", 1)
    fitness = dict(zip(answer["columns"], answer["rows"][0], strict=True))
    assert set(seen) == {"run", "bike", "swim", "strength", "other"}
    for sport, (ctl, atl) in seen.items():
        assert (round(ctl, 1), round(atl, 1)) == (fitness[f"{sport}_ctl"] or 0.0, fitness[f"{sport}_atl"] or 0.0), sport
    assert seen["run"][0] > 0 and seen["bike"][0] > 0 and seen["strength"][0] > 0 and seen["swim"] == (0.0, 0.0)


def test_the_answer_has_a_sports_table_whose_rows_sum_to_each_week():
    from traen.analytics.forecast.models import SPORT_COLUMNS

    _history()
    payload = _forecast()
    header, *lines = payload["sports"].splitlines()
    assert header.split("\t") == SPORT_COLUMNS
    assert "strength includes rehab" in payload["labels"]["sports"]
    rows = [dict(zip(SPORT_COLUMNS, line.split("\t"), strict=True)) for line in lines]
    assert {row["sport"] for row in rows} == {"run", "bike", "strength"}  # no swim: no history, none planned
    for week in payload["weeks"]:
        mine = [row for row in rows if row["iso_week"] == week["iso_week"]]
        for field, total in (("planned_tss", "planned_tss"), ("end_ctl", "end_ctl"), ("end_tsb", "end_tsb")):
            assert sum(float(row[field]) for row in mine) == pytest.approx(week[total], abs=0.1 * len(mine)), field
    w44_run = next(row for row in rows if row["iso_week"] == "2026-W44" and row["sport"] == "run")
    by_basis = json.loads(w44_run["planned_by_basis"])  # the long run's load by what it stands on
    assert float(w44_run["planned_tss"]) > 0 and sum(by_basis.values()) == pytest.approx(float(w44_run["planned_tss"]))


def test_in_the_week_under_way_each_sports_planned_load_is_what_is_still_to_come():
    """The anchor's week is part-lived: its row and each sport's hold only what is still to come
    (BH-26), the week's executed load beside its own row, and the sports label says so."""
    from traen.analytics.forecast.models import SPORT_COLUMNS

    _history()
    payload = _forecast()
    week = _week(payload, "2026-W42")
    assert week["executed_tss"] > 0 and week["planned_tss"] == 0.0
    rows = [dict(zip(SPORT_COLUMNS, line.split("\t"), strict=True)) for line in payload["sports"].splitlines()[1:]]
    assert {float(row["planned_tss"]) for row in rows if row["iso_week"] == "2026-W42"} == {0.0}
    assert "in the week under way, only what is still to come" in payload["labels"]["sports"]


def test_without_history_or_plan_a_sport_has_no_row():
    payload = _forecast()
    sports = {line.split("\t")[1] for line in payload["sports"].splitlines()[1:]}
    assert sports == {"run", "bike"}  # what is planned; nothing recorded
