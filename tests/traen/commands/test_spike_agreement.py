"""The spike agreement (WORKLOG D229, E-S210): `traen db spike-agreement` reads, for each run planned and done
in a year, the spike by planned minutes (a), by estimated distance (b) and by recorded distance (c), and sets
(a) and (b) against (c), on every run and on each week's longest planned run, with the switch rule's pick, on a
read-only connection, writing nothing.

Made-up runs, each recorded with one lap at its own speed, every session first written on 2025-12-01 unless
said. Three unplanned runs open September: a slow 90-minute 12.0 km and two 50-minute 10.0 km runs, so the
window's longest by minutes is not its farthest:

- 2026-09-10 (W37 Thu), 80 min planned, 15.0 km run: (a) 80/90 quiet; (b) the laps' weighted median, 3.33 m/s,
  makes 16.0 km, 16.0/12.0 fires; (c) 15.0/12.0 fires.
- 2026-09-12 (W37 Sat, the week's longest), 100 min planned, 13.0 km run: (a) 100/90 fires (1.11); (b) median
  3.125 m/s, 18.75/15.0 fires; (c) 13.0/15.0 quiet.
- 2026-09-14, run on a treadmill with no distance: skipped. 2026-09-16, matched to a session no longer stored:
  skipped (its recording has no lap). 2026-01-10, no run in the 30 days before it: skipped. 2026-09-17, one
  session done as two recordings: a split run, not measured.
- 2026-09-20 (W38 Sun, the week's longest), 60 min planned, 12.0 km run: (a), (b) and (c) quiet; its window
  holds the treadmill run.
- 2026-09-24, a session first written an hour after its run started: skipped.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import func, select, update
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.spike_agreement import Agreement, Readings, SwitchRule, fires, spike_agreement, switch_basis
from traen.cli import app
from traen.db.coach_models import PlanRevision
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, ActivitySplit
from traen.db.session import open_session
from traen.enums import LoadBasis


def _run(s, day: dt.date, minutes: float, km: float | None, *, key: str, planned: str | None = None,
         lap: bool = True) -> None:
    row = add_activity(s, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), minutes=minutes, key=key,
                       distance_km=km, planned_session_id=planned, load_basis=LoadBasis.HR,
                       load_score=minutes * 0.9)
    if lap and km:
        s.add(ActivitySplit(activity_result_id=row.id, split_order=0, duration_seconds=minutes * 60,
                            distance_meters=km * 1000))
    s.flush()


def _written(s, ts: str, *sids: str) -> None:
    """Each session's revisions dated ``ts``: a seed writes them now, after the made-up runs."""
    query = update(PlanRevision).where(PlanRevision.entity_kind == "session")
    s.execute((query.where(PlanRevision.entity_id.in_(sids)) if sids else query).values(ts=ts))


def _seed() -> None:
    for iso, sessions in (("2026-W02", [("sat", 50, "s_spag000005")]),
                          ("2026-W37", [("thu", 80, "s_spag000001"), ("sat", 100, "s_spag000002")]),
                          ("2026-W38", [("mon", 45, "s_spag000003"), ("thu", 40, "s_spag000006"),
                                        ("sun", 60, "s_spag000007")]),
                          ("2026-W39", [("thu", 50, "s_spag000008")])):
        seed_week(week_yaml(iso, [endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy",
                                                    sid=sid) for day, minutes, sid in sessions]))
    with open_session() as s:
        _written(s, "2025-12-01T00:00:00+00:00")
        _written(s, "2026-09-24T08:00:00+00:00", "s_spag000008")
        _run(s, dt.date(2026, 9, 1), 90, 12.0, key="h1")
        _run(s, dt.date(2026, 9, 3), 50, 10.0, key="h2")
        _run(s, dt.date(2026, 9, 5), 50, 10.0, key="h3")
        _run(s, dt.date(2026, 9, 10), 80, 15.0, key="p1", planned="s_spag000001")
        _run(s, dt.date(2026, 9, 12), 100, 13.0, key="p2", planned="s_spag000002")
        _run(s, dt.date(2026, 9, 14), 45, None, key="p3", planned="s_spag000003")
        _run(s, dt.date(2026, 9, 16), 30, 5.0, key="p4", planned="s_spag000004", lap=False)
        _run(s, dt.date(2026, 9, 17), 25, 5.0, key="p6", planned="s_spag000006", lap=False)
        _run(s, dt.date(2026, 9, 17), 15, 3.0, key="p6-again", planned="s_spag000006", lap=False)
        _run(s, dt.date(2026, 1, 10), 50, 9.0, key="p5", planned="s_spag000005")
        _run(s, dt.date(2026, 9, 20), 60, 12.0, key="p7", planned="s_spag000007")
        _run(s, dt.date(2026, 9, 24), 50, 10.0, key="p8", planned="s_spag000008")


def test_the_edge_is_the_flag_s_and_unrounded():
    assert not fires(11.0, 10.0) and fires(11.001, 10.0)
    assert Agreement().add(True, False).add(False, False) == Agreement(n=2, agree=1, fire_quiet=1, quiet_quiet=1)


def test_each_reading_is_set_against_the_recorded_distance():
    with use_athlete(DEFAULT_ATHLETE_ID):
        _seed()
        with open_session() as s:
            measured = spike_agreement(s, year=2026)
    assert (measured.year, measured.threshold, measured.runs, measured.split_runs) == (2026, 1.1, 8, 1)
    assert measured.skipped == {"no stored session": 1, "first written after the run started": 1,
                                "no run in the 30 days before": 1, "no recorded distance": 1}
    every = measured.all_runs
    assert every.c_spikes == 1
    assert every.a_vs_c == Agreement(n=3, agree=1, fire_quiet=1, quiet_fire=1, quiet_quiet=1)
    assert every.b_vs_c == Agreement(n=3, agree=2, fire_fire=1, fire_quiet=1, quiet_quiet=1)
    assert every.a_vs_c_on_b == every.a_vs_c
    # The week's longest planned runs alone: 09-12 (W37) and 09-20 (W38).
    longest = measured.longest_runs
    assert (longest.c_spikes, longest.a_vs_c, longest.b_vs_c) == (
        0, Agreement(n=2, agree=1, fire_quiet=1, quiet_quiet=1), Agreement(n=2, agree=1, fire_quiet=1, quiet_quiet=1))
    # (b) agrees twice to (a)'s once on the same runs and misses none of (c)'s spikes: the rule picks distance.
    assert measured.rule == SwitchRule(b_agree=2, a_agree_on_b=1, b_missed=0, a_missed_on_b=1, basis="distance")
    assert (measured.no_estimate, measured.methods, measured.windows_without_distance) == ({}, {"all laps": 3}, 1)
    assert measured.merges.startswith("none: ")


@pytest.mark.parametrize(("b", "a", "basis"), [
    (Agreement(n=4, agree=3, quiet_fire=1), Agreement(n=4, agree=3, quiet_fire=1), "distance"),  # as often, ties go
    (Agreement(n=4, agree=2, quiet_fire=1), Agreement(n=4, agree=3, quiet_fire=1), "minutes"),  # agrees less
    (Agreement(n=4, agree=3, quiet_fire=1), Agreement(n=4, agree=3, quiet_fire=0), "minutes"),  # misses more
    (Agreement(), Agreement(), "minutes"),  # nothing estimated
])
def test_the_switch_rule_moves_to_distance_only_when_it_agrees_at_least_as_often_and_misses_no_more(b, a, basis):
    assert switch_basis(Readings(b_vs_c=b, a_vs_c_on_b=a)).basis == basis


def test_a_run_with_no_laps_to_read_has_no_estimate_and_its_minutes_still_count():
    with use_athlete(DEFAULT_ATHLETE_ID):
        seed_week(week_yaml("2025-W11", [endurance_session(sport="run", day="mon", minutes=70, workout_type="easy",
                                                           sid="s_spag000011")]))
        with open_session() as s:
            _written(s, "2025-01-01T00:00:00+00:00")
            _run(s, dt.date(2025, 3, 1), 60, 10.0, key="n1", lap=False)
            _run(s, dt.date(2025, 3, 10), 70, 12.0, key="n2", planned="s_spag000011", lap=False)
        with open_session() as s:
            measured = spike_agreement(s, year=2025)
    assert measured.all_runs.a_vs_c == Agreement(n=1, agree=1, fire_fire=1)
    assert (measured.all_runs.b_vs_c.n, measured.no_estimate) == (0, {"too few laps": 1})
    assert measured.rule.basis == "minutes"


def test_the_cli_prints_one_line_per_section_and_writes_nothing():
    from traen.db.tenancy import provision_user

    athlete = provision_user("spike-agreement@example.com")
    with use_athlete(athlete):
        _seed()
        with open_session() as s:
            stored = s.scalar(select(func.count()).select_from(ActivityResult))

    result = CliRunner().invoke(app, ["db", "spike-agreement", "--athlete", "spike-agreement@example.com",
                                      "--year", "2026"])
    assert result.exit_code == 0, result.output
    assert "spike-agreement@example.com" not in result.output
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert {line["athlete"] for line in lines} == {str(athlete)}
    by_section = {line["section"]: line["data"] for line in lines}
    assert list(by_section)[:6] == ["year", "threshold", "merges", "runs", "split_runs", "skipped"]
    assert by_section["all_runs"]["c_spikes"] == 1
    assert by_section["all_runs"]["a_vs_c"] == {"n": 3, "agree": 1, "fire_fire": 0, "fire_quiet": 1,
                                                "quiet_fire": 1, "quiet_quiet": 1}
    assert by_section["all_runs"]["b_vs_c"]["agree"] == 2
    assert by_section["rule"]["basis"] == "distance"

    with use_athlete(athlete), open_session() as s:
        assert s.scalar(select(func.count()).select_from(ActivityResult)) == stored


def test_an_unknown_subject_is_refused_without_echoing_it():
    result = CliRunner().invoke(app, ["db", "spike-agreement", "--athlete", "nobody@example.com"])
    assert result.exit_code == 3 and "nobody@example.com" not in result.output


def test_the_year_defaults_to_the_athlete_s_current_year():
    from traen.db.tenancy import provision_user
    from traen.timezone import athlete_today

    athlete = provision_user("spike-agreement-year@example.com")
    result = CliRunner().invoke(app, ["db", "spike-agreement", "--athlete", "spike-agreement-year@example.com"])
    assert result.exit_code == 0, result.output
    (year,) = [json.loads(line)["data"] for line in result.stdout.splitlines() if '"section":"year"' in line]
    with use_athlete(athlete):
        assert year == athlete_today().year
