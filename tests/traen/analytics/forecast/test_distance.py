"""The planned distance estimate: a planned run's or ride's minutes at the athlete's own lap speeds."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.distance import (
    MIN_RUNG_SECONDS,
    WALK_SPEED_MPS,
    LapSample,
    SpeedBook,
    estimate_distance,
    estimate_distance_km,
    load_speed_book,
    weighted_median,
)
from traen.analytics.forecast.estimator import bout_if
from traen.db.models import ATHLETE_FLAGGED, ActivitySplit
from traen.enums import SportType
from traen.intensity_domains import band_at, domain_bands
from traen.plan.schema import PlannedSession
from traen.transformers.plan_flattener import flatten_plan

RUN_PROFILE = {"threshold_speed": 4.0}  # 4:10 /km
BIKE_PROFILE = {"ftp": 250.0}


def _session(sport: str, structure: list[dict], **general_info) -> PlannedSession:
    general = {"title": "T", "purpose": "p", "workout_type": "easy" if sport == "run" else "endurance",
               "difficulty": 3, **general_info}
    return PlannedSession.model_validate({
        "day": "2026-12-01", "sport": sport, "title": "T", "purpose": "p",
        "prescription": {"description": "d", "general_info": general, "session_structure": structure},
    })


def _seg(minutes=None, *, metres=None, rpe=None, percent=None, of=None, intent="work", activity=None,
         recovery=None):
    step: dict = {"type": "segment", "name": "s", "intent": intent}
    if activity:
        step["activity"] = activity
    step["prescription"] = (
        {"mode": "distance", "distance_meters": metres} if metres is not None
        else {"mode": "time", "time_minutes": minutes}
    )
    targets: dict = {}
    if rpe:
        targets["rpe"] = {"min": rpe[0], "max": rpe[1]}
    if percent is not None:
        targets["intensity"] = {"percent": percent, "of": of}
    if targets:
        step["targets"] = targets
    if recovery:
        step["recovery"] = {"style": recovery}
    return step


def _book(sport: str, laps: list[tuple[float, float, float | None]]) -> SpeedBook:
    """Laps labelled on the default zones, as the book labels them."""
    bands = domain_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], {})
    return SpeedBook(laps={sport: [
        LapSample(seconds=s, speed=v, fraction=f, label=band_at(bands, f).label if f is not None else None)
        for s, v, f in laps
    ]}, window_days={sport: 90})


def test_weighted_median_weights_by_seconds():
    laps = [LapSample(seconds=60, speed=5.0), LapSample(seconds=600, speed=3.0), LapSample(seconds=60, speed=1.0)]
    assert weighted_median(laps) == 3.0
    assert weighted_median([]) is None


def test_an_rpe_easy_run_reads_the_speed_of_the_athletes_easy_laps():
    # Easy laps at 3.1 m/s (0.775 of threshold, endurance) and threshold laps at 4.0 m/s. An
    # RPE 2-3 run reads the endurance laps, not a population pace for RPE 2-3.
    book = _book("run", [(1200, 3.1, 0.775), (1200, 3.1, 0.775), (600, 4.0, 1.0)])
    km = estimate_distance_km(_session("run", [_seg(30, rpe=(2, 3))]), book, RUN_PROFILE, {})
    assert km == pytest.approx(30 * 60 * 3.1 / 1000, abs=0.05)


def test_a_pace_targeted_run_step_runs_at_its_prescribed_pace():
    book = _book("run", [(3000, 3.0, 0.75)])
    session = _session("run", [_seg(10, percent=90, of="threshold_pace")])
    assert estimate_distance_km(session, book, RUN_PROFILE, {}) == pytest.approx(10 * 60 * 3.6 / 1000, abs=0.05)


def test_a_ride_reads_the_laps_nearest_its_power():
    # 55 % FTP laps at 8 m/s, 85 % laps at 10 m/s: a 2x10 at 85 % with easy spin reads both.
    book = _book("bike", [(1800, 8.0, 0.55), (1800, 10.0, 0.85)])
    structure = [
        _seg(10, percent=55, of="ftp", intent="warmup"),
        {"type": "repeat", "name": "reps", "intent": "work", "repeat": {"count": 2}, "children": [
            _seg(10, percent=85, of="ftp"),
            _seg(5, percent=55, of="ftp", intent="recovery", recovery="easy_spin"),
        ]},
    ]
    expected = (10 * 60 * 8.0 + 2 * (10 * 60 * 10.0 + 5 * 60 * 8.0)) / 1000
    # A ride rounds to the kilometre: equal power on other routes spreads far wider than that.
    assert estimate_distance_km(_session("bike", structure), book, BIKE_PROFILE, {}) == round(expected)


def test_a_ride_with_no_laps_near_its_power_scales_the_laps_by_the_cube_root_of_power():
    # Only 85 % laps at 10 m/s: a 55 % hour reads 10 x (0.55/0.85)^(1/3) = 8.65 m/s, 31.1 km
    # (on the flat speed goes about as the cube root of power, Martin 1998; E-S179).
    book = _book("bike", [(1800, 10.0, 0.85)])
    session = _session("bike", [_seg(60, percent=55, of="ftp")])
    assert estimate_distance_km(session, book, BIKE_PROFILE, {}) == 31.0


def test_an_rpe_easy_run_reads_the_endurance_label_on_the_default_zones():
    # So a change to the RPE table cannot quietly move easy runs onto tempo laps.
    bout = flatten_plan(SportType.RUN, [_seg(45, rpe=(2, 3))])[0]
    fraction, _ = bout_if(bout, RUN_PROFILE, {}, "run")
    assert band_at(domain_bands(("run", "pace"), {}), fraction).label == "endurance"


def test_the_walk_speed_is_adults_comfortable_walking_pace():
    # Bohannon & Andrews 2011: 1.31-1.43 m/s from 20 to 59 years (E-S178).
    assert 1.31 <= WALK_SPEED_MPS <= 1.43


def test_standing_rest_covers_nothing_and_a_walk_covers_walking_pace():
    book = _book("run", [(3000, 3.0, 0.75)])
    structure = [
        _seg(10, rpe=(2, 3)),
        _seg(2, intent="recovery", activity="rest", recovery="standing"),
        _seg(5, intent="recovery", activity="walk", recovery="walk"),
    ]
    expected = (10 * 60 * 3.0 + 5 * 60 * WALK_SPEED_MPS) / 1000
    assert estimate_distance_km(_session("run", structure), book, RUN_PROFILE, {}) == pytest.approx(expected, abs=0.05)


def test_a_step_in_metres_keeps_its_distance():
    book = _book("run", [(3000, 3.0, 0.75)])
    structure = [_seg(10, rpe=(2, 3)), _seg(metres=1000, percent=100, of="threshold_pace")]
    assert estimate_distance_km(_session("run", structure), book, RUN_PROFILE, {}) == pytest.approx(2.8)


def test_a_session_written_all_in_metres_has_no_estimate():
    # Its distance is the plan's own: the screens sum the steps, and Today never calls it estimated.
    book = _book("run", [(3000, 3.0, 0.75)])
    structure = [_seg(metres=3000, percent=100, of="threshold_pace"),
                 _seg(2, intent="recovery", activity="rest", recovery="standing"),
                 _seg(metres=3000, percent=100, of="threshold_pace")]
    assert estimate_distance_km(_session("run", structure), book, RUN_PROFILE, {}) is None


def test_too_few_laps_give_no_estimate():
    book = _book("run", [(MIN_RUNG_SECONDS - 1, 3.0, 0.75)])
    assert estimate_distance_km(_session("run", [_seg(30, rpe=(2, 3))]), book, RUN_PROFILE, {}) is None


def test_a_swim_has_no_estimate():
    book = _book("run", [(3000, 3.0, 0.75)])
    swim = PlannedSession.model_validate({
        "day": "2026-12-01", "sport": "swim", "title": "T", "purpose": "p",
        "prescription": {"description": "d", "general_info": {"title": "T", "purpose": "p",
                         "workout_type": "aerobic_endurance", "difficulty": 3}, "session_structure": []},
    })
    assert estimate_distance_km(swim, book, RUN_PROFILE, {}) is None


def test_the_spike_reads_the_metres_unrounded_with_its_method_and_window():
    """The run spike compares unrounded metres (WORKLOG D229, E-S210): 30 min at 3.1 m/s is 5,580 m, which
    the screens label 5.6 km. The method names each rung that read it, in ladder order, and the book's
    window when a rung read laps."""
    book = _book("run", [(1200, 3.1, 0.775), (1200, 3.1, 0.775), (600, 4.0, 1.0)])
    session = _session("run", [_seg(30, rpe=(2, 3)), _seg(metres=1000, percent=100, of="threshold_pace")])
    estimate = estimate_distance(session, book, RUN_PROFILE, {})
    assert estimate.metres == pytest.approx(30 * 60 * 3.1 + 1000)
    assert (estimate.method, estimate.window_days, estimate.missing) == ("its metres + laps of its label", 90, None)
    assert estimate_distance_km(session, book, RUN_PROFILE, {}) == 6.6
    paced = estimate_distance(_session("run", [_seg(10, percent=90, of="threshold_pace")]), book, RUN_PROFILE, {})
    assert (paced.method, paced.window_days) == ("pace target", None)


@pytest.mark.parametrize(("structure", "laps", "why"), [
    ([], [(3000, 3.0, 0.75)], "no structure"),
    ([_seg(30, rpe=(2, 3))], [(MIN_RUNG_SECONDS - 1, 3.0, 0.75)], "too few laps"),
    ([_seg(2, intent="recovery", activity="rest", recovery="standing")], [(3000, 3.0, 0.75)], "no moving step"),
])
def test_a_run_with_no_estimate_says_why(structure, laps, why):
    estimate = estimate_distance(_session("run", structure), _book("run", laps), RUN_PROFILE, {})
    assert (estimate.metres, estimate.rungs, estimate.missing) == (None, (), why)


def test_a_session_written_in_metres_is_its_own_distance_to_the_spike():
    """The screens leave it unlabelled (the plan's own distance); the spike reads it as written."""
    structure = [_seg(metres=3000, percent=100, of="threshold_pace"),
                 _seg(2, intent="recovery", activity="rest", recovery="standing"),
                 _seg(metres=3000, percent=100, of="threshold_pace")]
    estimate = estimate_distance(_session("run", structure), _book("run", [(3000, 3.0, 0.75)]), RUN_PROFILE, {})
    assert (estimate.metres, estimate.method, estimate.window_days) == (6000.0, "its metres", None)


def test_a_run_that_states_its_distance_reads_it_first():
    """An authored ``estimated_distance_km`` is the session's own distance (the C1 code review): the spike reads
    it before any bout, and the screens, which show the plan's own distance, label no estimate."""
    book = _book("run", [(3000, 3.0, 0.75)])
    session = _session("run", [_seg(60, rpe=(2, 3))], estimated_distance_km=12.5)
    estimate = estimate_distance(session, book, RUN_PROFILE, {})
    assert (estimate.metres, estimate.method, estimate.window_days) == (12500.0, "its stated distance", None)
    assert estimate_distance_km(session, book, RUN_PROFILE, {}) is None
    # With no structure to read and no laps, it still has its own.
    assert estimate_distance(_session("run", [], estimated_distance_km=8.0), _book("run", []), RUN_PROFILE,
                             {}).metres == 8000.0


def test_the_book_reads_each_label_s_median_once():
    book = _book("run", [(1200, 3.1, 0.775), (1200, 3.1, 0.775), (600, 4.0, 1.0)])
    first = estimate_distance(_session("run", [_seg(30, rpe=(2, 3))]), book, RUN_PROFILE, {})
    book.laps["run"].clear()  # a second read would find no laps: the median is the book's, kept
    again = estimate_distance(_session("run", [_seg(45, rpe=(2, 3))]), book, RUN_PROFILE, {})
    assert (first.method, again.method) == ("laps of its label", "laps of its label")
    assert again.metres == pytest.approx(45 * 60 * 3.1)


def test_the_reader_reads_the_book_at_its_first_call_and_once(monkeypatch):
    from traen.analytics.forecast import distance

    calls = []
    monkeypatch.setattr(distance, "load_speed_book", lambda session, **kw: calls.append(kw) or _book("run", []))
    reader = distance.speed_book_reader(None, as_of=dt.date(2026, 11, 28), profile={}, zone_sets={})
    assert calls == []
    assert reader() is reader() and len(calls) == 1


def _add(s, day: dt.date, sport: SportType, laps: list[tuple[int, float, int | None]], **fields):
    row = add_activity(s, dt.datetime.combine(day, dt.time(7)), sport=sport, minutes=30, **fields)
    for order, (seconds, metres, power) in enumerate(laps):
        s.add(ActivitySplit(activity_result_id=row.id, split_order=order, duration_seconds=seconds,
                            distance_meters=metres, avg_power=power))
    s.flush()


def test_the_book_reads_recent_plausible_unflagged_laps(db_session):
    today = dt.date(2026, 11, 28)
    _add(db_session, today - dt.timedelta(days=3), SportType.RUN, [(600, 1860.0, None), (5, 30.0, None)])
    _add(db_session, today - dt.timedelta(days=4), SportType.RUN, [(600, 6000.0, None)])  # 10 m/s: a glitch
    # Glitches and walks in the short window do not count toward its 30 min (code review).
    _add(db_session, today - dt.timedelta(days=6), SportType.RUN, [(1800, 18000.0, None), (1200, 1680.0, None)])
    _add(db_session, today - dt.timedelta(days=5), SportType.RUN, [(600, 3000.0, None)],
         anomalies=[ATHLETE_FLAGGED])
    _add(db_session, today - dt.timedelta(days=200), SportType.RUN, [(600, 1500.0, None)])
    _add(db_session, today - dt.timedelta(days=2), SportType.BIKE, [(1200, 9600.0, 200)])
    book = load_speed_book(db_session, as_of=today, profile={**RUN_PROFILE, **BIKE_PROFILE}, zone_sets={})
    # The short window holds under 30 min of real runs, so the year is read; the glitches, the
    # 1.4 m/s walk (below the walk-run transition, E-S178), the 5 s lap and the flagged run stay out.
    assert book.window_days["run"] == 365
    assert sorted(s.speed for s in book.laps["run"]) == [2.5, 3.1]
    assert [(round(s.fraction, 3), s.label) for s in book.laps["run"] if s.speed == 3.1] == [(0.775, "endurance")]
    assert [(s.speed, s.fraction) for s in book.laps["bike"]] == [(8.0, 0.8)]


def test_walk_laps_stay_out_of_an_easy_run(db_session):
    today = dt.date(2026, 11, 28)
    _add(db_session, today - dt.timedelta(days=2), SportType.RUN, [(1800, 5580.0, None), (900, 1260.0, None)])
    book = load_speed_book(db_session, as_of=today, profile=RUN_PROFILE, zone_sets={})
    km = estimate_distance_km(_session("run", [_seg(30, rpe=(2, 3))]), book, RUN_PROFILE, {})
    assert km == pytest.approx(30 * 60 * 3.1 / 1000, abs=0.05)


def test_the_book_s_days_are_the_athlete_s(db_session):
    """The science post-review's should 9: the window is the athlete's local days. West of UTC, a run at 21:00 on
    the day read starts on the next UTC date and is in the book; one at 21:00 the evening before the 365th day
    back starts inside the UTC year and is not."""
    from traen.timezone import use_athlete_zone

    today = dt.date(2026, 11, 28)
    zone = ZoneInfo("America/New_York")
    with use_athlete_zone(zone):
        for day, metres in ((today, 1860.0), (today - dt.timedelta(days=365), 1500.0)):
            at = dt.datetime.combine(day, dt.time(21), tzinfo=zone).astimezone(dt.UTC)
            row = add_activity(db_session, at, sport=SportType.RUN, minutes=10)
            db_session.add(ActivitySplit(activity_result_id=row.id, split_order=0, duration_seconds=600,
                                         distance_meters=metres))
        db_session.flush()
        book = load_speed_book(db_session, as_of=today, profile=RUN_PROFILE, zone_sets={})
    assert [s.speed for s in book.laps["run"]] == [3.1]
