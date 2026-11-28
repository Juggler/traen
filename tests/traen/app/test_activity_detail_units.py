"""``activity_detail`` states its units (bug hunt WP3).

Through the handler ``/mcp`` runs, on a Copenhagen-zoned clock.

- BH-21, read side: the comparator states every interval-adherence delta as a FRACTION
  under a ``_pct`` name (0.05 is +5 %), and the detail served it raw beside
  ``week_review(detail)``'s percent for the same rep.
- BH-13, read side: a lap ``avg_pace`` is a bare "m:ss"; the payload now names its unit.
- BH-43: no expected RPE, so no ``rpe_delta``, on an HR-basis intensity ratio.
- Item 29d: the ratio's stored basis decides it: NP over FTP or speed, never AP or HR (E-S161).
- BH-75: the session's EF names its basis, the one the week trend uses for it.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.adherence_fixtures import rep_analysis, seed_rep_sessions, stored_adherence
from tests.traen.mcp_calls import mcp_call
from tests.traen.session_analysis_fixtures import anchor_candidate
from traen.analytics.execution import _bout_views
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivitySplit, AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType

SUBJECT = "detail-units@example.invalid"
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))

def _mcp(name: str, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _seed(athlete_id, key: str, *, sport: SportType, minutes: int = 60,
          laps: list[tuple[int, float, str | None]] = (), **row) -> None:
    """A synced activity in its stored shape, with its laps as the transformer writes them."""
    with use_athlete(athlete_id), open_session() as s:
        activity = add_activity(s, dt.datetime(2026, 10, 13, 6, 0), sport=sport, minutes=minutes, key=key, **row)
        for order, (seconds, metres, pace) in enumerate(laps):
            s.add(ActivitySplit(activity_result_id=activity.id, split_order=order, duration_seconds=seconds,
                                distance_meters=metres, avg_pace=pace))
        s.commit()


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def test_the_adherence_deltas_are_served_as_the_percents_their_names_say(athlete):
    """A planned 4 x 5 min at 100 % of FTP, ridden at 262.5 W against an FTP of 250: every rep +5 %,
    served as 5.0, the figure week_review(detail) publishes for the same reps. The comparison is
    the one recomputed against the session the ride completed; the stored column (here another
    session's, 20 % under) is neither served nor rewritten."""
    day = dt.date(2026, 10, 13)
    reps = [0.05] * 4
    live = stored_adherence(reps, metrics={"ftp": 250.0})
    assert [c["target_delta_pct"] for c in live["bout_comparisons"]] == [pytest.approx(0.05)] * 4  # fractions
    with use_athlete(athlete):
        (sid,) = seed_rep_sessions([day], reps).values()
        with open_session() as s:
            anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=250.0, unit="W", day=day)
            s.commit()
    other = stored_adherence([-0.2] * 4, metrics={"ftp": 250.0})
    _seed(athlete, "21000000301", sport=SportType.BIKE, avg_power=245, weighted_power=255,
          planned_session_id=sid, interval_analysis=rep_analysis(reps, metrics={"ftp": 250.0}),
          interval_adherence=other)

    served = _mcp("activity_detail", activity_key="21000000301")["interval_adherence"]
    assert [c["target_delta_pct"] for c in served["bout_comparisons"]] == [5.0] * 4
    assert served["sets"][0]["mean_target_delta_pct"] == 5.0
    assert all(c["duration_delta_pct"] == 0.0 for c in served["bout_comparisons"])
    # The figure week_review(detail) publishes for the same reps.
    assert [c["target_delta_pct"] for c in served["bout_comparisons"]] == [
        b.target_delta_pct for b in _bout_views(live)
    ]
    # A view, never a rewrite: the stored column keeps what the sync wrote.
    with use_athlete(athlete), open_session() as s:
        column = s.query(ActivityResult).one().interval_adherence
    assert column == other


def test_lap_paces_travel_with_their_unit(athlete):
    _seed(athlete, "21000000302", sport=SportType.RUN, distance_km=10.0,
          laps=[(300, 1000.0, "5:00"), (296, 1000.0, "4:56")])
    detail = _mcp("activity_detail", activity_key="21000000302")
    assert [lap["avg_pace"] for lap in detail["splits"]] == ["5:00", "4:56"]
    assert detail["pace_unit"] == "min/km"

    _seed(athlete, "21000000303", sport=SportType.BIKE, laps=[(1800, 15000.0, None)])
    assert "pace_unit" not in _mcp("activity_detail", activity_key="21000000303")  # no pace, no unit


def test_a_run_publishes_no_rpe_delta_on_an_hr_ratio_nor_on_its_pace_twin(athlete):
    """BH-43: with only an LTHR on file a run's ratio is avg HR / LTHR, which Friel's
    table (read by an output IF) turns into an expected RPE about a point too high. A run's
    speed ratio has no sourced reading as a session RPE either (E-S168): neither publishes one."""
    for key, basis, ratio in (("21000000306", "avg_hr/lthr_run", 0.853),
                              ("21000000307", "avg_speed/threshold_speed", 0.80)):
        _seed(athlete, key, sport=SportType.RUN, distance_km=12.0, avg_hr=145, intensity_ratio=ratio,
              workout_rpe=30, session_intent={"primary": "endurance", "structure": "continuous",
                                              "work_intensity_basis": basis})
    on_hr = _mcp("activity_detail", activity_key="21000000306")["efficiency"]
    assert (on_hr["rpe_reported"], on_hr["rpe_source"]) == (3.0, "watch")
    assert "rpe_expected" not in on_hr and "rpe_delta" not in on_hr
    on_pace = _mcp("activity_detail", activity_key="21000000307")["efficiency"]
    assert on_pace["rpe_reported"] == 3.0 and "rpe_expected" not in on_pace and "rpe_delta" not in on_pace


def test_the_ratios_stored_basis_decides_the_published_rpe_delta(athlete):
    """Item 29d (E-S161): an expected RPE reads only a ratio stored as NP over FTP or speed over
    threshold speed, whatever metric the detector ran on, and a summary row (no work basis) with
    an NP ratio gets one."""
    for key, intent in (("21000000308", {"structure": "continuous", "intensity_ratio_basis": "np/ftp"}),
                        ("21000000309", {"structure": "continuous", "work_intensity_basis": "avg_power/ftp",
                                         "intensity_ratio_basis": "avg_hr/lthr_bike"})):
        _seed(athlete, key, sport=SportType.BIKE, avg_hr=140, weighted_power=200, intensity_ratio=0.8,
              workout_rpe=60, session_intent=intent)
    on_np = _mcp("activity_detail", activity_key="21000000308")["efficiency"]
    assert (on_np["rpe_expected"], on_np["rpe_delta"]) == (5.4, 0.6)
    on_hr = _mcp("activity_detail", activity_key="21000000309")["efficiency"]
    assert on_hr["rpe_reported"] == 6.0 and "rpe_expected" not in on_hr and "rpe_delta" not in on_hr


def test_the_sessions_ef_names_its_basis(athlete):
    _seed(athlete, "21000000304", sport=SportType.RUN, distance_km=11.0, avg_hr=150, moving_duration_s=3600.0,
          avg_grade_adjusted_speed_ms=3.4)
    # 30:29 on the timer, stored as 30 whole minutes; the moving time is seconds.
    _seed(athlete, "21000000305", sport=SportType.RUN, minutes=30, distance_km=6.0, avg_hr=150,
          moving_duration_s=1829.0)
    hilly = _mcp("activity_detail", activity_key="21000000304")["efficiency"]
    assert (hilly["efficiency_factor"], hilly["ef_basis"]) == (round(3.4 / 150, 4), "grade_adjusted_speed")
    flat = _mcp("activity_detail", activity_key="21000000305")["efficiency"]
    assert (flat["efficiency_factor"], flat["ef_basis"]) == (round(6000.0 / 1829.0 / 150, 4), "raw_speed")
