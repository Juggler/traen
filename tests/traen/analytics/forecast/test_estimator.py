"""Unit tests for the session-load estimator."""

from __future__ import annotations

import pytest

from traen.analytics.forecast.estimator import (
    STRUCTURELESS_ENDURANCE_TSS_PER_HOUR,
    bout_if,
    estimate_bout_tss,
    estimate_session_tss,
    rpe_reading,
    session_duration_minutes,
)
from traen.enums import SportType
from traen.plan.schema import PlannedSession
from traen.rpe import all_day_fraction, bout_rpe_fraction, session_if
from traen.swim_load import SWIM_TSS_PER_HOUR, swim_load
from traen.transformers.plan_flattener import flatten_plan
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

# A run profile + zone set so threshold_pace resolves.
PROFILE = {"threshold_speed": 4.0}
ZONE_SETS = {("run", "pace"): [{"name": "Z2", "lower": 0.5, "upper": 0.75}]}


def _run_session(structure, *, day="mon", title="T", minutes=60):
    return PlannedSession.model_validate(
        {
            "day": day,
            "sport": "run",
            "title": title,
            "purpose": "test",
            "prescription": {
                "description": "test session",
                "general_info": {
                    "title": title,
                    "purpose": "test",
                    "workout_type": "easy",
                    "estimated_duration_minutes": minutes,
                    "difficulty": 5,
                },
                "session_structure": structure,
            },
        }
    )


def _segment(minutes, *, percent=None, zone=None, of="threshold_pace", intent="work"):
    intensity = {"of": of}
    if percent is not None:
        intensity["percent"] = percent
    if zone is not None:
        intensity["zone"] = zone
    return {
        "type": "segment",
        "intent": intent,
        "name": "seg",
        "prescription": {"mode": "time", "time_minutes": minutes},
        "targets": {"intensity": intensity},
    }


def test_steady_hour_at_threshold_is_100_tss():
    s = _run_session([_segment(60, percent=100.0)])
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(100.0, abs=0.1)
    assert est.confidence == "ok"


def test_steady_hour_at_75pct_is_56_25_tss():
    s = _run_session([_segment(60, percent=75.0)])
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(56.25, abs=0.1)


def test_session_tss_equals_sum_of_bout_tss():
    # Integration contract: session estimate == sum over flattened bouts,
    # independent of how the flattener represents recovery.
    structure = [
        _segment(10, percent=60.0, intent="warmup"),
        {
            "type": "repeat",
            "name": "intervals",
            "repeat": {"count": 4},
            "children": [
                _segment(3, percent=105.0, intent="work"),
                _segment(2, percent=50.0, intent="recovery"),
            ],
        },
        _segment(10, percent=60.0, intent="cooldown"),
    ]
    s = _run_session(structure)
    bouts = flatten_plan(SportType.RUN, structure)
    expected = sum(estimate_bout_tss(b, PROFILE, ZONE_SETS)[0] for b in bouts)
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(expected, abs=0.1)


def test_zone_segment_uses_midpoint():
    s = _run_session([_segment(60, zone="Z2")])  # midpoint fraction 0.625
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(0.625 ** 2 * 100, abs=0.1)


def test_rpe_only_segment_is_low_confidence():
    seg = {
        "type": "segment", "intent": "work", "name": "seg",
        "prescription": {"mode": "time", "time_minutes": 60},
        "targets": {"rpe": {"min": 7, "max": 7}},
    }
    s = _run_session([seg])
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.confidence == "low"
    # A 60-min bout is a session-like rating (traen.rpe.SESSION_RATING_MINUTES): RPE 7
    # reads Friel's session table, 80 TSS per hour (IF 0.894). A short one would read the
    # bout table, Coggan L5 (vo2max), run pace Z5b at 1.07.
    assert est.tss == pytest.approx(80.0, abs=0.1)


def test_strength_session_uses_coarse_duration_load():
    s = PlannedSession.model_validate(
        {
            "day": "tue", "sport": "strength", "title": "Gym", "purpose": "max strength",
            "prescription": {
                "description": "strength session",
                "general_info": {
                    "title": "Gym",
                    "purpose": "max strength",
                    "workout_type": "strength",
                    "estimated_duration_minutes": 60,
                    "equipment_needed": [],
                    "difficulty": 7,
                },
                "blocks": [],
            },
        }
    )
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.confidence == "low"
    assert est.tss == pytest.approx(30.0, abs=0.1)  # 1h * DURATION_FALLBACK_TSS_PER_HOUR[STRENGTH]


def _strength_session(**gi_over):
    gi = {
        "title": "Gym", "purpose": "max strength", "workout_type": "strength",
        "estimated_duration_minutes": 60, "equipment_needed": [], "difficulty": 7,
    }
    gi.update(gi_over)
    return PlannedSession.model_validate(
        {
            "day": "tue", "sport": "strength", "title": "Gym", "purpose": "max strength",
            "prescription": {"description": "strength session", "general_info": gi, "blocks": []},
        }
    )


def test_strength_estimate_uses_authored_tss():
    est = estimate_session_tss(_strength_session(estimated_tss=55.0), PROFILE, ZONE_SETS)
    assert est.tss == 55.0


def test_strength_estimate_defaults_to_the_executed_rate():
    est = estimate_session_tss(_strength_session(), PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(DURATION_FALLBACK_TSS_PER_HOUR[SportType.STRENGTH], abs=0.1)


@pytest.mark.parametrize("sport", ["strength", "other"])
def test_planned_coarse_rate_equals_the_executed_rate(sport):
    """E-S94: an hour of strength or "other" with no authored load is planned at the rate a
    recording of it scores with no heart-rate anchor (`DURATION_FALLBACK_TSS_PER_HOUR`)."""
    if sport == "strength":
        session = _strength_session()
    else:
        session = PlannedSession.model_validate({
            "day": "tue", "sport": "other", "title": "X", "purpose": "p",
            "prescription": {"description": "mobility", "duration_minutes": 60, "effort": "easy",
                             "activity_type": "mobility"},
        })
    est = estimate_session_tss(session, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(DURATION_FALLBACK_TSS_PER_HOUR[SportType(sport)], abs=0.05)
    assert est.confidence == "low"


@pytest.mark.parametrize(("sport", "workout_type"), [("run", "easy"), ("bike", "recovery")])
def test_structureless_endurance_keeps_thirty_per_hour(sport, workout_type):
    """A run or bike with an empty structure is not scored at the "other" rate:
    it keeps its own flat 30/h, low confidence."""
    session = PlannedSession.model_validate({
        "day": "tue", "sport": sport, "title": "Easy", "purpose": "aerobic",
        "prescription": {
            "description": "easy",
            "general_info": {"title": "Easy", "purpose": "aerobic", "workout_type": workout_type,
                             "estimated_duration_minutes": 60, "difficulty": 3},
            "session_structure": [],
        },
    })
    est = estimate_session_tss(session, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(STRUCTURELESS_ENDURANCE_TSS_PER_HOUR, abs=0.05) == 30.0
    assert est.confidence == "low"


def test_percent_is_a_whole_number_percent_not_a_fraction():
    """Regression (MCP review 2026-07): `percent: 106` once resolved to IF=106
    and produced a 468k-TSS session that poisoned audit/compare/forecast.
    106 means 106% of threshold — a 25-min block at 106% is ~47 TSS."""
    s = _run_session(
        [
            {
                "type": "repeat",
                "intent": "work",
                "name": "5x5",
                "repeat": {"count": 5},
                "children": [_segment(5, percent=106.0)],
            }
        ]
    )
    est = estimate_session_tss(s, PROFILE, ZONE_SETS)
    assert est.tss == pytest.approx(25 / 60 * 1.06**2 * 100, abs=0.5)
    assert est.confidence == "ok"


def test_implausible_resolved_if_is_capped_and_flagged():
    """Defense in depth: a corrupt IF (>3x threshold) from any legacy/bypass
    path is capped, never propagated into the projection."""
    from traen.schemas.interval_adherence import PlannedBout

    bout = PlannedBout(
        order=0,
        set_id=None,
        intent="work",
        name="corrupt",
        duration_seconds=600,
        distance_meters=None,
        intensity_zone=None,
        intensity_percent=90000.0,  # 900x threshold — corrupt input
        intensity_of="threshold_pace",
        rpe_min=None,
        rpe_max=None,
        cadence_min=None,
        cadence_max=None,
        recovery_seconds_after=None,
        recovery_style=None,
    )
    tss, reason = estimate_bout_tss(bout, PROFILE, ZONE_SETS)
    assert reason == "implausible_intensity_capped"
    assert tss <= (600 / 3600) * 3.0**2 * 100 + 0.1


# ── the swim: one flat rate planned, the intensity readings unchanged ────────

SWIM_PROFILE = {"css": 1.25}  # m/s — 1:20 / 100 m
#: An hour's load: round-hour fixtures read this directly.
HOUR = SWIM_TSS_PER_HOUR


def _rpe_hour(rpe):
    return {
        "type": "segment", "intent": "work", "name": "seg",
        "prescription": {"mode": "time", "time_minutes": 60},
        "targets": {"rpe": {"min": rpe, "max": rpe}},
    }


@pytest.mark.parametrize("profile", [{}, SWIM_PROFILE], ids=["no-css", "css"])
@pytest.mark.parametrize(
    "structure",
    [
        [_segment(60, percent=100.0, of="css")],
        [_segment(60, percent=50.0, of="css")],
        [_segment(20, percent=120.0, of="css")],  # the stored hour, not the 20 timed minutes
        [_rpe_hour(2)],
        [_rpe_hour(9)],
        [],
    ],
    ids=["at-css", "easy", "short-and-fast", "rpe-2", "rpe-9", "structureless"],
)
def test_a_planned_swim_is_its_stored_minutes_times_the_rate(profile, structure):
    est = estimate_session_tss(_swim_session(structure, minutes=60), profile, {})
    assert (est.tss, est.confidence, est.reason) == (HOUR, "low", "swim_flat_rate")


@pytest.mark.parametrize("minutes", [20, 45, 60, 75, 90])
def test_planned_equals_executed_for_equal_minutes(minutes):
    from traen.transformers.garmin import GarminTransformer

    recorded = GarminTransformer().transform(
        {"activityType": {"typeKey": "lap_swimming"}, "startTimeGMT": "2026-07-07T08:00:00.0",
         "duration": minutes * 60.0, "distance": 2000.0},
        SWIM_PROFILE, fit_data=None,
    )
    planned = estimate_session_tss(
        _swim_session([_segment(minutes, percent=90.0, of="css")], minutes=minutes), SWIM_PROFILE, {}
    )
    assert planned.tss == recorded.load_score == swim_load(minutes * 60.0)


@pytest.mark.parametrize("css", [None, 0.8, 1.0, 1.6])
def test_stored_minutes_are_never_re_timed_on_todays_css(css):
    """2 000 m at CSS + 5 s was 51.3 min when it was written: a CSS that moved since changes nothing."""
    session = _swim_session([_offset_segment(2000, "+5s/100m")], minutes=51.3)
    est = estimate_session_tss(session, {"css": css}, {})
    assert (est.tss, est.reason) == (swim_load(51.3 * 60.0), "swim_flat_rate")


def test_a_swim_with_no_stored_minutes_takes_its_bouts_sum():
    """A draft before derivation: 2 000 m at CSS + 5 s is 35 min on a CSS of 1:40."""
    est = estimate_session_tss(_swim_session([_offset_segment(2000, "+5s/100m")], minutes=None), {"css": 1.0}, {})
    assert (est.tss, est.reason) == (swim_load(35.0 * 60.0), "swim_flat_rate")


def test_a_swim_with_no_stored_minutes_and_an_untimed_bout_says_no_duration():
    est = estimate_session_tss(_metres_swim(None), {}, {})
    assert (est.tss, est.confidence, est.reason) == (swim_load(6 * 60.0), "low", "no_duration,swim_flat_rate")


@pytest.mark.parametrize(
    "structure, minutes",
    [([], None), ([], 0)],
    ids=["structureless", "stored-zero"],
)
def test_a_swim_with_no_minutes_at_all_loads_nothing_and_says_so(structure, minutes):
    est = estimate_session_tss(_swim_session(structure, minutes=minutes), SWIM_PROFILE, {})
    assert (est.tss, est.reason) == (0.0, "no_duration,swim_flat_rate")


@pytest.mark.parametrize("profile", [{}, {"css": 1.0}], ids=["no-css", "a-css-since"])
def test_stored_minutes_that_are_only_the_timed_rests_still_say_no_duration(profile):
    """The write stores the partial sum of a swim in metres it could not time (``minutes_to_store``).
    That total covers none of the distances: the 2026-10-04 failure, 2.2 TSS for an hour, must
    stay marked, also when a CSS arrived after the write."""
    from traen.analytics.forecast.estimator import minutes_to_store

    stored = minutes_to_store(_metres_swim(None), {}, {})
    assert stored == 6.0
    est = estimate_session_tss(_metres_swim(stored), profile, {})
    assert (est.tss, est.reason) == (swim_load(6 * 60.0), "no_duration,swim_flat_rate")


def test_stored_minutes_the_timed_bouts_already_fill_say_no_duration():
    """5 stored minutes against 6 timed: nothing in the total is the distances' time."""
    est = estimate_session_tss(_metres_swim(5), {}, {})
    assert (est.tss, est.reason) == (swim_load(5 * 60.0), "no_duration,swim_flat_rate")


def test_an_authored_total_covers_the_distances_a_swim_without_css_cannot_time():
    est = estimate_session_tss(_metres_swim(60), {}, {})
    assert (est.tss, est.reason) == (HOUR, "swim_flat_rate")


def test_a_run_bout_still_squares():
    run = estimate_session_tss(_run_session([_segment(60, percent=80.0)]), PROFILE, ZONE_SETS)
    assert run.tss == pytest.approx(0.8**2 * 100, abs=0.1)


# How an RPE reads as a fraction of CSS is unchanged: it decides pace, zone and class, never the load.


@pytest.mark.parametrize("rpe", range(1, 11))
def test_an_rpe_hour_reads_its_rule_on_a_swim_and_a_run(rpe):
    """An hour rated below 3 (Coggan's L1-L2, held all day) reads the bout table; a harder one reads
    Friel's session table (held at its uncapped 60-min load for RPE 9 and 10,
    ``traen.rpe.rated_bout_load``) but never below the sport's all-day reading (E-S130): a swim as the
    CSS fraction whose cube is that value, a run as the fraction whose square is (R2 item 2, E-S108)."""
    swim = rpe_reading(_bout(seconds=3600.0, of="css", rpe=rpe), "swim", SWIM_PROFILE, {})
    run = rpe_reading(_bout(seconds=3600.0, rpe=rpe), "run", PROFILE, ZONE_SETS)
    swim_key, run_key = ("swim", "pace"), ("run", "pace")
    if rpe < 3:
        assert swim == pytest.approx(bout_rpe_fraction(rpe, swim_key))
        assert run == pytest.approx(bout_rpe_fraction(rpe, run_key, ZONE_SETS))
    else:
        friel = session_if(rpe) ** 2
        assert swim**3 == pytest.approx(max(friel, all_day_fraction(swim_key) ** 3), abs=0.0005)
        assert run**2 == pytest.approx(max(friel, all_day_fraction(run_key, ZONE_SETS) ** 2), abs=0.0005)


def test_an_rpe_4_hour_swim_reads_the_all_day_floor():
    """Friel's 50 per hour as a CSS fraction is 0.794, the Recovery zone; the all-day floor (Coggan's
    L2 in the swim zones, E-S130) holds it at 0.875, the middle of Endurance (0.85-0.90 since D256),
    below threshold."""
    reading = rpe_reading(_bout(seconds=3600.0, of="css", rpe=4), "swim", SWIM_PROFILE, {})
    assert round(reading, 3) == 0.875


def test_a_short_swim_bouts_rpe_reads_the_swim_zone_table():
    """E-S01: a short work bout and a warm-up read the swim zone table, a fraction of CSS."""

    work = _bout(seconds=600.0, of="css", rpe=7)
    assert bout_if(work, SWIM_PROFILE, {}, "swim") == (pytest.approx(1.05, abs=1e-3), "rpe_fallback")
    warm_up = _bout(seconds=900.0, of="css", rpe=3).model_copy(update={"intent": "warmup"})
    # RPE 3 is tempo: the middle of the swim's Tempo zone, 0.90-0.95 of CSS (D256).
    assert bout_if(warm_up, SWIM_PROFILE, {}, "swim") == (pytest.approx(0.925, abs=1e-3), "rpe_fallback")


def test_e_s01_s_worked_example_holds_on_the_gates_reading_metric():
    """Fitzgerald & McGregor's example (E-S01): 1600 m at IF 0.92 of a 75 m/min threshold, 23:10,
    sTSS 30.1. The swim's load no longer reads it; the report gate's materiality measure still does."""
    from traen.schemas.swim_report import SwimReport, SwimSet
    from traen.transformers.swim_report import pace_weighted_measure, resolve_report

    session = _swim_session([_css_segment(percent=92.0, meters=1600)], minutes=None)
    seconds = session_duration_minutes(session, SWIM_PROFILE, {}).minutes * 60.0
    assert seconds == pytest.approx(23 * 60 + 10, abs=2.0)
    report = SwimReport(
        text="1600", css_seconds_per_100m=80.0,
        sets=[SwimSet(order=1, label="1600", intent="work", rep_distance_m=1600,
                      rep_seconds=1600.0 / (0.92 * 1.25), stated=["rep_distance_m", "rep_seconds"])],
    )
    assert round(pace_weighted_measure(report, resolve_report(report)), 1) == 30.1


def test_estimate_bout_tss_without_a_sport_keeps_the_square():
    bouts = flatten_plan(SportType.RUN, [_segment(60, percent=80.0)])
    tss, _ = estimate_bout_tss(bouts[0], PROFILE, ZONE_SETS)
    assert tss == pytest.approx(0.8**2 * 100, abs=0.1)


# ── W3a: anchor-free intensity for percent and zone bouts ─────────────────────
# A percent or zone prescription fixes its own IF (a fraction of the threshold);
# the anchor's VALUE cancels out. Without a usable anchor the bout still forecasts
# at that IF, marked `anchor_unusable` so the session stays low confidence.


def _bout(*, seconds=None, meters=None, percent=None, zone=None, of="ftp", rpe=None):
    from traen.schemas.interval_adherence import PlannedBout

    return PlannedBout(
        order=0, set_id=None, intent="work", name="rep",
        duration_seconds=seconds, distance_meters=meters,
        intensity_zone=zone, intensity_percent=percent, intensity_of=of,
        rpe_min=rpe, rpe_max=rpe, cadence_min=None, cadence_max=None,
        recovery_seconds_after=None, recovery_style=None,
    )


def test_percent_bout_without_an_anchor_forecasts_at_its_prescribed_if():
    """P6a / V-K5: an 8-min rep at 105 % FTP is 14.7 with an FTP and was 5.6
    (IF 0.65, open_fallback) without one. It is 14.7 either way now."""
    bout = _bout(seconds=480, percent=105.0, of="ftp")
    with_ftp, reason_with = estimate_bout_tss(bout, {"ftp": 280.0}, {}, "bike")
    without, reason_without = estimate_bout_tss(bout, {"ftp": None}, {}, "bike")
    assert with_ftp == pytest.approx(8 / 60 * 1.05**2 * 100, abs=0.05)
    assert reason_with is None
    assert without == pytest.approx(with_ftp, abs=1e-9)
    assert reason_without == "anchor_unusable"


def test_percent_bout_with_the_anchor_key_absent_is_anchor_unusable_too():
    tss, reason = estimate_bout_tss(_bout(seconds=3600, percent=90.0, of="ftp"), {}, {}, "bike")
    assert tss == pytest.approx(0.9**2 * 100, abs=0.05)
    assert reason == "anchor_unusable"


def test_the_prescription_outranks_an_rpe_when_the_anchor_is_missing():
    tss, reason = estimate_bout_tss(_bout(seconds=3600, percent=90.0, of="ftp", rpe=3), {}, {}, "bike")
    assert tss == pytest.approx(0.9**2 * 100, abs=0.05)
    assert reason == "anchor_unusable"


def test_zone_bout_without_an_anchor_reads_the_zone_set_it_was_given():
    zone_sets = {("run", "pace"): [{"name": "Z2", "lower": 0.5, "upper": 0.75}]}
    tss, reason = estimate_bout_tss(_bout(seconds=3600, zone="Z2", of="threshold_pace"), {}, zone_sets, "run")
    assert tss == pytest.approx(0.625**2 * 100, abs=0.05)
    assert reason == "anchor_unusable"


def test_zone_bout_without_an_anchor_or_a_zone_set_reads_the_default_zones():
    """An unusable anchor also drops its zone set (zones_view projects none), so the
    zone's fractions come from the sport's default zones, the same bounds every
    projected zone set carries (`zone_defaults`)."""
    from traen.zone_defaults import get_defaults

    z4 = next(z for z in get_defaults("bike", "power") if z["name"] == "Z4")
    mid = (z4["lower"] + z4["upper"]) / 2
    tss, reason = estimate_bout_tss(_bout(seconds=3600, zone="Z4", of="ftp"), {}, {}, "bike")
    assert tss == pytest.approx(mid**2 * 100, abs=0.05)
    assert reason == "anchor_unusable"


def test_a_session_with_an_anchorless_bout_is_low_confidence_and_says_why():
    s = _run_session([_segment(60, percent=75.0)])
    est = estimate_session_tss(s, {}, {})
    assert est.tss == pytest.approx(56.25, abs=0.1)
    assert est.confidence == "low"
    assert est.reason == "anchor_unusable"


def test_a_distance_bout_still_needs_the_anchor():
    """Distance -> duration divides by the anchor's speed; without it there is no
    duration to load, however exact the IF is."""
    bout = _bout(meters=2000.0, percent=90.0, of="threshold_pace")
    assert estimate_bout_tss(bout, {}, {}, "run") == (0.0, "no_duration")
    swim = _bout(meters=400.0, zone="Endurance", of="css")
    assert estimate_bout_tss(swim, {"css": None}, {}, "swim") == (0.0, "no_duration")


def test_a_distance_session_without_the_anchor_leaves_its_duration_unresolved():
    from traen.analytics.forecast.estimator import session_duration_minutes

    seg = {
        "type": "segment", "intent": "work", "name": "tempo",
        "prescription": {"mode": "distance", "distance_meters": 3000},
        "targets": {"intensity": {"of": "threshold_pace", "percent": 90.0}},
    }
    result = session_duration_minutes(_run_session([seg]), {}, {})
    assert result.resolved is False
    assert result.unresolved_steps == ["tempo"]


# W3d: a swim offset (seconds per 100 m off CSS) is carried through the flattener and
# resolved against CSS: speed fraction = CSS pace / (CSS pace + offset). Unlike percent
# and zone, an offset is a fraction only relative to a known CSS, so without one the
# bout stays on the fallback, marked `offset_anchor_unusable`.

# CSS 1:40 per 100 m is 1.0 m/s.
_CSS_1_40 = {"css": 1.0}


def _swim_session(structure, *, minutes=51.3, title="CSS+5"):
    return PlannedSession.model_validate(
        {
            "day": "wed",
            "sport": "swim",
            "title": title,
            "purpose": "test",
            "prescription": {
                "description": "test swim",
                "general_info": {
                    "title": title,
                    "purpose": "test",
                    "workout_type": "aerobic_endurance",
                    "estimated_duration_minutes": minutes,
                    "difficulty": 4,
                },
                "session_structure": structure,
            },
        }
    )


def _offset_segment(meters, offset, *, rpe=None):
    targets = {"intensity": {"offset": offset, "of": "css"}}
    if rpe is not None:
        targets["rpe"] = {"min": rpe, "max": rpe}
    return {
        "type": "segment", "intent": "work", "name": "main",
        "prescription": {"mode": "distance", "distance_meters": meters},
        "targets": targets,
    }


def test_the_flattener_carries_a_swim_offset():
    structure = _swim_session([_offset_segment(2000, "+5s/100m")]).prescription.model_dump()["session_structure"]
    bouts = flatten_plan(SportType.SWIM, structure)
    assert [(b.intensity_offset, b.intensity_of, b.intensity_zone, b.intensity_percent) for b in bouts] == [
        ("+5s/100m", "css", None, None)
    ]


def test_an_offset_swim_reads_its_prescribed_speed():
    """P6d / V-K6: 2 000 m at CSS + 5 s/100 m with CSS 1:40 is 1:45 per 100 m, so
    35 min at 100/105 of CSS. It read 0.65 and 51.3 min."""
    (bout,) = flatten_plan(SportType.SWIM, [_offset_segment(2000, "+5s/100m")])
    assert bout_if(bout, _CSS_1_40, {}, "swim") == (pytest.approx(100 / 105, abs=1e-6), None)


def test_an_offset_swim_derives_its_prescribed_minutes():
    result = session_duration_minutes(_swim_session([_offset_segment(2000, "+5s/100m")]), _CSS_1_40, {})
    assert result.minutes == pytest.approx(35.0, abs=0.01)
    assert result.resolved is True


def test_a_negative_offset_is_faster_than_css():
    bout = _bout(meters=100.0, of="css")

    fast = bout.model_copy(update={"intensity_offset": "-5s/100m"})
    fraction, reason = bout_if(fast, _CSS_1_40, {}, "swim")
    assert reason is None
    # 100 m at 95 s: 100/95 of CSS.
    assert fraction == pytest.approx(100 / 95, abs=1e-6)


def test_an_offset_without_css_stays_on_the_fallback_marked():
    """A timed offset bout without a usable CSS reads the open (or RPE) fallback, and says
    the offset needed a CSS."""

    timed = _bout(seconds=1800.0, of="css").model_copy(update={"intensity_offset": "+5s/100m"})
    assert bout_if(timed, {"css": None}, {}, "swim") == (0.65, "offset_anchor_unusable")

    with_rpe = timed.model_copy(update={"rpe_min": 7, "rpe_max": 7})
    fraction, reason = bout_if(with_rpe, {}, {}, "swim")
    # 30 min at RPE 7: Friel's 80 per hour (24 min at IF 1, his IF squared on every sport, R2 item 2) is
    # above the bout table's 20-min load (1.05 of CSS cubed, 23.2), read back as 0.928 of CSS.
    assert fraction**3 == pytest.approx(0.8, abs=0.001)
    assert reason == "offset_anchor_unusable"


def test_an_offset_on_a_power_anchor_falls_back_instead_of_reading_as_a_number():
    """Phase 1 review P1-04: "+5s/100m" off an FTP of 250 W used to resolve to 18.5 W,
    IF 0.074 at confidence ok. An offset is a pace band; on power it names nothing, so the
    bout falls back like a malformed offset."""

    bout = _bout(seconds=3600.0, of="ftp").model_copy(update={"intensity_offset": "+5s/100m"})
    tss, reason = estimate_bout_tss(bout, {"ftp": 250.0}, {}, "bike")
    assert reason == "open_fallback"
    assert tss == pytest.approx(0.65**2 * 100, abs=1e-6)


def test_an_offset_off_a_run_threshold_pace_resolves_like_a_swim_one():
    """A threshold pace is a speed, so an offset reads against it: 4 m/s is 25 s per 100 m,
    and 5 s slower is 30 s per 100 m, 0.833 of it."""

    bout = _bout(seconds=3600.0, of="threshold_pace").model_copy(update={"intensity_offset": "+5s/100m"})
    tss, reason = estimate_bout_tss(bout, {"threshold_speed": 4.0}, {}, "run")
    assert reason is None
    assert tss == pytest.approx((25 / 30) ** 2 * 100, abs=1e-6)


def test_a_malformed_offset_falls_back_marked():

    bad = _bout(seconds=600.0, of="css").model_copy(update={"intensity_offset": "5 seconds slower"})
    assert bout_if(bad, _CSS_1_40, {}, "swim") == (0.65, "open_fallback")


# An authored total times the bouts the forecast cannot (2026-10-04, the first-Sunday audit).
# A session written in metres with no speed anchor forecast its timed rests alone (2.2 TSS for
# an hour), and its prediction record froze that as the planned load. The coach's typed total,
# which the duration ladder leaves standing for exactly these sessions, now times the untimed
# bouts: what it holds beyond the timed bouts is shared by distance / IF. A swim's load needs
# only the total (above); these hold the rule on the run.


def _css_segment(*, percent, meters=None, minutes=None, intent="work", name="seg"):
    prescription = (
        {"mode": "distance", "distance_meters": meters} if meters is not None
        else {"mode": "time", "time_minutes": minutes}
    )
    return {
        "type": "segment", "intent": intent, "name": name, "prescription": prescription,
        "targets": {"intensity": {"percent": percent, "of": "css"}},
    }


def _metres_swim(minutes):
    """400 m warm-up at 60 % CSS, 1 500 m at 80 %, a timed 6-min easy block at 50 %."""
    return _swim_session(
        [
            _css_segment(percent=60.0, meters=400, intent="warmup", name="warm-up"),
            _css_segment(percent=80.0, meters=1500, name="main"),
            _css_segment(percent=50.0, minutes=6, intent="cooldown", name="easy"),
        ],
        minutes=minutes,
    )


def _metres_run(minutes):
    """The metres swim's shape on a run: two distances at a percent and a timed 6-min easy block."""
    def segment(percent, intent, name, prescription):
        return {"type": "segment", "intent": intent, "name": name, "prescription": prescription,
                "targets": {"intensity": {"percent": percent, "of": "threshold_pace"}}}

    return _run_session(
        [
            segment(60.0, "warmup", "warm-up", {"mode": "distance", "distance_meters": 400}),
            segment(80.0, "work", "main", {"mode": "distance", "distance_meters": 1500}),
            segment(50.0, "cooldown", "easy", {"mode": "time", "time_minutes": 6}),
        ],
        minutes=minutes,
    )


def test_an_authored_total_times_the_distance_bouts_a_run_without_threshold_pace_cannot():
    est = estimate_session_tss(_metres_run(60), {}, {})
    remaining = 1.0 - 0.1  # hours: the authored hour less the timed 6 min
    w_warm, w_main = 400 / 0.6, 1500 / 0.8  # each bout's time at one common speed reference
    h_warm = remaining * w_warm / (w_warm + w_main)
    h_main = remaining * w_main / (w_warm + w_main)
    assert est.tss == pytest.approx((h_warm * 0.6**2 + h_main * 0.8**2 + 0.1 * 0.5**2) * 100, abs=0.06)
    assert est.confidence == "low"
    assert est.reason == "anchor_unusable,authored_duration"


def test_without_an_authored_total_the_untimed_bouts_stay_unloaded():
    est = estimate_session_tss(_metres_run(None), {}, {})
    assert est.tss == pytest.approx(0.1 * 0.5**2 * 100, abs=0.06)
    assert est.reason == "anchor_unusable,no_duration"


def test_an_authored_total_the_timed_bouts_already_fill_times_nothing():
    """5 authored minutes against 6 timed: nothing is left for the untimed bouts."""
    est = estimate_session_tss(_metres_run(5), {}, {})
    assert est.tss == pytest.approx(0.1 * 0.5**2 * 100, abs=0.06)
    assert est.reason == "anchor_unusable,no_duration"


def test_untimed_bouts_without_a_distance_share_the_authored_remainder_equally():
    """An open step has no distance to weigh, so the remainder is split evenly."""
    open_step = {
        "type": "segment", "intent": "work", "name": "by feel",
        "prescription": {"mode": "open", "open_instruction": "easy running by feel"},
    }
    main = {
        "type": "segment", "intent": "work", "name": "main",
        "prescription": {"mode": "distance", "distance_meters": 1500},
        "targets": {"intensity": {"percent": 80.0, "of": "threshold_pace"}},
    }
    est = estimate_session_tss(_run_session([main, open_step], minutes=60), {}, {})
    assert est.tss == pytest.approx((0.5 * 0.8**2 + 0.5 * 0.65**2) * 100, abs=0.06)
    assert est.reason == "anchor_unusable,authored_duration,open_fallback"


@pytest.mark.parametrize(
    ("intensity", "profile"),
    [
        ({"percent": 80.0, "of": "threshold_pace"}, {}),
        ({"percent": 80.0, "of": "lthr_run"}, {"lthr_run": 170.0}),
    ],
    ids=["run-percent-of-pace", "run-hr-rung"],
)
def test_a_bout_given_its_authored_minutes_scores_as_if_timed_for_them(intensity, profile):
    """An untimed bout handed the whole authored hour is the same bout timed for an hour:
    same IF, same exponent, the same HR rung for an HR-anchored run. Only the token differs."""
    def session(prescription):
        segment = {"type": "segment", "intent": "work", "name": "main", "prescription": prescription,
                   "targets": {"intensity": intensity}}
        return _run_session([segment])  # authored 60 min

    by_distance = estimate_session_tss(session({"mode": "distance", "distance_meters": 3000}), profile, {})
    by_time = estimate_session_tss(session({"mode": "time", "time_minutes": 60}), profile, {})
    assert by_distance.tss == pytest.approx(by_time.tss, abs=1e-6)
    assert set(by_distance.reason.split(",")) == set((by_time.reason or "").split(",")) - {""} | {"authored_duration"}


# The untimed bouts are one continuous span (the owner's choice, 2026-10-04): an RPE-rated one
# reads its RPE at the span's length, whatever its intent. Read alone, its unknown length meant
# the short-bout table, and the first cut of this rule forecast an easy hour in metres at 82
# TSS against the athlete's executed hours of 20 to 36.


def _rpe_set(rpe, *, meters=None, minutes=None, intent="work", name="set"):
    prescription = (
        {"mode": "distance", "distance_meters": meters} if meters is not None
        else {"mode": "time", "time_minutes": minutes}
    )
    return {"type": "segment", "intent": intent, "name": name, "prescription": prescription,
            "targets": {"rpe": {"min": rpe, "max": rpe}}}


def test_an_untimed_rpe_set_reads_its_rpe_across_the_whole_remainder():
    """Untimed and handed the authored hour, it is the same work set timed for an hour."""
    untimed = estimate_session_tss(_run_session([_rpe_set(4, meters=1900)], minutes=60), {}, {})
    timed = estimate_session_tss(_run_session([_rpe_set(4, minutes=60)], minutes=60), {}, {})
    assert untimed.tss == pytest.approx(timed.tss, abs=1e-6)
    assert untimed.reason == "authored_duration,rpe_fallback" and timed.reason == "rpe_fallback"


def test_an_untimed_warm_up_reads_like_work_across_the_remainder():
    """A timed warm-up keeps the short-bout table (a long warm-up rated RPE 3 is not the
    session's effort); an untimed one is part of the span, so it reads the span's rule."""
    untimed = estimate_session_tss(_run_session([_rpe_set(3, meters=1500, intent="warmup")], minutes=30), {}, {})
    timed_work = estimate_session_tss(_run_session([_rpe_set(3, minutes=30)], minutes=30), {}, {})
    timed_warm_up = estimate_session_tss(_run_session([_rpe_set(3, minutes=30, intent="warmup")], minutes=30), {}, {})
    assert untimed.tss == pytest.approx(timed_work.tss, abs=1e-6)
    assert timed_warm_up.tss > untimed.tss


def test_an_easy_hour_written_in_metres_reads_friels_table_over_its_span():
    """The production shape (s_297f8cb3e0) on a run: RPE-rated sets in metres, timed rests, no speed
    anchor, 60 min authored. It was found on a swim, which read 2.2, then 82, then 32.6. Its untimed
    bouts (RPE 3, 4, 5 and 2 over 400, 600, 200 and 200 m) share the 57.67 min the seven 20 s rests
    leave as one span (`_span_reading`), which reads Friel's session table, TSS per hour with no
    sport exponent (R2 item 2), never below the run's all-day reading (0.83 of threshold speed,
    E-S130), which holds every row from RPE 2 to 5 there: 66.3 over the span, plus 1.6 for the rests,
    so 67.9 (44.65 before the floor; executed easy running scores about 65 per hour, E-S109)."""
    rest = {"type": "segment", "intent": "recovery", "name": "rest",
            "prescription": {"mode": "time", "time_minutes": 20 / 60}}
    s = _run_session(
        [
            _rpe_set(3, meters=400, intent="warmup", name="warm-up"),
            {"type": "repeat", "name": "3x200", "intent": "work", "repeat": {"count": 3},
             "children": [_rpe_set(4, meters=200, name="200"), rest]},
            {"type": "repeat", "name": "4x50", "intent": "work", "repeat": {"count": 4},
             "children": [_rpe_set(5, meters=50, name="50 build"), rest]},
            _rpe_set(2, meters=200, intent="cooldown", name="cool-down"),
        ],
        minutes=60,
    )
    est = estimate_session_tss(s, {}, {})
    assert est.tss == pytest.approx(67.9, abs=0.1)
    assert est.confidence == "low"
    assert est.reason == "authored_duration,open_fallback,rpe_fallback"


def test_planned_other_equals_an_other_recording_without_hr():
    """E-S94: an hour of planned "other" with no authored load is planned at what a synced
    Garmin "other" recording of the same hour with no heart-rate anchor scores, read from
    the recording path itself, not the table, so a change on either side fails here."""
    from traen.enums import LoadBasis
    from traen.transformers.garmin import GarminTransformer

    recorded = GarminTransformer().transform(
        {"activityType": {"typeKey": "yoga"}, "startTimeGMT": "2026-07-07T08:00:00.0",
         "duration": 3600.0},
        {}, fit_data=None,
    )
    planned = estimate_session_tss(PlannedSession.model_validate({
        "day": "tue", "sport": "other", "title": "X", "purpose": "p",
        "prescription": {"description": "mobility", "duration_minutes": 60, "effort": "easy",
                         "activity_type": "mobility"},
    }), PROFILE, ZONE_SETS)
    assert recorded.load_basis == LoadBasis.DURATION
    assert recorded.load_score == pytest.approx(15.0)
    assert planned.tss == pytest.approx(recorded.load_score, abs=0.05)


# A planned swim's flat rate is the rule, not a doubt: the low-confidence notes leave it out.


def _notes_of(*sessions) -> tuple[str, str]:
    """The forecast's and the audit's notes over one week holding ``sessions``."""
    import datetime as dt

    from tests.traen.dated_audit import audited_week, dated_audit
    from traen.analytics.forecast.projection import assemble_forecast
    from traen.plan.schema import WeekFile

    monday = dt.date(2026, 7, 6)
    forecast = assemble_forecast(
        anchor_date=monday - dt.timedelta(days=1), seed_ctl=50.0, seed_atl=50.0, profile={}, zone_sets={},
        sessions=[(monday, session) for session in sessions],
    )
    week = WeekFile.model_validate(
        {"iso_week": "2026-W28", "sessions": [session.model_dump(mode="json") for session in sessions]}
    )
    audit = audited_week(dated_audit(week, evidence_date=monday, drafted=False))
    return " ".join(forecast.notes), " ".join(audit.notes)


def test_the_flat_rate_alone_puts_no_swim_in_the_low_confidence_notes():
    swim = _swim_session([_segment(60, percent=90.0, of="css")], minutes=60, title="Flat swim")
    assert estimate_session_tss(swim, {}, {}).confidence == "low"  # the estimate still says so
    for notes in _notes_of(swim):
        assert "low confidence" not in notes and "swim_flat_rate" not in notes


def test_a_swim_with_another_reason_stays_in_the_low_confidence_notes():
    flat = _swim_session([_segment(60, percent=90.0, of="css")], minutes=60, title="Flat swim")
    untimed = _swim_session([_css_segment(percent=80.0, meters=1500)], minutes=0, title="Untimed swim")
    run = _run_session([_segment(60, percent=75.0)], title="Anchorless run")
    for notes in _notes_of(flat, untimed, run):
        assert "2 session(s)" in notes
        assert "Untimed swim (no_duration,swim_flat_rate)" in notes
        assert "Anchorless run (anchor_unusable)" in notes
        assert "Flat swim" not in notes


def _metres_and_an_open_step(minutes):
    open_step = {
        "type": "segment", "intent": "work", "name": "by feel",
        "prescription": {"mode": "open", "open_instruction": "easy swimming by feel"},
    }
    return _swim_session([_css_segment(percent=90.0, meters=2000, name="main"), open_step], minutes=minutes)


@pytest.mark.parametrize("css", [1.0, 1.22])
def test_partial_minutes_with_a_bout_no_css_can_time_say_no_duration(css):
    """2 000 m at 90 % of CSS and an open step: the write stores the metres' minutes alone, and they
    are no whole session. The profile enters the check only; the load is the stored minutes'."""
    from traen.analytics.forecast.estimator import minutes_to_store

    profile = {"css": css}
    stored = minutes_to_store(_metres_and_an_open_step(None), profile, {})
    assert stored == round(2000 / (0.9 * css) / 60, 1)
    est = estimate_session_tss(_metres_and_an_open_step(stored), profile, {})
    assert (est.tss, est.reason) == (swim_load(stored * 60.0), "no_duration,swim_flat_rate")


def test_a_total_beyond_the_timed_metres_covers_the_open_step():
    est = estimate_session_tss(_metres_and_an_open_step(60), {"css": 1.0}, {})
    assert (est.tss, est.reason) == (HOUR, "swim_flat_rate")


def test_a_swims_span_weighs_friels_row_by_the_cube():
    """An easy hour written in metres: the span's RPE rows are TSS per hour, so the fraction is their
    cube root (a square root reads lower), held at the swim's all-day reading (0.875 of CSS since D256,
    E-S130): 65.5 (71.1 at the 0.90 floor before it, 44.4 with no floor). A swim's load is the flat
    rate; this reading is only the class's volume gate."""
    from traen.analytics.forecast.estimator import swim_pace_weighted_reading

    rest = {"type": "segment", "intent": "recovery", "name": "rest",
            "prescription": {"mode": "time", "time_seconds": 20}}
    session = _swim_session(
        [
            _rpe_set(3, meters=400, intent="warmup", name="warm-up"),
            {"type": "repeat", "name": "3x200", "intent": "work", "repeat": {"count": 3},
             "children": [_rpe_set(4, meters=200, name="200"), rest]},
            {"type": "repeat", "name": "4x50", "intent": "work", "repeat": {"count": 4},
             "children": [_rpe_set(5, meters=50, name="50 build"), rest]},
            _rpe_set(2, meters=200, intent="cooldown", name="cool-down"),
        ],
        minutes=60,
    )
    assert swim_pace_weighted_reading(session, {}, {}) == pytest.approx(65.5, abs=0.05)


def test_the_bout_estimate_has_no_second_swim_load():
    """A swim's load is the session's alone: the bout estimate's swim branch had no caller."""
    _, reason = estimate_bout_tss(_bout(seconds=1800.0, of="css", percent=110.0), SWIM_PROFILE, {}, "swim")
    assert "swim_flat_rate" not in (reason or "")
