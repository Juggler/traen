"""The AI agents' weekly estimates on Stats (WORKLOG D318): the curve and the zones, each beside what was measured.

Read on Tue 2026-09-29. Invented numbers only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.pages.dashboard.stats_seed import CLOCK, TODAY, add_activity, keys, option, snapshot
from traen.analytics import ai_estimates
from traen.analytics.ai_estimates import nearest_point
from traen.db.models import AnchorId, AnchorSport, CandidateSourceType, PeakEffort, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.pages.dashboard.ai_estimates import ZONES_NOTE

BIKE = {"5s": 800, "30s": 600, "1min": 450, "3min": 330, "5min": 300, "12min": 270, "20min": 260, "60min": 235,
        "2h": 210}
RUN = {"400m": 190, "800m": 205, "1km": 212, "1mile": 222, "3km": 238, "5km": 245, "10km": 256, "21.1km": 270,
       "42.2km": 288}
WATTS = [140, 190, 225, 262]
PACES = [340, 295, 270, 252]


@pytest.fixture(autouse=True)
def _clock():
    with time_machine.travel(CLOCK, tick=False):
        yield


def _estimate(day: dt.date, source: str = "opus-1", *, sport: str = "bike", more: int = 0) -> None:
    curve, zones = (BIKE, WATTS) if sport == "bike" else (RUN, PACES)
    with open_session() as s:
        ai_estimates.save(s, sport=sport, curve={point: v + more for point, v in curve.items()},
                          zones=[v + more for v in zones], source=source, evidence="Invented.", day=day)


def _effort(day: dt.date, sport: SportType, minutes: float, bests: list[tuple[float, float]], *,
            label: str | None = "all_out") -> None:
    """A ride's best watts by seconds, or a run's best seconds by metres, and what the athlete said of it."""
    with open_session() as s:
        activity = add_activity(s, day, sport=sport, minutes=minutes, key=f"e{day}")
        for size, value in bests:
            run = sport == SportType.RUN
            s.add(PeakEffort(activity_result_id=activity.id, sport_type=sport, value=value,
                             effort_type="pace" if run else "power", recorded_at=activity.started_at,
                             **{"distance_meters" if run else "duration_seconds": size}))
        raw = s.scalars(select(RawActivity.id).where(RawActivity.provider_activity_id == f"e{day}")).one()
        s.add(SessionReport(raw_activity_id=raw, source="dashboard", effort_label=label))


def test_with_no_estimate_each_card_says_so_and_draws_nothing():
    snap = snapshot()
    for view in ("perf.ai_curve", "perf.ai_zones"):
        card = option(snap, view)
        assert (card.plot, card.takeaway) == (None, "No AI estimates yet.")
        assert not snap.views[view].ranges and snap.views[view].note is None


def test_the_curve_draws_a_line_per_point_at_the_middle_of_each_week():
    _estimate(dt.date(2026, 9, 21))
    for source, more in (("opus-1", -6), ("opus-2", 0), ("opus-3", 12)):
        _estimate(dt.date(2026, 9, 28), source, more=more)
    snap = snapshot()
    view, card = snap.views["perf.ai_curve"], option(snap, "perf.ai_curve", "bike")
    assert [r.key for r in view.ranges] == ["3m", "6m", "1y", "2y"] and view.default_range == "6m"
    assert not view.rows  # one sport: no chips
    assert card.plot.days == [dt.date(2026, 9, 21), dt.date(2026, 9, 28)] and card.plot.agents == [1, 3]
    assert [line.anchor for line in card.plot.lines] == list(BIKE)
    assert [line.anchor for line in card.plot.lines if line.shown] == ["5min", "20min", "60min"]
    lead = card.plot.lines[6]
    assert (lead.medians, lead.lows, lead.highs) == ([260, 260], [260, 254], [260, 272])
    assert (card.value, card.unit, card.caption) == ("260", "W", "20 min, AI-estimated Mon 28 Sep")
    assert card.takeaway == "3 agents, 254 to 272 W; no all-out effort in the last 2 years."


def test_a_pace_stands_higher_the_faster_and_reads_fastest_first():
    for source, more in (("opus-1", -5), ("opus-2", 0), ("opus-3", 3)):
        _estimate(TODAY, source, sport="run", more=more)
    card = option(snapshot(), "perf.ai_curve", "run")
    five = next(line for line in card.plot.lines if line.anchor == "5km")
    assert card.plot.unit == "m/s" and five.lows[0] < five.medians[0] < five.highs[0]
    assert five.highs[0] == pytest.approx(1000 / 240, abs=1e-4)
    assert [line.anchor for line in card.plot.lines if line.shown] == ["1km", "5km", "10km", "21.1km"]
    assert (card.value, card.unit) == ("4:05", "/km")
    assert card.takeaway.startswith("3 agents, 4:00 to 4:08 /km; ")


def test_an_all_out_effort_is_a_dot_at_its_own_size_and_value():
    """E-S307: a 20-minute test inside a 75-minute ride stands on the 20-minute line at its own watts, and what the
    athlete did not call all out is no dot."""
    _estimate(TODAY)
    _effort(dt.date(2026, 9, 5), SportType.BIKE, 75, [(300, 280), (1200, 266), (3600, 215)])
    _effort(dt.date(2026, 9, 12), SportType.BIKE, 60, [(1200, 290)], label=None)
    _effort(dt.date(2026, 9, 19), SportType.BIKE, 60, [(1200, 280)], label="race")
    _effort(dt.date(2024, 9, 14), SportType.BIKE, 60, [(1200, 250)])  # before the longest range
    card = option(snapshot(), "perf.ai_curve", "bike")
    (dot,) = card.plot.efforts
    assert (dot.date, dot.size, dot.value, dot.anchor) == (dt.date(2026, 9, 5), "20 min", 266, "20min")
    assert card.takeaway == "1 agent, 260 W; last all-out effort 20 min at 266 W, Sat 5 Sep."


@pytest.mark.parametrize(("sport", "size", "point"), [
    ("bike", 900, "12min"), ("bike", 1200, "20min"), ("bike", 1500, "20min"), ("bike", 1800, None), ("bike", 36, None),
    ("bike", 33, "30s"), ("run", 1609, "1mile"), ("run", 2400, "3km"), ("run", 15000, None), ("run", 21097.5, "21.1km"),
])
def test_an_effort_stands_on_a_line_only_near_its_size(sport, size, point):
    """E-S307: within a quarter of the point's size, a tenth under 3 min and 1 km."""
    assert nearest_point(sport, size) == point


def _threshold(day: dt.date, watts: float, source: CandidateSourceType) -> None:
    with open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, watts, "W", day, source_type=source)


def test_the_zones_stand_beside_the_tested_threshold():
    """The tested line reaches back past the year Thresholds draws, starts with what was in use then, and ends where a
    test lapsed with none after it: 255 W stood 16 months here, 98 days of them in use."""
    _estimate(dt.date(2026, 9, 21))
    _estimate(dt.date(2026, 9, 28), more=4)
    _threshold(dt.date(2024, 8, 1), 240.0, CandidateSourceType.PROTOCOL_TEST)
    _threshold(dt.date(2025, 5, 10), 255.0, CandidateSourceType.PROTOCOL_TEST)
    _threshold(dt.date(2026, 8, 15), 250.0, CandidateSourceType.PROTOCOL_TEST)
    snap = snapshot()
    view, card = snap.views["perf.ai_zones"], option(snap, "perf.ai_zones", "bike")
    assert card.plot.weeks == [dt.date(2026, 9, 21), dt.date(2026, 9, 28)]
    assert card.plot.limits == [[140, 144], [190, 194], [225, 229], [262, 266]]
    assert card.plot.end == dt.date(2026, 10, 4)  # the week the newest estimate stands for, whole
    assert [(step.date, step.value) for step in card.plot.tested] == [
        (dt.date(2024, 10, 7), 240), (dt.date(2024, 11, 8), None), (dt.date(2025, 5, 10), 255),
        (dt.date(2025, 8, 17), None), (dt.date(2026, 8, 15), 250)]
    assert card.plot.tested[0].date == card.plot.start == view.ranges[-1].start == dt.date(2024, 10, 7)
    assert (card.value, card.unit, card.caption) == ("229–266", "W", "Z4, AI-estimated Mon 28 Sep")
    assert card.takeaway == "1 agent; the tested FTP is 250 W, from Sat 15 Aug."
    assert view.note == ZONES_NOTE
    # Thresholds keeps its own year.
    assert [step.date for step in option(snap, "perf.threshold_history", "ftp").plot.steps] == [dt.date(2026, 8, 15)]


@pytest.mark.parametrize(("source", "tested"), [
    (CandidateSourceType.LAB_TEST, True), (CandidateSourceType.RACE_DERIVED, True),
    (CandidateSourceType.MANUAL_ENTRY, False), (CandidateSourceType.VENDOR_ESTIMATE, False),
    (CandidateSourceType.WORKOUT_DERIVED, False), (CandidateSourceType.SUBMAX_MODEL, False),
])
def test_only_a_test_or_a_race_is_a_tested_threshold(source, tested):
    _estimate(TODAY)
    _threshold(dt.date(2026, 9, 1), 250.0, source)
    card = option(snapshot(), "perf.ai_zones", "bike")
    assert [step.value for step in card.plot.tested if step.value is not None] == ([250] if tested else [])
    assert card.takeaway == ("1 agent; the tested FTP is 250 W, from Tue 1 Sep." if tested
                             else "1 agent; no tested FTP is in use.")


def test_thresholds_that_cannot_be_read_are_not_said_to_be_none(monkeypatch):
    def fail(*_args, **_kwargs):
        raise ValueError("unreadable")

    _estimate(TODAY)
    monkeypatch.setattr("traen.pages.dashboard.progress.get_threshold_state", fail)
    card = option(snapshot(), "perf.ai_zones", "bike")
    assert (card.plot.tested, card.takeaway) == ([], "1 agent; the tested FTP couldn't be read.")


def test_each_sport_has_its_own_chip():
    _estimate(TODAY)
    _estimate(TODAY, sport="run")
    snap = snapshot()
    for view in ("perf.ai_curve", "perf.ai_zones"):
        assert keys(snap, view) == ["bike", "run"]
        assert [chip.label for chip in snap.views[view].rows[0].chips] == ["Bike", "Run"]
    assert option(snap, "perf.ai_zones", "run").value == "4:12–4:30"
