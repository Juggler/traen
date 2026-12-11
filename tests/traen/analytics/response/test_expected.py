"""The expected response of a planned bout (session stimulus W2b; the doc's W2 items 3-5).

Mapping tests at the zone edges, the exclusions (short reps, above threshold, a
provisional LTHR, swims, the coverage gate), the backwards reading for HR- and
RPE-authored bouts, the drift allowance, heat, and ``hr_vs_expected``'s scoring.
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import LTHR_AS_OF, seed_wrist_runs
from traen.analytics.response import expected as E
from traen.analytics.response.expected import (
    COGGAN_HR_FOR_POWER,
    EXPECTED_HR_ENABLED,
    expect_bout,
    expected_hr,
    expected_output_fraction,
    score_hr,
    scored_mean,
    summarise,
)
from traen.schemas.interval_adherence import PlannedBout

PROFILE = {"ftp": 250.0, "lthr_bike": 160.0, "threshold_speed": 4.0, "lthr_run": 170.0, "css": 1.25}
ALL = frozenset({("bike", z) for z in ("Z1", "Z2", "Z3", "Z4")} | {("run", z) for z in ("Z1", "Z2", "Z3", "Z4")})


def bout(**fields) -> PlannedBout:
    base = dict(
        order=0, set_id=None, intent="work", name="step", duration_seconds=1200.0, distance_meters=None,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=None, rpe_max=None,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )
    base.update(fields)
    return PlannedBout(**base)


# ── the gate: the combinations the coverage census passed ────────────────────

#: The phase-4 coverage census (2026-10-01; ``b5ff3d60:scripts/expected_hr_coverage.py --detail``,
#: read-only on production, at W2b's ``aee12cd8``; recorded verbatim in
#: b5ff3d60:wiki/overall-project/session-stimulus/implementation/progress.md, "Census (phase 4):
#: W2b's expected-HR coverage"): per (sport, zone), bouts, separate sessions, within.
PHASE_4_COVERAGE_CENSUS = {
    ("bike", "Z1"): (2, 2, 2),
    ("bike", "Z2"): (2, 2, 1),
    ("bike", "Z3"): (15, 5, 15),
    ("run", "Z1"): (5, 1, 5),
}
#: What "passed" means for enabling is the owner's rule of 2026-10-02 (progress.md, "For the
#: owner", ruling 4: "the 70 % bar plus at least 10 bouts from at least 5 sessions"), encoded
#: once as ``expected.coverage_passes`` and read here, as the coverage tool reads it.


def test_the_enabled_set_is_exactly_what_the_coverage_census_passed():
    """Bike Z3 only: 15 bouts from 5 sessions, all within. Bike Z1 and run Z1 pass the bare
    70 % bar only trivially and on too few sessions; bike Z2 fails."""
    passed = {
        cell for cell, (bouts, sessions, within) in PHASE_4_COVERAGE_CENSUS.items()
        if E.coverage_passes(within / bouts, bouts, sessions)
    }
    assert (E.COVERAGE_BAR, E.COVERAGE_MIN_BOUTS, E.COVERAGE_MIN_SESSIONS) == (0.70, 10, 5)
    assert EXPECTED_HR_ENABLED == frozenset(passed) == frozenset({("bike", "Z3")})
    shown = expect_bout(bout(intensity_percent=85, intensity_of="ftp"), "bike", PROFILE, {})
    assert shown.hr is not None and shown.hr.zone == "Z3"
    for percent in (50, 70):  # Z1 and Z2 stay hidden, and say why
        e = expect_bout(bout(intensity_percent=percent, intensity_of="ftp"), "bike", PROFILE, {})
        assert e is not None and e.hr is None and e.hr_withheld == "not_enabled"
    run = expect_bout(bout(intensity_percent=70, intensity_of="threshold_speed"), "run", PROFILE, {})
    assert run.hr is None and run.hr_withheld == "not_enabled"


@pytest.mark.parametrize(
    ("share", "bouts", "sessions", "passes"),
    [
        (1.0, 9, 5, False),  # 9 bouts
        (1.0, 10, 4, False),  # 4 sessions
        (1.0, 10, 5, True),  # the minimum
        (0.70, 10, 5, True),  # the bar itself
        (0.69, 10, 5, False),  # under the bar
        (None, 10, 5, False),  # nothing scored
    ],
)
def test_the_pass_rule_at_its_boundaries(share, bouts, sessions, passes):
    """The owner's rule at each of its edges (moved here from the coverage census's tests
    when the census went in the 2026-10 cleanup)."""
    assert E.coverage_passes(share, bouts, sessions) is passes


def test_an_enabled_combination_shows_and_others_stay_hidden(monkeypatch):
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    assert expect_bout(bout(intensity_percent=70, intensity_of="ftp"), "bike", PROFILE, {}).hr is not None
    other = expect_bout(bout(intensity_percent=85, intensity_of="ftp"), "bike", PROFILE, {})
    assert other.hr is None and other.hr_withheld == "not_enabled"


# ── the mapping at the zone edges ────────────────────────────────────────────


def test_the_bike_range_is_coggans_threshold_hr_column_against_lthr():
    """Coggan's L2 is 69-83 % of threshold HR, read up to L3's floor (84 %)."""
    e = expect_bout(bout(intensity_percent=70, intensity_of="ftp", duration_seconds=600.0), "bike", PROFILE, {},
                    enabled=ALL)
    assert e.hr.zone == "Z2" and e.hr.basis == "coggan_fthr"
    assert (e.hr.low_bpm, e.hr.high_bpm) == (round(160 * 0.69), round(160 * 0.84))
    assert e.hr.drift_high_bpm == e.hr.high_bpm  # 10 min: no drift allowance yet
    assert COGGAN_HR_FOR_POWER["Z1"] == (None, 0.69)


@pytest.mark.parametrize(
    ("percent", "zone"),
    [(54.9, "Z1"), (55.0, "Z2"), (74.9, "Z2"), (75.0, "Z3"), (89.9, "Z3"), (90.0, "Z4"), (104.9, "Z4")],
)
def test_bike_power_edges_pick_their_zone_half_open(percent, zone):
    e = expect_bout(bout(intensity_percent=percent, intensity_of="ftp"), "bike", PROFILE, {}, enabled=ALL)
    assert e.hr.zone == zone


def test_the_run_range_shares_friels_zone_numbers():
    """Friel's run pace Z2 and HR Z2 share their number: the range is the athlete's run HR
    Z2 against the run LTHR (the athlete's zone set where declared, else the defaults)."""
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace"), "run", PROFILE, {}, enabled=ALL)
    assert e.hr.basis == "friel_shared_zones"
    assert (e.hr.low_bpm, e.hr.high_bpm) == (round(170 * 0.85), round(170 * 0.90))
    declared = {("run", "heart_rate"): [
        {"name": "Z1", "lower": 0.0, "upper": 0.80}, {"name": "Z2", "lower": 0.80, "upper": 0.88},
        {"name": "Z3", "lower": 0.88, "upper": 0.95}, {"name": "Z4", "lower": 0.95, "upper": 1.0},
        {"name": "Z5a", "lower": 1.0, "upper": 1.03}, {"name": "Z5b", "lower": 1.03, "upper": 1.06},
        {"name": "Z5c", "lower": 1.06, "upper": None},
    ]}
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace"), "run", PROFILE, declared, enabled=ALL)
    assert (e.hr.low_bpm, e.hr.high_bpm) == (round(170 * 0.80), round(170 * 0.88))


def test_z1_has_no_floor():
    e = expect_bout(bout(intensity_percent=50, intensity_of="ftp"), "bike", PROFILE, {}, enabled=ALL)
    assert e.hr.low_bpm is None and e.hr.high_bpm == round(160 * 0.69)


# ── the exclusions ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("seconds", [180.0, 359.0])
def test_a_short_bout_gets_no_expected_hr(seconds):
    e = expect_bout(bout(intensity_percent=70, intensity_of="ftp", duration_seconds=seconds), "bike", PROFILE, {},
                    enabled=ALL)
    assert e.hr is None and e.hr_withheld == "short"


def test_six_minutes_is_enough():
    e = expect_bout(bout(intensity_percent=70, intensity_of="ftp", duration_seconds=360.0), "bike", PROFILE, {},
                    enabled=ALL)
    assert e.hr is not None


@pytest.mark.parametrize(("sport", "of", "percent"), [("bike", "ftp", 106), ("run", "threshold_pace", 102)])
def test_work_above_threshold_gets_no_expected_hr(sport, of, percent):
    e = expect_bout(bout(intensity_percent=percent, intensity_of=of), sport, PROFILE, {}, enabled=ALL)
    assert e.hr is None and e.hr_withheld == "above_threshold"


def test_a_distance_bout_is_timed_at_its_speed():
    """A run distance bout lasts distance / (fraction x threshold speed); without the speed
    anchor it cannot be timed and gets none."""
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace", duration_seconds=None,
                         distance_meters=5000.0), "run", PROFILE, {}, enabled=ALL)
    assert e.hr is not None and e.hr.seconds == pytest.approx(5000 / (0.83 * 4.0), rel=1e-3)
    no_speed = {k: v for k, v in PROFILE.items() if k != "threshold_speed"}
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace", duration_seconds=None,
                         distance_meters=5000.0), "run", no_speed, {}, enabled=ALL)
    assert e.hr is None and e.hr_withheld == "short"


def test_no_usable_lthr_gives_no_expected_hr():
    """The main path in production today for runs: no run LTHR at all."""
    no_lthr = {"ftp": 250.0, "threshold_speed": 4.0}
    for sport, of in (("bike", "ftp"), ("run", "threshold_pace")):
        e = expect_bout(bout(intensity_zone="Z2", intensity_of=of), sport, no_lthr, {}, enabled=ALL)
        assert e.hr is None and e.hr_withheld == "no_lthr"
        assert e.rpe is not None  # the expected RPE needs no anchor


def test_no_anchor_at_all_still_gives_the_expected_rpe_and_nothing_else():
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace"), "run", {}, {}, enabled=ALL)
    assert e.hr is None and e.output is None
    assert (e.rpe.label, e.rpe.low, e.rpe.high) == ("endurance", None, 3.0)
    assert expect_bout(bout(rpe_min=5, rpe_max=5), "run", {}, {}) is None  # RPE bout, no anchor: nothing


def test_a_provisional_lthr_never_reaches_the_expectation(db_session):
    """A provisional LTHR (read out of ordinary sessions) lives only in the transform's
    stale-inclusive pass; the profile an expectation reads is the targeting dictionary,
    where it never is."""
    from traen.analytics.zones_view import build_threshold_dict, resolver_inputs

    seed_wrist_runs(db_session)
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)["lthr_run"] is not None
    profile, zone_sets = resolver_inputs(db_session, as_of=LTHR_AS_OF)
    profile = {**profile, "threshold_speed": 4.0}
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="threshold_pace"), "run", profile, zone_sets, enabled=ALL)
    assert e.hr is None and e.hr_withheld == "no_lthr"


def test_swims_never_get_an_expected_hr():
    e = expect_bout(bout(intensity_percent=90, intensity_of="css"), "swim", PROFILE, {}, enabled=ALL)
    assert e.hr is None and e.hr_withheld == "swim"


def test_a_progression_is_not_one_steady_bout():
    e = expect_bout(bout(intensity_percent=70, intensity_of="ftp", is_progression=True), "bike", PROFILE, {},
                    enabled=ALL)
    assert e.hr is None and e.hr_withheld == "progression"


def test_only_work_bouts_carry_an_expectation():
    assert expect_bout(bout(intent="warmup", intensity_percent=60, intensity_of="ftp"), "bike", PROFILE, {}) is None


# ── expected RPE ─────────────────────────────────────────────────────────────


def test_expected_rpe_comes_from_the_one_rpe_module_by_the_bouts_label():
    e = expect_bout(bout(intensity_percent=95, intensity_of="ftp"), "bike", PROFILE, {})
    assert (e.rpe.label, e.rpe.low, e.rpe.high) == ("threshold", 4.0, 5.0)
    e = expect_bout(bout(intensity_percent=115, intensity_of="ftp", duration_seconds=240.0), "bike", PROFILE, {})
    assert (e.rpe.label, e.rpe.low, e.rpe.high) == ("vo2max", 6.0, None)


def test_an_authored_rpe_beside_a_target_is_the_feel_cue_and_gets_no_derived_rpe():
    e = expect_bout(bout(intensity_percent=95, intensity_of="ftp", rpe_min=6, rpe_max=6), "bike", PROFILE, {})
    assert e is None or e.rpe is None


# ── expected power or pace, read backwards ───────────────────────────────────


def test_an_hr_authored_bout_gets_an_approximate_power():
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="lthr_bike"), "bike", PROFILE, {})
    assert e.hr is None and e.hr_withheld == "not_power_or_pace"
    assert e.output.metric == "power" and e.output.source == "hr" and e.output.confidence == "low"
    # Friel bike HR Z2 is 81-90 % of LTHR; Coggan's column read backwards.
    assert e.output.low == pytest.approx(expected_output_fraction("bike", 0.81) * 250, abs=0.01)
    assert e.output.high == pytest.approx(expected_output_fraction("bike", 0.90) * 250, abs=0.01)


def test_an_rpe_authored_bout_gets_an_approximate_pace():
    """A 20-min run rated 3-4: each rating read by the one RPE rule (``rpe_reading``). At
    20 min the bout table's load still holds, so RPE 3 reads Coggan's L3 (run tempo, 0.91)
    and RPE 4 L4 (threshold, 0.985); the forecast and the audit read the same numbers."""

    from traen.analytics.forecast.estimator import rpe_reading

    b = bout(rpe_min=3, rpe_max=4)
    e = expect_bout(b, "run", PROFILE, {})
    assert e.output.metric == "pace" and e.output.source == "rpe" and e.output.of == "threshold_speed"
    assert e.output.low == pytest.approx(0.91 * 4.0) and e.output.high == pytest.approx(0.985 * 4.0)
    for rating, end in ((3, e.output.low), (4, e.output.high)):
        rated = b.model_copy(update={"rpe_min": rating, "rpe_max": rating})
        assert end == pytest.approx(rpe_reading(rated, "run", PROFILE, {}) * 4.0)


def test_a_long_rpe_swim_reads_the_all_day_floor():
    """A 90-min swim at RPE 4 is a session-like rating: Friel's TSS as a CSS fraction (0.794) held at the
    all-day floor (0.875 of CSS, E-S130), the reading its forecast gives, never the bout table's
    threshold (0.985)."""
    from traen.rpe import all_day_fraction

    e = expect_bout(bout(rpe_min=4, rpe_max=4, duration_seconds=5400.0), "swim", PROFILE, {})
    assert e.output.of == "css" and e.output.low == e.output.high
    assert e.output.low == pytest.approx(all_day_fraction(("swim", "pace")) * 1.25, abs=1e-3)


def test_an_rpe_swim_gets_an_approximate_css_pace():
    e = expect_bout(bout(rpe_min=2, rpe_max=2), "swim", PROFILE, {})
    assert e.output.of == "css" and e.output.low is not None


def test_without_the_output_anchor_there_is_no_expected_power():
    e = expect_bout(bout(intensity_zone="Z2", intensity_of="lthr_bike"), "bike", {"lthr_bike": 160.0}, {})
    assert e.output is None and e.rpe is not None


@pytest.mark.parametrize(
    ("sport", "hr", "out"),
    [("bike", 0.69, 0.55), ("bike", 0.84, 0.75), ("bike", 0.95, 0.90), ("bike", 1.06, 1.05),
     ("run", 0.85, 0.78), ("run", 0.90, 0.88), ("run", 1.00, 1.01)],
)
def test_the_backwards_reading_meets_each_zones_floor(sport, hr, out):
    """W3c's inverse mapping: at each zone's HR floor it reads the zone's output floor, and
    it is monotonic between them."""
    assert expected_output_fraction(sport, hr) == pytest.approx(out)
    assert expected_output_fraction(sport, hr - 0.01) < out < expected_output_fraction(sport, hr + 0.01)
    assert expected_output_fraction("swim", 0.9) is None


# ── after the session: the drift allowance, heat, the scored portion ─────────


def _expected_z2(seconds: float = 1800.0):
    return expected_hr("bike", "Z2", 160.0, seconds)


def test_the_upper_bound_widens_two_percent_per_30_min_beyond_minute_ten():
    e = _expected_z2(600.0 + 1800.0)
    assert e.drift_high_bpm == round(e.high_bpm * 1.02)


def test_the_scored_mean_starts_at_minute_three():
    hr = [90.0] * 36 + [130.0] * 84  # 5-s bins: the first 3 min low, then steady
    assert scored_mean(hr, 5, 0, 600) == pytest.approx(130.0)
    assert scored_mean([None] * 120, 5, 0, 600) is None


@pytest.mark.parametrize(("bpm", "verdict"), [(100.0, "below"), (120.0, "within"), (150.0, "above")])
def test_score_hr_reads_below_within_above(bpm, verdict):
    score = score_hr(_expected_z2(), [bpm] * 400, 5, 0, 1800)
    assert score.verdict == verdict and score.observed_mean_bpm == pytest.approx(bpm)


def test_heat_marks_the_comparison_conditions_affected():
    score = score_hr(_expected_z2(), [150.0] * 400, 5, 0, 1800, temp_c=E.HEAT_MARK_C)
    assert score.verdict == "not_comparable" and score.reason.startswith("conditions-affected")
    assert score_hr(_expected_z2(), [150.0] * 400, 5, 0, 1800, temp_c=E.HEAT_MARK_C - 1).verdict == "above"


def test_not_comparable_without_hr_or_a_long_enough_bout():
    assert score_hr(_expected_z2(), None, 5, 0, 1800).reason == "no HR stream"
    assert score_hr(_expected_z2(), [120.0] * 400, 5, 0, 300).verdict == "not_comparable"


def test_the_summary_leads_with_the_largest_group():
    above = score_hr(_expected_z2(), [150.0] * 400, 5, 0, 1800)
    within = score_hr(_expected_z2(), [120.0] * 400, 5, 0, 1800)
    assert summarise([above, above, above, within]) == (
        "3 of 4 steady bouts above expected HR; 1 within expected HR"
    )
    assert summarise([]) is None


def test_the_tables_are_frozen_data():
    with pytest.raises(TypeError):
        COGGAN_HR_FOR_POWER["Z2"] = (0.5, 0.6)  # type: ignore[index]


def test_every_enabled_combination_is_one_the_rule_can_show():
    """Guards the continuation's edit: an enabled pair names a bike or run zone at or below
    threshold that has a correspondence row (never a swim, never Z5 and up)."""
    from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
    from traen.analytics.response.expected import _EASY_DOMAINS, zone_bands

    for sport, zone in EXPECTED_HR_ENABLED:
        assert sport in E.HR_SPORTS
        band = next(b for b in zone_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], None) if b.name == zone)
        assert band.domain in _EASY_DOMAINS
        assert E.expected_hr_fractions(sport, zone) is not None
