"""Tests for traen.analytics.zones_view (no app-side equivalent existed).

Covers the two public read APIs the sync service consumes. Direct
ThresholdAnchorCandidate inserts below are sanctioned
test seeding only — production reads always go through get_threshold_state.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import LTHR_AS_OF, seed_wrist_runs
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.zones_view import (
    build_threshold_dict,
    get_current_training_zones,
    load_anchor_state,
    to_resolver_dict,
    transform_anchors,
)
from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
    ZoneMetricType,
    ZoneSport,
)


def _seed(
    session,
    sport,
    anchor_id,
    value,
    unit,
    source_date,
    *,
    source_type=CandidateSourceType.PROTOCOL_TEST,
    protocol_quality=ProtocolQuality.HIGH,
):
    add_candidate(session, sport, anchor_id, value, unit, source_date, source_type=source_type,
                  protocol_quality=protocol_quality)
    session.flush()


def test_build_threshold_dict_returns_selected_values(db_session):
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 4, 1))
    _seed(db_session, AnchorSport.CYCLING, AnchorId.LT1_POWER, 190.0, "W", date(2026, 4, 1))
    _seed(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 4, 1))

    out = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))
    assert out["ftp"] == 268.0
    assert out["lt1_power"] == 190.0
    assert out["threshold_speed"] == 4.0
    assert out["lthr_bike"] is None
    assert out["lthr_run"] is None
    assert out["css"] is None


def test_build_threshold_dict_empty_db_all_none(db_session):
    out = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))
    assert set(out) == {
        "ftp",
        "lthr_bike",
        "lthr_run",
        "threshold_speed",
        "css",
        "lt1_power",
        "lt1_speed",
        "lt1_swim_speed",
        "max_hr_bike",
        "max_hr_run",
    }
    assert all(v is None for v in out.values())


def test_build_threshold_dict_excludes_stale_by_default(db_session):
    # 134 days past a 2026-02-01 FTP → STALE band (fresh≤42, aging≤98, stale≤168).
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 2, 1))

    out = build_threshold_dict(db_session, as_of=datetime(2026, 6, 15))
    assert out["ftp"] is None, "stale anchor must be dropped for exporters (default)"


def test_build_threshold_dict_include_stale_keeps_aged_anchor(db_session):
    # Same stale FTP — load computation opts into stale anchors so a run/bike
    # still gets a Load Score once thresholds age past the fresh/aging window.
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 2, 1))

    out = build_threshold_dict(db_session, as_of=datetime(2026, 6, 15), include_stale=True)
    assert out["ftp"] == 268.0


def test_include_stale_never_drops_a_fresh_anchor_over_an_old_disagreeing_test(db_session):
    # A fresh protocol test (10 days old) and a STALE one (151 days) that
    # disagrees with it by ~9 %. Admitting the stale candidate makes the fresh
    # anchor score "major disagreement between trustworthy sources" → low
    # confidence → not usable. The stale fallback exists to ADD anchors the
    # default pass dropped for age; it must never take away one the default
    # pass returned. (Production 2026-03..09: the sync transform ran with
    # ftp/lthr_bike None while `thresholds()` showed both fresh and usable.)
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 290.0, "W", date(2026, 6, 5))
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 315.0, "W", date(2026, 1, 15))
    _seed(db_session, AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 180.0, "bpm", date(2026, 6, 5))
    # And a run anchor only the stale fallback can supply (an LTHR cannot be
    # one: its stale band begins past the 365-day candidate window).
    _seed(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.2, "m/s", date(2026, 1, 15))

    default = build_threshold_dict(db_session, as_of=datetime(2026, 6, 15))
    assert default["ftp"] == 290.0
    assert default["lthr_bike"] == 180.0
    assert default["threshold_speed"] is None, "stale run anchor stays out of the exporter view"

    with_stale = build_threshold_dict(db_session, as_of=datetime(2026, 6, 15), include_stale=True)
    assert with_stale["ftp"] == 290.0, "the fresh FTP must survive the stale-inclusive pass"
    assert with_stale["lthr_bike"] == 180.0
    assert with_stale["threshold_speed"] == 4.2, "the stale run anchor is what the fallback is for"


def test_low_confidence_manual_anchor_is_context_only(db_session):
    _seed(
        db_session,
        AnchorSport.CYCLING,
        AnchorId.FTP,
        300.0,
        "W",
        date(2026, 4, 1),
        source_type=CandidateSourceType.MANUAL_ENTRY,
        protocol_quality=ProtocolQuality.UNKNOWN,
    )

    thresholds = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))
    zones = get_current_training_zones(db_session, as_of=datetime(2026, 4, 6))

    assert thresholds["ftp"] is None
    assert (ZoneSport.BIKE, ZoneMetricType.POWER) not in zones


def test_get_current_training_zones_projects_ftp(db_session):
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", date(2026, 4, 1))

    zones = get_current_training_zones(db_session, as_of=datetime(2026, 4, 6))
    key = (ZoneSport.BIKE, ZoneMetricType.POWER)
    assert key in zones
    tz = zones[key]
    assert tz.threshold_value == 300.0
    assert tz.zones, "default Coggan boundaries expected"
    # Stale candidate excluded → no entry at a much later as_of
    later = get_current_training_zones(db_session, as_of=datetime(2026, 12, 1))
    assert key not in later

    resolver = to_resolver_dict(zones)
    assert ("bike", "power") in resolver
    assert resolver[("bike", "power")][0]["name"] == "Z1"


def test_get_current_training_zones_sport_filter(db_session):
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", date(2026, 4, 1))
    _seed(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 165.0, "bpm", date(2026, 4, 1))

    bike_only = get_current_training_zones(db_session, sport="bike", as_of=datetime(2026, 4, 6))
    assert set(bike_only) == {(ZoneSport.BIKE, ZoneMetricType.POWER)}


# ---------------------------------------------------------------------------
# HR max — the per-sport anchors interval analytics reads for time_above_90_hrmax
# ---------------------------------------------------------------------------


def test_hr_max_from_a_protocol_test_reaches_the_load_dict(db_session):
    """A ramp-test HR max (PROTOCOL_TEST / ACCEPTABLE, fresh) scores HIGH, yet the
    selector marks every HR-max anchor unusable for zone-setting and session
    targeting — nothing prescribes against one. The load dict inherited that flag,
    which is why `time_above_90_hrmax_sec` was null on all 2 924 rows. An HR max
    is admitted on the same confidence bar as the other anchors instead."""
    _seed(
        db_session,
        AnchorSport.CYCLING,
        AnchorId.HR_MAX_CYCLING,
        192.0,
        "bpm",
        date(2026, 4, 1),
        protocol_quality=ProtocolQuality.ACCEPTABLE,
    )
    _seed(
        db_session,
        AnchorSport.RUNNING,
        AnchorId.HR_MAX_RUNNING,
        196.0,
        "bpm",
        date(2026, 4, 1),
        protocol_quality=ProtocolQuality.ACCEPTABLE,
    )

    out = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))
    assert out["max_hr_bike"] == 192.0
    assert out["max_hr_run"] == 196.0
    # Never a zone surface: the projection exporters build on stays empty.
    assert get_current_training_zones(db_session, as_of=datetime(2026, 4, 6)) == {}


def test_manual_hr_max_stays_context_only_like_a_manual_ftp(db_session):
    _seed(
        db_session,
        AnchorSport.RUNNING,
        AnchorId.HR_MAX_RUNNING,
        196.0,
        "bpm",
        date(2026, 4, 1),
        source_type=CandidateSourceType.MANUAL_ENTRY,
        protocol_quality=ProtocolQuality.UNKNOWN,
    )
    assert build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))["max_hr_run"] is None
    assert build_threshold_dict(db_session, as_of=datetime(2026, 4, 6), include_stale=True)["max_hr_run"] is None


def test_aging_hr_max_is_admitted_and_one_past_the_candidate_window_is_not(db_session):
    """HR-max bands: fresh <= 180 d, aging <= 365 d, stale beyond. The pipeline
    loads stored candidates from a 365-day window, so an HR max is either
    fresh/aging — admitted on moderate/high confidence in the DEFAULT pass — or
    not loaded at all; the stale fallback has nothing to add for this anchor."""
    _seed(db_session, AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING, 196.0, "bpm", date(2025, 6, 15))  # 295 d: aging
    _seed(db_session, AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING, 192.0, "bpm", date(2025, 1, 1))  # 460 d: outside

    default = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6))
    assert default["max_hr_run"] == 196.0
    assert default["max_hr_bike"] is None
    with_stale = build_threshold_dict(db_session, as_of=datetime(2026, 4, 6), include_stale=True)
    assert with_stale["max_hr_run"] == 196.0
    assert with_stale["max_hr_bike"] is None


def test_exporter_resolver_ignores_the_hr_max_keys(db_session):
    """Exporters consume the same dict; the two new keys must be inert there."""
    from traen.intensity_resolver import IntensityTarget, resolve

    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W", date(2026, 4, 1))
    _seed(db_session, AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING, 192.0, "bpm", date(2026, 4, 1))

    profile = {k: v for k, v in build_threshold_dict(db_session, as_of=datetime(2026, 4, 6)).items() if v is not None}
    assert profile["max_hr_bike"] == 192.0
    zone_sets = to_resolver_dict(get_current_training_zones(db_session, as_of=datetime(2026, 4, 6)))

    resolved = resolve(IntensityTarget(zone="Z2", of="ftp"), profile, zone_sets)
    assert resolved == {"lower": pytest.approx(165.0), "upper": pytest.approx(225.0), "kind": "power"}


# ---------------------------------------------------------------------------
# The provisional LTHR (audit §2.5): admitted for load and classification only
# ---------------------------------------------------------------------------


def test_provisional_lthr_reaches_the_transform_pass_and_nothing_else(db_session):
    """The wrist-only runner: the default pass exporters and prescriptions read
    returns no run LTHR and projects no run HR zones; the stale-inclusive pass
    the transform reads carries the provisional value, and the session-intent
    resolver classifies on it."""
    from traen.intensity_resolver import IntensityTarget, resolve
    from traen.transformers.threshold_resolver import resolve_thresholds

    seed_wrist_runs(db_session)

    default = build_threshold_dict(db_session, as_of=LTHR_AS_OF)
    assert default["lthr_run"] is None
    with_stale = build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)
    assert with_stale["lthr_run"] == pytest.approx(168.0, abs=0.5)
    zones = get_current_training_zones(db_session, as_of=LTHR_AS_OF)
    assert (ZoneSport.RUN, ZoneMetricType.HEART_RATE) not in zones

    # Classification runs on the transform's dict — and only on it.
    resolved = resolve_thresholds("run", {k: v for k, v in with_stale.items() if v is not None})
    assert resolved is not None
    assert resolved.metric == "heart_rate" and resolved.upper_source == "lthr_run"
    assert resolved.upper_boundary == pytest.approx(168.0, abs=0.5)
    assert resolve_thresholds("run", {k: v for k, v in default.items() if v is not None}) is None

    # The exporter path never sees it: an HR-referenced target has nothing to resolve against.
    profile = {k: v for k, v in default.items() if v is not None}
    assert "lthr_run" not in profile
    with pytest.raises(ValueError):
        resolve(IntensityTarget(zone="Z2", of="lthr_run"), profile, to_resolver_dict(zones))


def test_a_stored_lthr_of_any_age_wins_over_the_provisional_in_the_transform_pass(db_session):
    seed_wrist_runs(db_session)
    # A 300-day-old protocol LTHR: aging, and still the run's LTHR in both
    # passes — the provisional one is not emitted in its place.
    _seed(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 175.0, "bpm", date(2025, 11, 7))
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF)["lthr_run"] == 175.0
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)["lthr_run"] == 175.0


def test_a_manual_lthr_leaves_the_provisional_in_place_and_stays_context_only(db_session):
    """WP42 (F43): a bare manual LTHR ranks below the estimate and is context-only, so it no longer
    switches the estimate off (it did, and the run's load fell to the per-hour rate). Zones and
    targets (the default pass) still read neither; the transform's pass keeps the estimate."""
    seed_wrist_runs(db_session)
    _seed(
        db_session,
        AnchorSport.RUNNING,
        AnchorId.LTHR_RUNNING,
        175.0,
        "bpm",
        date(2026, 8, 25),
        source_type=CandidateSourceType.MANUAL_ENTRY,
        protocol_quality=ProtocolQuality.UNKNOWN,
    )
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF)["lthr_run"] is None
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)["lthr_run"] == pytest.approx(
        168.0, abs=0.5
    )


@pytest.mark.parametrize("declared_on", [date(2026, 9, 1), LTHR_AS_OF.date()], ids=["earlier", "today"])
def test_a_bare_declared_lthr_leaves_the_load_on_the_pipelines_estimate(db_session, declared_on):
    """`declare_threshold` with a bare number answers that it sets no zones, session targets or load
    (WP42, F43, R1 item 5). The run's load rests on the pipeline's own LTHR estimate before the
    declaration, and still does after it, whether the number is dated earlier or today: the bare
    number is context-only, so it must not switch the estimate off and leave the run's sessions
    costed per hour. The answer says the estimate stays selected (the science post-review, Must 1)."""
    import time_machine

    from traen.analytics.threshold_state.declare import PROVISIONAL_BESIDE_ESTIMATE_NOTE, declare_threshold_value

    seed_wrist_runs(db_session)
    before = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert before.provisional == {"run"} and "run" not in before.anchorless
    estimate = build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)["lthr_run"]

    # The declaration's read-back is of the athlete's today: held at the fixture's day.
    with time_machine.travel(LTHR_AS_OF, tick=False):
        declared = declare_threshold_value(db_session, sport="run", anchor="lthr_run", value=180,
                                           declared_date=declared_on, via="test_fixture")
    assert declared.selected is False
    assert declared.note == (
        "Recorded as provisional: the pipeline does not stand behind it, so it sets no zones, session targets "
        "or load; the pipeline's own LTHR estimate stays selected and scores HR load."
    ) == PROVISIONAL_BESIDE_ESTIMATE_NOTE
    assert declared.selection["source_type"] == "submax_model" and declared.selection["status"] == "provisional"

    assert load_anchor_state(db_session, as_of=LTHR_AS_OF) == before
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF, include_stale=True)["lthr_run"] == estimate
    # The default pass, the one zones and session targets read, carries neither.
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF)["lthr_run"] is None


def test_a_vendor_lthr_beside_the_estimate_leaves_the_run_on_it(db_session):
    """The science post-review of WP42, Should 1: a device's LTHR (VENDOR_ESTIMATE) ranks below the
    estimate and is context-only for load, so it leaves the run's load on the estimate too."""
    seed_wrist_runs(db_session)
    _seed(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 175.0, "bpm", date(2026, 8, 25),
          source_type=CandidateSourceType.VENDOR_ESTIMATE, protocol_quality=ProtocolQuality.UNKNOWN)
    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert state.provisional == {"run"} and "run" not in state.anchorless


def test_the_anchorless_sports_are_the_transform_passes_own_verdict(db_session):
    """The sports the reads call anchorless are exactly those the transform
    would cost per hour: an FTP anchors the bike, the provisional LTHR anchors
    the run, nothing anchors the swim."""
    assert load_anchor_state(db_session, as_of=LTHR_AS_OF).anchorless == {"bike", "run", "swim"}
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 8, 30))
    assert load_anchor_state(db_session, as_of=LTHR_AS_OF).anchorless == {"run", "swim"}
    seed_wrist_runs(db_session)
    assert load_anchor_state(db_session, as_of=LTHR_AS_OF).anchorless == {"swim"}


def test_a_sport_anchored_by_its_output_alone_has_no_lthr_for_its_summaries(db_session):
    """29b's Should 3: a summary-only run or ride is read on average heart rate against the
    LTHR, so an FTP or a threshold pace alone leaves it unclassified. Such a sport is not
    anchorless (its recorded sessions are classed and costed), and `no_lthr` names it."""
    from traen.enums import SportType

    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 8, 30))
    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert state.anchorless == {"run", "swim"} and state.no_lthr == {"bike"}
    seed_wrist_runs(db_session, sport=SportType.BIKE)  # the pipeline's estimated bike LTHR
    assert load_anchor_state(db_session, as_of=LTHR_AS_OF).no_lthr == frozenset()


def test_load_anchor_state_separates_no_anchor_from_an_estimated_one(db_session):
    """The three states the reads report, from one pipeline pass: the run is
    anchored by the pipeline's own estimate (so it is NOT anchorless, and the
    reads owe it the other line), the swim by nothing, and the bike by a
    measured FTP — which says nothing at all even when a provisional bike LTHR
    sits beside it, because the ride's load is power-based."""
    from traen.enums import SportType

    seed_wrist_runs(db_session)
    seed_wrist_runs(db_session, sport=SportType.BIKE)

    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert state.anchorless == {"swim"}
    assert state.provisional == {"bike", "run"}

    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", date(2026, 8, 30))
    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert state.anchorless == {"swim"}
    assert state.provisional == {"run"}

    # A measured run anchor retires the line entirely: nothing rests on an
    # estimate any more (and the provisional candidate is not even emitted).
    _seed(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 8, 28))
    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert state.anchorless == {"swim"} and state.provisional == frozenset()


def test_a_stale_measured_anchor_is_not_reported_as_provisional(db_session):
    """The line is keyed on the ESTIMATE, not on the fallback pass: a stale but
    real threshold pace is admitted by the same pass and says nothing."""
    from traen.analytics.zones_view import load_anchor_state

    _seed(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.0, "m/s", date(2026, 5, 26))
    assert build_threshold_dict(db_session, as_of=LTHR_AS_OF)["threshold_speed"] is None
    state = load_anchor_state(db_session, as_of=LTHR_AS_OF)
    assert "run" not in state.anchorless and state.provisional == frozenset()


# The transform's anchors with their status (session stimulus W4b, the rater view)
# ---------------------------------------------------------------------------


def test_transform_anchors_are_the_transform_dict_with_fresh_and_stale_statuses(db_session):
    """The same values as ``build_threshold_dict(include_stale=True)``: a fresh anchor reads
    ``fresh``, one only the stale fallback supplies reads ``stale_admitted``, with its date."""
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 290.0, "W", date(2026, 6, 5))
    _seed(db_session, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 4.2, "m/s", date(2026, 1, 15))
    when = datetime(2026, 6, 15)
    anchors = transform_anchors(db_session, as_of=when)
    values = build_threshold_dict(db_session, as_of=when, include_stale=True)
    assert {field: a.value for field, a in anchors.items()} == {f: v for f, v in values.items() if v is not None}
    assert (anchors["ftp"].status, anchors["ftp"].source_date) == ("fresh", date(2026, 6, 5))
    assert (anchors["threshold_speed"].status, anchors["threshold_speed"].source) == ("stale_admitted", "protocol_test")


def test_transform_anchors_name_the_provisional_lthr(db_session):
    seed_wrist_runs(db_session)
    anchors = transform_anchors(db_session, as_of=LTHR_AS_OF)
    assert anchors["lthr_run"].status == "provisional_estimate"
    assert anchors["lthr_run"].value == pytest.approx(168.0, abs=0.5)


# ── the transform's zone sets: one anchor set (E-S169) ──────────────────────


def test_the_transforms_zone_sets_hold_the_stale_admitted_anchor_the_served_zones_drop(db_session):
    """The transform types its laps on the anchors its load reads: a stale-admitted FTP, which
    the served zones leave out, is a power set at the default fractions of that FTP."""
    from traen.db.models import RawActivity
    from traen.sync.service import SyncService
    from traen.zone_defaults import BIKE_POWER_DEFAULTS

    as_of = date(2026, 3, 11)
    _seed(db_session, AnchorSport.CYCLING, AnchorId.FTP, 237.0, "W", date(2025, 11, 1))
    db_session.flush()
    assert (ZoneSport.BIKE, ZoneMetricType.POWER) not in get_current_training_zones(db_session, as_of=as_of)

    raw = RawActivity(provider="garmin", provider_activity_id="stale-ftp-ride",
                      raw_data={"startTimeGMT": "2026-03-11 07:00:00"})
    metrics, zone_sets = SyncService(db_session).transform_inputs_for(raw)
    assert metrics["ftp"] == 237.0
    (power,) = [z for z in zone_sets if z.sport == ZoneSport.BIKE and z.metric_type == ZoneMetricType.POWER]
    assert power.threshold_value == 237.0
    assert [(b.name, b.lower, b.upper) for b in power.zones] == [
        (b["name"], b["lower"], b["upper"]) for b in BIKE_POWER_DEFAULTS
    ]


def test_a_provisional_lthr_types_no_lap(db_session):
    """E-S169: the provisional LTHR is a load and label input, never a lap typing one. A wrist-only
    runner with no other run anchor gets no run zone set from the transform, so every lap is
    ``unclassified``, while the metrics its load reads still carry the estimate."""
    from traen.db.models import RawActivity
    from traen.enums import SportType
    from traen.sync.service import SyncService
    from traen.transformers.base import SplitResult
    from traen.transformers.interval_detector import classify_splits

    seed_wrist_runs(db_session)
    assert transform_anchors(db_session, as_of=LTHR_AS_OF)["lthr_run"].status == "provisional_estimate"

    raw = RawActivity(provider="garmin", provider_activity_id="wrist-run",
                      raw_data={"startTimeGMT": LTHR_AS_OF.strftime("%Y-%m-%d 06:00:00")})
    metrics, zone_sets = SyncService(db_session).transform_inputs_for(raw)
    assert metrics["lthr_run"] == pytest.approx(168.0, abs=0.5)
    assert not [z for z in zone_sets if z.sport == ZoneSport.RUN]

    laps = [SplitResult(split_order=i, duration_seconds=600, avg_hr=hr, avg_pace=pace)
            for i, (hr, pace) in enumerate(((140, "5:50"), (163, "4:40"), (141, "5:45"), (165, "4:35"), (139, "5:55")))]
    assert [s.split_type for s in classify_splits(laps, SportType.RUN, zone_sets)] == ["unclassified"] * 5
