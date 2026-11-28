"""`get_load_history(sports=...)` (the ``training_load`` tool) — per-sport CTL/ATL/TSB/ACWR state.

The strategic doctrine reads per-sport ACWR as a descriptive load trajectory. With a
filter the table's rows are those sports' throughout: load and CTL/ATL/TSB/ACWR (M6),
so a run-only load never sits beside an all-sport CTL.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.traen.activity_fixtures import add_activity
from traen.analytics.load import get_load_history
from traen.db.session import open_session
from traen.enums import SportType


def _load(sports: list[str] | None) -> dict:
    """Four weeks of load as the ``training_load`` tool's core returns it."""
    with open_session() as session:
        return get_load_history(session, granularity="week", periods=4, sports=sports).agent_view()


def _seed():
    now = datetime.now(UTC)
    with open_session() as session:
        specs = [(SportType.RUN, 60, 50.0, 28), (SportType.BIKE, 120, 80.0, 14)]
        i = 0
        for sport, minutes, load, count_days in specs:
            for back in range(1, count_days + 1, 3):
                add_activity(session, now - timedelta(days=back), sport=sport, minutes=minutes,
                             key=f"ps_{sport.value}_{back}", provider="test", load_score=load)
                i += 1


def test_per_sport_state_with_sports_filter(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed()

    payload = _load(["run", "bike"])

    state = payload["per_sport_state"]
    run, bike = state["run"], state["bike"]
    assert run["ctl"] is not None and bike["ctl"] is not None
    assert run["ctl"] != bike["ctl"]  # different histories, different curves
    assert run["weekly_avg_minutes_28d"] > 0
    if run["ctl"]:
        assert abs(run["acwr"] - round(run["atl"] / run["ctl"], 2)) <= 0.011
    assert any("run, bike load only" in n for n in payload.get("notes", []))


def test_a_filtered_table_carries_that_sports_own_curve(tmp_path, monkeypatch):
    """M6: with one sport, the newest row's CTL/ATL/TSB/ACWR are that sport's state on the
    evidence date (its ``per_sport_state``), not the all-sport curve's."""
    monkeypatch.chdir(tmp_path)
    _seed()

    run_only = _load(["run"])
    everything = _load(None)
    newest_run, newest_all = run_only["rows"][0], everything["rows"][0]
    state = run_only["per_sport_state"]["run"]
    assert {k: newest_run[k] for k in ("ctl", "atl", "tsb", "acwr")} == {
        k: state[k] for k in ("ctl", "atl", "tsb", "acwr")
    }
    assert newest_run["ctl"] < newest_all["ctl"]  # the bike's load is out of it


def test_no_sports_filter_means_no_per_sport_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _seed()

    payload = _load(None)
    assert "per_sport_state" not in payload
