"""Long RPE-rated bouts read the session table (session stimulus W2a continuation).

The phase-4 census on production found W2a read every RPE-rated bout through Coggan's
bout table: a 40-90 min continuous swim rated RPE 4-5 read threshold (0.985 of CSS),
planned load roughly doubled (runs +110 %, swims +231 %), and 14 aerobic swims became
hard and key. The doc's W2 item 3 has two tables, "one per question": a session-like
rating reads Friel's session table. So an RPE-rated WORK bout shorter than
``SESSION_RATING_MINUTES`` (20) reads the bout table, and a long one the session table
(capped at 1.0 from 60 min); between them its load holds flat, so nothing jumps at the
cut (the continuation 2, ``test_rpe_no_load_cliff.py``). And a label a sport's zones do
not carry (swim tempo) never rounds up across the threshold boundary.
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import rep, rest, seg, session, session_dict, warmup, week_text
from traen.analytics.forecast.estimator import bout_if, estimate_session_tss
from traen.analytics.prescription.analysis import HARD_THRESHOLD_MINUTES, analyse_session
from traen.enums import SportType
from traen.intensity_domains import band_at, domain_bands
from traen.rpe import SESSION_RATING_MINUTES, all_day_fraction, bout_rpe_fraction, rated_bout_fraction, session_if
from traen.schemas.interval_adherence import PlannedBout
from traen.transformers.plan_flattener import flatten_plan

SWIM = ("swim", "pace")
BIKE = ("bike", "power")
RUN = ("run", "pace")


def _bout(rpe: int, *, seconds: float | None = None, meters: float | None = None, intent: str = "work") -> PlannedBout:
    return PlannedBout(
        order=0, set_id=None, intent=intent, name="rpe bout", duration_seconds=seconds, distance_meters=meters,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=rpe, rpe_max=rpe,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


# ── the cut ───────────────────────────────────────────────────────────────────


def test_the_cut_is_one_named_constant_matching_structure_hards_threshold_band():
    assert SESSION_RATING_MINUTES == 20.0 == HARD_THRESHOLD_MINUTES


def test_a_90_minute_swim_at_rpe_4_reads_below_threshold_at_the_all_day_floor():
    """The census's case: 143.4 by the bout table (0.985 cubed x 1.5 h). Friel's session table
    (IF 0.707 squared: 50 per hour) read as a CSS fraction is 0.794, the Recovery zone; since
    2026-11-23 the reading holds at the all-day floor, Coggan's L2 in the swim zones (0.90 of
    CSS, E-S130): Endurance, still below threshold. The swim's own load is the flat rate."""
    fraction, reason = bout_if(_bout(4, seconds=5400.0), {"css": 1.25}, {}, "swim")
    assert reason == "rpe_fallback"
    assert fraction == pytest.approx(all_day_fraction(SWIM)) == pytest.approx(0.90)
    assert band_at(domain_bands(SWIM), fraction).name == "Endurance"
    assert (session_if(4, 90) ** 2) ** (1 / 3) < fraction < bout_rpe_fraction(4, SWIM)
    assert 1.5 * bout_rpe_fraction(4, SWIM) ** 3 * 100 == pytest.approx(143.4, abs=0.05)  # the old reading


def test_a_6x3_minute_rpe_8_interval_set_still_reads_the_bout_table():
    s = session("bike", "vo2max", warmup(15), rep(6, seg(min_=3, rpe=8), rest(min_=3)))
    work = [b for b in flatten_plan(SportType.BIKE, s.prescription.model_dump()["session_structure"])
            if b.intent == "work"]
    assert len(work) == 6
    for b in work:
        assert bout_if(b, {}, {}, "bike") == (pytest.approx(1.275), "rpe_fallback")  # Coggan's L6
    a = analyse_session(s, {"ftp": 250.0}, {})
    assert [(w.count, w.fraction, w.source) for w in a.work] == [(6, 1.275, "rpe")]


@pytest.mark.parametrize(("seconds", "expected"), [
    (1199.0, 0.975),  # 19 min 59 s: the bout table (Coggan's L4)
    (1200.0, 0.975),  # 20 min: still the bout table's load, so no jump (it read Friel's 0.7746)
    (1800.0, 0.975 * (20 / 30) ** 0.5),  # 30 min: the 20-min load held flat (0.796)
    (2700.0, 0.7746),  # 45 min: Friel has caught up (at about 32 min), the session table
])
def test_the_20_minute_boundary_on_both_sides(seconds, expected):
    if_value, reason = bout_if(_bout(5, seconds=seconds), {}, {}, "bike")
    assert (if_value, reason) == (pytest.approx(expected, abs=1e-4), "rpe_fallback")


def test_the_60_minute_cap_holds_for_a_long_hard_bout():
    """Friel's cap: a 40-min bout rated 10 reads 1.18; at 60 min the load it had holds until
    the capped IF 1.0 catches up (about 84 min), so a 2-hour bout reads 1.0."""
    assert rated_bout_fraction(10, minutes=40.0, work=True, key=BIKE) == pytest.approx(1.1832, abs=1e-4)
    assert rated_bout_fraction(10, minutes=60.0, work=True, key=BIKE) == pytest.approx(1.1832, abs=1e-4)
    assert rated_bout_fraction(10, minutes=120.0, work=True, key=BIKE) == pytest.approx(1.0)


def test_an_hour_rated_bout_reads_the_all_day_floor_where_friel_reads_lower():
    """``rated_bout_fraction``'s docstring: RPE 4 for 60 min reads 0.90 of CSS, the all-day floor
    (Friel's 50/h alone would read 0.794). The floor binds a 60-min swim to about RPE 6.3 and a
    60-min run to about 5.9 (0.83 of threshold speed, E-S130); past it Friel's table reads on."""
    swim = {rpe: rated_bout_fraction(rpe, minutes=60.0, work=True, key=SWIM, exponent=3) for rpe in (4, 6.29, 6.5)}
    assert swim == pytest.approx({4: 0.90, 6.29: 0.90, 6.5: 0.909}, abs=5e-4)
    assert (50 / 100) ** (1 / 3) == pytest.approx(0.794, abs=5e-4)
    run = {rpe: rated_bout_fraction(rpe, minutes=60.0, work=True, key=RUN) for rpe in (5.89, 6)}
    assert run == pytest.approx({5.89: 0.83, 6: 0.837}, abs=5e-4)


def test_only_a_work_bout_is_a_session_like_rating():
    """A long warm-up rated RPE 3 is not the session's effort: it keeps the bout table."""
    assert bout_if(_bout(3, seconds=1800.0, intent="warmup"), {}, {}, "bike")[0] == pytest.approx(0.825)
    assert rated_bout_fraction(3, minutes=None, work=True, key=BIKE) == pytest.approx(0.825)  # minutes unknown


def test_a_distance_bout_is_timed_at_its_bout_reading_for_the_cut():
    """3 000 m at RPE 4 against a CSS of 1.25 m/s: 40.6 min at the bout reading, past the
    cut, so the one rule's reading at 40.6 min: Friel's TSS (his IF squared on every sport, R2
    item 2) has caught up with the 20-min bout-table load (0.985 cubed) there, and reads back as
    the CSS fraction whose cube gives it; its forecast minutes then follow that slower IF."""
    if_value, _ = bout_if(_bout(4, meters=3000.0), {"css": 1.25}, {}, "swim")
    minutes = 3000 / (0.985 * 1.25) / 60
    assert if_value == pytest.approx(rated_bout_fraction(4, minutes=minutes, work=True, key=SWIM, exponent=3))
    assert if_value == pytest.approx(all_day_fraction(SWIM))  # past the cut: the all-day floor
    short = bout_if(_bout(4, meters=400.0), {"css": 1.25}, {}, "swim")[0]
    assert short == pytest.approx(0.985)  # 5.4 min: the bout table
    # Without the speed anchor the minutes are unknown: the bout table.
    assert bout_if(_bout(4, meters=3000.0), {}, {}, "swim")[0] == pytest.approx(0.985)


# ── every reader through the one rule ─────────────────────────────────────────


def test_the_forecast_the_audit_and_the_analysis_agree_on_a_long_rpe_swim():
    """A 60-min continuous aerobic swim at RPE 4: one reading everywhere, the all-day floor
    (0.90 of CSS, E-S130), so its minutes sit in Endurance, below threshold, it is not
    structure-hard by its RPE, and its load is the flat 50 per hour (D146), which reads
    none of this."""
    from tests.traen.plan_rows import parse_week_text
    from traen.analytics.audit.distribution import build_distribution_section

    week = parse_week_text(week_text(session_dict("swim", "aerobic_endurance", seg(min_=60, rpe=4), minutes=60)))
    s = week.sessions[0]
    reading = all_day_fraction(SWIM)
    est = estimate_session_tss(s, {"css": 1.25}, {})
    assert est.tss == pytest.approx(50.0, abs=0.1)
    a = analyse_session(s, {"css": 1.25}, {})
    assert a.work[0].fraction == pytest.approx(reading, abs=1e-3)
    assert a.work[0].label == "endurance" and "threshold" not in a.label_minutes
    section = build_distribution_section(week=week, profile={"css": 1.25}, zone_sets={})
    swim = next(x for x in section.sports if x.sport == "swim")
    expected_zone = band_at(domain_bands(SWIM), reading).name
    assert {z.zone: z.minutes for z in swim.zones if z.minutes} == {expected_zone: 60.0}


# ── a label the sport's zones do not carry never rounds up ───────────────────


def test_swim_rpe_3_reads_below_threshold():
    """Swim has no tempo zone: RPE 3 (Coggan's L3, tempo) reads at the top of Endurance,
    never at threshold (0.95, where it read before)."""
    fraction = bout_rpe_fraction(3, SWIM)
    assert fraction == pytest.approx(0.925)
    band = band_at(domain_bands(SWIM), fraction)
    assert (band.name, band.label) == ("Endurance", "endurance")
    assert fraction < bout_rpe_fraction(4, SWIM)
    assert bout_rpe_fraction(2, SWIM) < fraction  # still monotonic
    # A short swim rep at RPE 3 forecasts there too.
    assert bout_if(_bout(3, seconds=300.0), {"css": 1.25}, {}, "swim")[0] == pytest.approx(0.925)


def test_swim_rpe_3_reads_below_the_athletes_own_threshold():
    """Against a declared swim zone set the reading is the top of the athlete's own
    Endurance zone. The default top (0.925) would sit inside this athlete's Threshold, which
    starts at 0.92, and read threshold (the phase-4 review, P4-05)."""
    declared = {SWIM: [
        {"name": "Recovery", "lower": 0.0, "upper": 0.80},
        {"name": "Endurance", "lower": 0.80, "upper": 0.92},
        {"name": "Threshold", "lower": 0.92, "upper": 1.0},
        {"name": "VO2max", "lower": 1.0, "upper": 1.06},
        {"name": "Sprint", "lower": 1.06, "upper": None},
    ]}
    fraction = bout_rpe_fraction(3, SWIM, declared)
    assert fraction == pytest.approx(0.80 + 0.75 * 0.12)
    band = band_at(domain_bands(SWIM, declared), fraction)
    assert (band.name, band.label) == ("Endurance", "endurance")
    readings = [bout_rpe_fraction(r, SWIM, declared) for r in range(1, 11)]
    assert readings == sorted(readings)
    # A label the declared set leaves out but the sport carries still reads the defaults.
    bike_without_tempo = {BIKE: [z for z in _band_dicts(BIKE) if z["name"] != "Z3"]}
    assert bout_rpe_fraction(3, BIKE, bike_without_tempo) == bout_rpe_fraction(3, BIKE)


def _band_dicts(key):
    return [{"name": b.name, "lower": b.lower, "upper": b.upper} for b in domain_bands(key)]


def test_every_sport_keeps_monotonic_bout_readings():
    for key in (("bike", "power"), ("run", "pace"), SWIM):
        readings = [bout_rpe_fraction(r, key) for r in range(1, 11)]
        assert readings == sorted(readings)
