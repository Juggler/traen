"""The spike agreement (WORKLOG D229, E-S210): `traen db spike-agreement` reads, for each run planned and done
in a year, the spike by planned minutes (a), by estimated distance (b) and by recorded distance (c), and sets
(a) and (b) against (c), on a read-only connection, writing nothing.

Made-up runs, each recorded with one lap at its own speed. Three unplanned runs open September: a slow
90-minute 12.0 km and two 50-minute 10.0 km runs, so the window's longest by minutes is not its farthest:

- 2026-09-10, 80 min planned, 15.0 km run: (a) 80/90 quiet; (b) the laps' weighted median, 3.33 m/s, makes
  16.0 km, 16.0/12.0 fires; (c) 15.0/12.0 fires.
- 2026-09-12, 100 min planned, 13.0 km run: (a) 100/90 fires (1.11); (b) median 3.125 m/s, 18.75/15.0 fires;
  (c) 13.0/15.0 quiet. A second, shorter recording of the 09-10 session is counted, not measured.
- 2026-09-14, run on a treadmill with no distance: skipped. 2026-09-16, matched to a session no longer stored:
  skipped (its recording has no lap). 2026-01-10, no run in the 30 days before it: skipped.
- 2026-09-20, 60 min planned, 12.0 km run: (a), (b) and (c) quiet; its window holds the treadmill run.
"""

from __future__ import annotations

import datetime as dt
import json

from sqlalchemy import func, select
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_seed import seed_week
from traen.analytics.spike_agreement import Agreement, fires, spike_agreement
from traen.cli import app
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


def _seed() -> None:
    for iso, sessions in (("2026-W02", [("sat", 50, "s_spag000005")]),
                          ("2026-W37", [("thu", 80, "s_spag000001"), ("sat", 100, "s_spag000002")]),
                          ("2026-W38", [("mon", 45, "s_spag000003"), ("sun", 60, "s_spag000007")])):
        seed_week(week_yaml(iso, [endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy",
                                                    sid=sid) for day, minutes, sid in sessions]))
    with open_session() as s:
        _run(s, dt.date(2026, 9, 1), 90, 12.0, key="h1")
        _run(s, dt.date(2026, 9, 3), 50, 10.0, key="h2")
        _run(s, dt.date(2026, 9, 5), 50, 10.0, key="h3")
        _run(s, dt.date(2026, 9, 10), 80, 15.0, key="p1", planned="s_spag000001")
        _run(s, dt.date(2026, 9, 10), 30, 6.0, key="p1-watch", planned="s_spag000001")
        _run(s, dt.date(2026, 9, 12), 100, 13.0, key="p2", planned="s_spag000002")
        _run(s, dt.date(2026, 9, 14), 45, None, key="p3", planned="s_spag000003")
        _run(s, dt.date(2026, 9, 16), 30, 5.0, key="p4", planned="s_spag000004", lap=False)
        _run(s, dt.date(2026, 1, 10), 50, 9.0, key="p5", planned="s_spag000005")
        _run(s, dt.date(2026, 9, 20), 60, 12.0, key="p7", planned="s_spag000007")


def test_the_edge_is_the_flag_s_and_unrounded():
    assert not fires(11.0, 10.0) and fires(11.001, 10.0)
    assert Agreement().add(True, False).add(False, False) == Agreement(n=2, agree=1, fire_quiet=1, quiet_quiet=1)


def test_each_reading_is_set_against_the_recorded_distance():
    with use_athlete(DEFAULT_ATHLETE_ID):
        _seed()
        with open_session() as s:
            measured = spike_agreement(s, year=2026)
    assert (measured.year, measured.threshold, measured.runs) == (2026, 1.1, 6)
    assert measured.skipped == {"extra recording of a session": 1, "no stored session": 1,
                                "no run in the 30 days before": 1, "no recorded distance": 1}
    assert measured.a_vs_c == Agreement(n=3, agree=1, fire_quiet=1, quiet_fire=1, quiet_quiet=1)
    assert measured.b_vs_c == Agreement(n=3, agree=2, fire_fire=1, fire_quiet=1, quiet_quiet=1)
    assert measured.a_vs_c_on_b == measured.a_vs_c
    assert (measured.no_estimate, measured.methods, measured.windows_without_distance) == ({}, {"all laps": 3}, 1)


def test_a_run_with_no_laps_to_read_has_no_estimate_and_its_minutes_still_count():
    with use_athlete(DEFAULT_ATHLETE_ID):
        seed_week(week_yaml("2025-W11", [endurance_session(sport="run", day="mon", minutes=70, workout_type="easy",
                                                           sid="s_spag000011")]))
        with open_session() as s:
            _run(s, dt.date(2025, 3, 1), 60, 10.0, key="n1", lap=False)
            _run(s, dt.date(2025, 3, 10), 70, 12.0, key="n2", planned="s_spag000011", lap=False)
        with open_session() as s:
            measured = spike_agreement(s, year=2025)
    assert measured.a_vs_c == Agreement(n=1, agree=1, fire_fire=1)
    assert (measured.b_vs_c.n, measured.no_estimate) == (0, {"too few laps": 1})


def test_the_cli_prints_one_line_per_section_and_writes_nothing():
    from traen.db.tenancy import provision_user

    athlete = provision_user("spike-agreement@example.com")
    with use_athlete(athlete):
        _seed()
        with open_session() as s:
            stored = s.scalar(select(func.count()).select_from(ActivityResult))

    result = CliRunner().invoke(app, ["db", "spike-agreement", "--athlete", "spike-agreement@example.com"])
    assert result.exit_code == 0, result.output
    assert "spike-agreement@example.com" not in result.output
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert {line["athlete"] for line in lines} == {str(athlete)}
    by_section = {line["section"]: line["data"] for line in lines}
    assert list(by_section)[:4] == ["year", "threshold", "runs", "skipped"]
    assert by_section["a_vs_c"] == {"n": 3, "agree": 1, "fire_fire": 0, "fire_quiet": 1, "quiet_fire": 1,
                                    "quiet_quiet": 1}
    assert by_section["b_vs_c"]["agree"] == 2

    with use_athlete(athlete), open_session() as s:
        assert s.scalar(select(func.count()).select_from(ActivityResult)) == stored


def test_an_unknown_subject_is_refused_without_echoing_it():
    result = CliRunner().invoke(app, ["db", "spike-agreement", "--athlete", "nobody@example.com"])
    assert result.exit_code == 3 and "nobody@example.com" not in result.output
