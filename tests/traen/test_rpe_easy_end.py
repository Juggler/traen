"""An easy rating reads easy at every length (the read-tool survey's issue 1, 2026-11-23).

A planned week of four runs, every work step authored RPE 2-3, read tempo (the 20-min run and
the 10-min brick), endurance (a 30-min run with strides) and recovery (the 45-min long run), and
the audit counted 33 min of run zone 3. Two defects: four readers took an authored range's top
(3, Coggan's L3, tempo), and Friel's whole-session table, read as a fraction of a run's threshold
speed, put a long easy run below the endurance zone. The fix (`traen.rpe.authored_rpe`,
`traen.rpe.all_day_fraction`) and the science pre-review's tests (E-S128 to E-S130).
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import rep, seg, session, session_dict, week_text
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.audit.distribution import build_distribution_section
from traen.analytics.forecast.estimator import estimate_session_tss, rpe_reading
from traen.analytics.prescription.analysis import analyse_session
from traen.intensity_domains import band_at, domain_bands
from traen.rpe import all_day_fraction, authored_rpe, bout_level, rated_bout_fraction, rated_bout_load
from traen.schemas.interval_adherence import PlannedBout

SPORTS = ("run", "bike", "swim")
MINUTES = [float(m) for m in range(1, 181)]
PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.25}
#: A declared run zone set (Friel's pace zones moved), so the floor is the athlete's own zone.
DECLARED = {("run", "pace"): [
    {"name": "Z1", "lower": 0.0, "upper": 0.75},
    {"name": "Z2", "lower": 0.75, "upper": 0.86},
    {"name": "Z3", "lower": 0.86, "upper": 0.93},
    {"name": "Z4", "lower": 0.93, "upper": 1.0},
    {"name": "Z5a", "lower": 1.0, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.11},
    {"name": "Z5c", "lower": 1.11, "upper": None},
]}


def _bout(low: int, high: int, minutes: float, intent: str = "work") -> PlannedBout:
    return PlannedBout(
        order=0, set_id=None, intent=intent, name="rpe bout", duration_seconds=minutes * 60.0, distance_meters=None,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=low, rpe_max=high,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


# ── an authored range reads one rating ──────────────────────────────────────


@pytest.mark.parametrize(("low", "high", "rating", "level"), [
    (2, 3, 2.5, 2),  # Coggan's L2 row: endurance, not tempo
    (3, 4, 3.5, 3),
    (4, 5, 4.5, 4),
    (6, 7, 6.5, 5),
    (5, 6, 5.5, 4),  # Coggan's gap reads L4, the second threshold at CR10 5-6.5
    (2, 4, 3.0, 3),  # a midpoint on a shared bound reads the higher level, as every rating does
    (3, 3, 3.0, 3),
])
def test_a_range_reads_its_midpoint_and_coggans_rows_their_own_level(low, high, rating, level):
    assert authored_rpe(low, high) == rating
    assert bout_level(rating).level == level


def test_one_bound_reads_itself_and_none_reads_none():
    assert authored_rpe(None, 4) == 4.0 == authored_rpe(4, None)
    assert authored_rpe(None, None) is None


# ── an all-day rating reads the all-day zone at every length ────────────────


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize(("low", "high"), [(2, 2), (2, 3)])
@pytest.mark.parametrize("zone_sets", [{}, DECLARED], ids=["defaults", "declared"])
def test_an_easy_rating_reads_the_l2_zone_at_every_length(sport, low, high, zone_sets):
    key = DEFAULT_REFERENCE_FOR_SPORT[sport]
    bands = domain_bands(key, zone_sets or None)
    l2 = band_at(bands, all_day_fraction(key, zone_sets or None))
    readings = {rpe_reading(_bout(low, high, m), sport, PROFILE, zone_sets) for m in MINUTES}
    assert {band_at(bands, r).name for r in readings} == {l2.name}
    # and a non-work step (a cool-down) authored the same reads the same zone
    assert band_at(bands, rpe_reading(_bout(low, high, 3, "cooldown"), sport, PROFILE, zone_sets)).name == l2.name


@pytest.mark.parametrize("sport", SPORTS)
def test_an_l1_rating_stays_in_the_bottom_zone(sport):
    key = DEFAULT_REFERENCE_FOR_SPORT[sport]
    bands = domain_bands(key)
    for m in MINUTES:
        assert band_at(bands, rpe_reading(_bout(1, 2, m), sport, PROFILE, {})).name == bands[0].name


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("minutes", [1.0, 10.0, 20.0, 30.0, 45.0, 60.0, 90.0, 180.0])
def test_at_a_fixed_length_a_higher_rating_never_reads_lower(sport, minutes):
    key = DEFAULT_REFERENCE_FOR_SPORT[sport]
    exponent = 3 if sport == "swim" else 2
    ratings = [r / 2 for r in range(2, 21)]  # 1.0, 1.5 ... 10.0
    readings = [rated_bout_fraction(r, minutes=minutes, work=True, key=key, exponent=exponent) for r in ratings]
    assert all(b >= a - 1e-9 for a, b in zip(readings, readings[1:], strict=False)), list(zip(ratings, readings))


def test_a_long_easy_run_forecasts_what_easy_running_scores():
    """45 min at RPE 2-3: between 60 and 70 per hour (E-S109's 65 for easy running), where it
    read 40 (Friel's RPE 3 as a fraction of run speed)."""
    s = session("run", "long", seg(min_=45, rpe=(2, 3)), minutes=45)
    per_hour = estimate_session_tss(s, PROFILE, {}).tss / 0.75
    assert 60.0 <= per_hour <= 70.0


def test_a_long_easy_ride_stays_in_zone_2():
    for m in (60.0, 120.0, 180.0):
        assert rpe_reading(_bout(2, 3, m), "bike", PROFILE, {}) <= 0.75


# ── the survey's week, as structure ─────────────────────────────────────────


def _week():
    return parse_week_text(week_text(
        session_dict("run", "easy", seg(min_=22, rpe=(2, 3)),
                     rep(4, seg(sec=20, rpe=(6, 7)), seg(min_=1, intent="recovery", name="jog")),
                     seg(min_=3, rpe=(2, 3), intent="cooldown", name="finish"),
                     sid="s_easyrun001", day="tue", minutes=30.3),
        session_dict("run", "easy", seg(min_=20, rpe=(2, 3)), sid="s_easyrun002", day="thu", minutes=20),
        session_dict("run", "easy", seg(min_=10, rpe=(2, 3)), sid="s_easyrun003", day="sat", minutes=10),
        session_dict("run", "long", seg(min_=45, rpe=(2, 3)), sid="s_easyrun004", day="sun", minutes=45),
    ))


def test_the_surveys_week_reads_easy_throughout():
    week = _week()
    classes = {}
    for s in week.sessions:
        estimate = estimate_session_tss(s, PROFILE, {})
        classes[s.id] = analyse_session(s, PROFILE, {}, tss=estimate.tss).computed_class
    assert set(classes.values()) <= {"recovery", "endurance"}, classes
    section = build_distribution_section(week=week, profile=PROFILE, zone_sets={})
    run = next(x for x in section.sports if x.sport == "run")
    minutes = {z.zone: z.minutes for z in run.zones if z.minutes}
    assert "Z3" not in minutes and "Z4" not in minutes, minutes


def test_the_all_day_readings_are_coggans_l2_midpoint_in_each_sports_zones():
    """Bike 0.65 (the midpoint of Coggan's 56-75 %), run 0.83 (Friel's pace Z2), swim 0.875 (Endurance,
    0.85-0.90 since D256)."""
    assert all_day_fraction(("bike", "power")) == pytest.approx(0.65)
    assert all_day_fraction(("run", "pace")) == pytest.approx(0.83)
    assert all_day_fraction(("swim", "pace")) == pytest.approx(0.875)


def test_an_authored_1_2_run_forecasts_the_bottom_zone():
    s = session("run", "recovery", seg(min_=60, rpe=(1, 2)), minutes=60)
    assert estimate_session_tss(s, PROFILE, {}).tss == pytest.approx(53.3, abs=0.5)


def test_a_long_hard_run_plateaus_at_the_all_day_reading():
    """A recorded limit (E-S130): beyond about 30 min the floor binds for every run rating from 2 to 5.5,
    so a 2-hour RPE 5 run forecasts 69 per hour like an easy one; Friel's table under-reads running."""
    key = ("run", "pace")
    assert rated_bout_load(5, 120.0, key=key) / 120.0 * 100 == pytest.approx(68.9, abs=0.1)
    assert rated_bout_load(2, 120.0, key=key) == pytest.approx(rated_bout_load(5, 120.0, key=key))
