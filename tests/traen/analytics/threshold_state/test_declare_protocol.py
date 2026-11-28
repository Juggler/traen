"""A declared threshold that names its protocol can set zones.

Before this, every declaration was MANUAL_ENTRY -> low-trust tier -> PROVISIONAL
-> ConfidenceLevel.LOW -> unusable, so an athlete could run a css_400_200 (which
has NO automatic FIT extraction) and the system would still refuse to use the
result. Naming the protocol moves the row out of ``_LOW_TRUST_SOURCES``, which is
what restores usability; ProtocolQuality.ACCEPTABLE then carries it to HIGH.

These tests pin both directions: the new capability, and the fact that a bare
declaration behaves exactly as it always did.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.config import (
    CANONICAL_TEST_PROTOCOL_IDS,
    DECLARABLE_TEST_PROTOCOLS,
)
from traen.analytics.threshold_state.declare import (
    record_declared_candidate,
    validate_declared_protocol,
)
from traen.analytics.threshold_state.models import ConfidenceLevel, RetestConditions, SelectionStatus
from traen.analytics.threshold_state.service import SPORT_ANCHORS, get_threshold_state
from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.db.session import open_session


def _state_for(session, sport: AnchorSport, anchor: AnchorId):
    """(authoritative anchor, confidence) for one anchor, via the sanctioned pipeline."""
    result = get_threshold_state(
        sports=[sport],
        anchor_ids=[anchor],
        anchor_families=None,
        as_of=datetime.now(),
        include_candidates=True,
        max_candidates_per_anchor=5,
        include_stale_candidates=False,
        session=session,
    )
    state = result.sport_states[sport]
    a = next(x for x in state.interpretation.authoritative_anchors if x.anchor_id == anchor)
    c = next(x for x in state.confidence.per_anchor if x.anchor_id == anchor)
    return a, c


# ── the gap this closes ──────────────────────────────────────────────────────


def test_declared_css_protocol_result_can_set_zones(db_session):
    """The headline case: css_400_200 has no automatic extraction, so the
    declaration is the only route — and it must produce a usable anchor."""
    record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.SWIMMING,
        anchor_id=AnchorId.CSS,
        value=1.05,
        source_date=date.today(),
        protocol_id="css_400_200",
    )
    db_session.commit()

    anchor, conf = _state_for(db_session, AnchorSport.SWIMMING, AnchorId.CSS)
    assert anchor.source_type == CandidateSourceType.PROTOCOL_TEST
    assert anchor.selection_status == SelectionStatus.AUTHORITATIVE
    assert conf.confidence_level == ConfidenceLevel.HIGH
    assert conf.usable_for_zone_setting is True
    assert conf.usable_for_session_targeting is True


def test_declared_css_reaches_the_zone_projection(db_session):
    """Not just 'usable' in the abstract — swim pace zones actually materialise."""
    from traen.analytics.zones_view import ZoneMetricType, ZoneSport, get_current_training_zones

    assert get_current_training_zones(db_session, sport="swim") == {}

    record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.SWIMMING,
        anchor_id=AnchorId.CSS,
        value=1.05,
        source_date=date.today(),
        protocol_id="css_400_200",
    )
    db_session.commit()

    zones = get_current_training_zones(db_session, sport="swim")
    assert (ZoneSport.SWIM, ZoneMetricType.PACE) in zones


def test_bare_declaration_is_unchanged_and_still_unusable(db_session):
    """No protocol -> today's behaviour, plus the #138 conditions block every declaration carries."""
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.SWIMMING,
        anchor_id=AnchorId.CSS,
        value=1.05,
        source_date=date.today(),
    )
    db_session.commit()

    assert candidate.source_type == CandidateSourceType.MANUAL_ENTRY
    assert candidate.protocol_quality == ProtocolQuality.UNKNOWN
    assert candidate.derivation_method == "athlete declaration (bare number)"
    assert candidate.evidence_ref == {
        "declared_via": "test_fixture",
        "conditions": RetestConditions.undeclared().model_dump(mode="json"),
    }
    assert candidate.evidence_summary == "athlete-declared css (bare number)"

    anchor, conf = _state_for(db_session, AnchorSport.SWIMMING, AnchorId.CSS)
    assert anchor.selection_status == SelectionStatus.PROVISIONAL
    assert conf.confidence_level == ConfidenceLevel.LOW
    assert conf.usable_for_zone_setting is False


def test_a_typed_in_protocol_result_leaves_every_condition_to_the_athlete(db_session):
    """#138: no activity behind it, so nothing can be read — every axis is not_declared, by name."""
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=250.0,
        source_date=date.today(),
        protocol_id="ftp_20min",
    )
    db_session.commit()

    block = candidate.evidence_ref["conditions"]
    axes = ("setting", "pool_length_m", "device", "course")
    assert block["absent"] == {axis: "not_declared" for axis in axes}
    assert all(block[axis] is None for axis in axes)
    assert block["temp_c"] is None


def test_bare_declaration_note_still_replaces_the_summary(db_session):
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=250.0,
        source_date=date.today(),
        note="coach gave this number",
    )
    assert candidate.evidence_summary == "coach gave this number"


# ── provenance stays legible ─────────────────────────────────────────────────


def test_protocol_declaration_still_reads_as_self_reported(db_session):
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=262.0,
        source_date=date.today(),
        protocol_id="ftp_20min",
    )
    db_session.commit()

    assert candidate.source_type == CandidateSourceType.PROTOCOL_TEST
    assert candidate.protocol_quality == ProtocolQuality.ACCEPTABLE
    # A later reader must be able to tell this from a parsed FIT — in words...
    assert "self-reported" in candidate.derivation_method
    assert "self-reported" in candidate.evidence_summary
    assert "not verified from device data" in candidate.evidence_summary
    # ...and in code.
    assert candidate.evidence_ref["self_reported"] is True
    assert candidate.evidence_ref["test_protocol_id"] == "ftp_20min"


def test_long_note_cannot_push_the_provenance_clause_out(db_session):
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=262.0,
        source_date=date.today(),
        note="x" * 900,
        protocol_id="ftp_20min",
    )
    assert len(candidate.evidence_summary) <= 500  # the column's limit
    assert candidate.evidence_summary.startswith("self-reported ftp_20min result")


# ── sport / anchor / protocol must agree ─────────────────────────────────────


def test_css_protocol_rejected_on_an_ftp_declaration(db_session):
    with pytest.raises(ValueError, match="is a swim protocol, not bike"):
        record_declared_candidate(
            db_session, via="test_fixture",
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=250.0,
            source_date=date.today(),
            protocol_id="css_400_200",
        )


def test_right_sport_wrong_anchor_rejected():
    with pytest.raises(ValueError, match="does not measure critical_power"):
        validate_declared_protocol(AnchorSport.CYCLING, AnchorId.CRITICAL_POWER, "ftp_20min")


def test_unknown_protocol_id_rejected_with_the_sport_s_choices():
    with pytest.raises(ValueError, match="unknown test protocol"):
        validate_declared_protocol(AnchorSport.SWIMMING, AnchorId.CSS, "css_test")
    with pytest.raises(ValueError, match="css_400_200"):
        validate_declared_protocol(AnchorSport.SWIMMING, AnchorId.CSS, "css_test")


def test_a_rejected_protocol_writes_nothing(db_session):
    with pytest.raises(ValueError):
        record_declared_candidate(
            db_session, via="test_fixture",
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=250.0,
            source_date=date.today(),
            protocol_id="css_400_200",
        )
    assert db_session.query(ThresholdAnchorCandidate).count() == 0


def test_a_secondary_anchor_rides_along_only_when_the_same_fit_produces_it():
    """W'/D' fall out of the CP/CS regression, so they are declarable from those
    protocols. An anchor the effort only *observes* is not."""
    validate_declared_protocol(AnchorSport.CYCLING, AnchorId.W_PRIME, "cp_multi_trial")
    validate_declared_protocol(AnchorSport.RUNNING, AnchorId.D_PRIME, "cs_multi_trial")
    with pytest.raises(ValueError, match="does not measure hr_max_bike"):
        validate_declared_protocol(AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING, "ftp_ramp")


def test_lthr_rides_only_on_the_two_sustained_time_trials():
    """The stacking-rule relaxation is narrow: one session may resolve two anchors,
    but only the protocols with a validated LTHR window carry it. A ramp or an
    interval set has no steady window, so no LTHR."""
    lthr = {AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING}
    carriers = {pid for pid, (_, anchors) in DECLARABLE_TEST_PROTOCOLS.items() if anchors & lthr}
    assert carriers == {"ftp_20min", "threshold_pace_30min"}
    with pytest.raises(ValueError, match="does not measure lthr_bike"):
        validate_declared_protocol(AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, "ftp_ramp")


def test_a_typed_in_lthr_is_refused_even_with_the_protocol_named(db_session):
    """Owner decision: "we only trust real data from strap". Opening LTHR in
    DECLARABLE_TEST_PROTOCOLS must not let a reported HR number set zones — the
    reviewed path is the only way in."""
    with pytest.raises(ValueError, match="only be declared from a reviewed activity"):
        record_declared_candidate(
            db_session, via="test_fixture",
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.LTHR_CYCLING,
            value=170.0,
            source_date=date.today(),
            protocol_id="ftp_20min",
        )
    assert db_session.query(ThresholdAnchorCandidate).count() == 0


def test_activity_id_without_a_protocol_is_refused(db_session):
    with pytest.raises(ValueError, match="needs the protocol"):
        record_declared_candidate(
            db_session, via="test_fixture",
            sport=AnchorSport.CYCLING,
            anchor_id=AnchorId.FTP,
            value=250.0,
            source_date=date.today(),
            activity_id="deadbeef",
        )


def test_every_canonical_protocol_has_somewhere_for_its_result_to_go():
    """A protocol a session can prescribe must have a destination for its result.

    **Refined by gap 6 (2026-08-02 review), and the refinement is the point.** The
    original rule was `declarable == canonical`, whose rationale was "or the
    athlete does the test with nowhere to put the number". That rationale is
    satisfied by more than one destination:

    - a DECLARATION, for a result the athlete computes (a fitted CP from a whole
      battery, a CSS from two timed swims);
    - a TRIAL of a battery (`plan/test_protocols.BATTERY_TRIALS`), whose review
      fits the battery-level anchors from the trial activities.

    The per-trial battery ids take the second route and deliberately NOT the
    first. Listing `cp_multi_trial_3min` as declaring {critical_power, w_prime}
    let ONE three-minute effort declare a fitted two-parameter model — and one
    point cannot identify a two-parameter model at all. The fitted result is
    declared against the battery-level id once the battery is complete.

    The two durability protocols had a third destination, a capability observation
    (`capability/derive.PROTOCOL_ANCHOR`), which left with the capability ledger in
    WP30; with nothing reading their result they were retired in WP42, so no orphan is left.
    """
    from traen.plan.test_protocols import BATTERY_TRIALS

    trials = {trial for battery in BATTERY_TRIALS.values() for trial in battery}
    has_destination = set(DECLARABLE_TEST_PROTOCOLS) | trials
    orphans = sorted(set(CANONICAL_TEST_PROTOCOL_IDS) - has_destination)
    assert orphans == [], (
        f"prescribable with nowhere to put the result: {orphans}"
    )


def test_a_single_battery_trial_cannot_declare_a_fitted_result():
    """CP and W' are the slope and intercept of a regression over several durations."""
    for trial in (
        "cp_multi_trial_3min",
        "cp_multi_trial_5min",
        "cp_multi_trial_12min",
        "cs_multi_trial_1000m",
        "cs_multi_trial_1609m",
        "cs_multi_trial_3000m",
    ):
        assert trial in CANONICAL_TEST_PROTOCOL_IDS, f"{trial} must stay prescribable"
        assert trial not in DECLARABLE_TEST_PROTOCOLS, f"{trial} must not declare a fitted result"
    # The battery-level ids are where a fitted result is declared.
    assert "cp_multi_trial" in DECLARABLE_TEST_PROTOCOLS
    assert "cs_multi_trial" in DECLARABLE_TEST_PROTOCOLS


def test_every_mapped_anchor_belongs_to_its_mapped_sport():
    for protocol_id, (sport, anchors) in DECLARABLE_TEST_PROTOCOLS.items():
        for anchor in anchors:
            assert anchor in SPORT_ANCHORS[sport], f"{protocol_id} -> {anchor.value} is not a {sport.value} anchor"


# ── what a self-report still does NOT do ─────────────────────────────────────


def _seed(session, value: float, **kw):
    kw = {"evidence_ref": {"fixture": True}} | kw
    add_candidate(session, AnchorSport.CYCLING, AnchorId.FTP, value, "W", date.today(), derivation_method="fixture",
                  evidence_summary="fixture", **kw)


def test_lab_test_still_outranks_a_declared_protocol_result(db_session):
    """Deliberate: a self-report earns usability, not supremacy. SOURCE_TIER keeps
    LAB_TEST above PROTOCOL_TEST and the hierarchy inversion stays race-only."""
    _seed(
        db_session,
        value=240.0,
        source_type=CandidateSourceType.LAB_TEST,
        protocol_quality=ProtocolQuality.HIGH,
    )
    record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=290.0,
        source_date=date.today(),
        protocol_id="ftp_20min",
    )
    db_session.commit()

    anchor, _ = _state_for(db_session, AnchorSport.CYCLING, AnchorId.FTP)
    assert anchor.source_type == CandidateSourceType.LAB_TEST
    assert anchor.value == 240.0


def test_device_verified_extraction_outranks_a_same_day_self_report(db_session):
    """The rank key sorts on -supporting_efforts_count, so leaving a declaration's
    count None is load-bearing: an automatic FIT extraction of the same protocol,
    same day, stays ahead of the athlete's typed-in number."""
    _seed(
        db_session,
        value=248.0,
        source_type=CandidateSourceType.PROTOCOL_TEST,
        protocol_quality=ProtocolQuality.UNKNOWN,
        supporting_efforts_count=1,
        # The extraction names its protocol and its recording, as `candidates._candidate_on` writes it.
        evidence_ref={"test_protocol_id": "ftp_20min", "activity_id": "fixture-activity"},
    )
    record_declared_candidate(
        db_session, via="test_fixture",
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        value=260.0,
        source_date=date.today(),
        protocol_id="ftp_20min",
    )
    db_session.commit()

    anchor, _ = _state_for(db_session, AnchorSport.CYCLING, AnchorId.FTP)
    assert anchor.value == 248.0


# ── a replay is one declaration (MCP pivot WP4) ──────────────────────────────


def _declare_ftp(session, **kw):
    args = {"sport": AnchorSport.CYCLING, "anchor_id": AnchorId.FTP, "value": 262.0,
            "source_date": date.today(), "protocol_id": "ftp_20min"} | kw
    return record_declared_candidate(session, via="test_fixture", **args)


def test_a_replayed_declaration_returns_the_row_on_file_and_writes_nothing(db_session):
    """A retried call used to insert a copy, and the copy then counted as a second
    trustworthy candidate agreeing with the first. The note is not the statement."""
    first, first_replayed = _declare_ftp(db_session, note="20-min test on the trainer")
    db_session.commit()
    again, replayed = _declare_ftp(db_session, note="the same test, told again")
    db_session.commit()

    assert (first_replayed, replayed) == (False, True)
    assert again.id == first.id
    assert db_session.query(ThresholdAnchorCandidate).count() == 1


def test_a_replay_queues_nothing_for_rescoring(db_session):
    """The first declaration re-queues the sport's recent Garmin rows; its replay must not
    re-queue them again — that is the whole re-parse the 180-day window exists to bound."""
    from datetime import timedelta, timezone

    from traen.db.models import ActivityResult, RawActivity
    from traen.enums import SportType

    raw = RawActivity(provider="garmin", provider_activity_id="recent-ride", raw_data={}, generated_by="test",
                      processed=True)
    db_session.add(raw)
    db_session.flush()
    db_session.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.BIKE, duration_minutes=60,
                                  started_at=datetime.now(timezone.utc) - timedelta(days=3), generated_by="test"))
    db_session.commit()

    _declare_ftp(db_session)
    db_session.commit()
    db_session.refresh(raw)
    assert raw.processed is False
    raw.processed = True  # the sync re-scored it
    db_session.commit()

    _, replayed = _declare_ftp(db_session)
    db_session.commit()
    db_session.refresh(raw)
    assert replayed is True and raw.processed is True


@pytest.mark.parametrize("change", [
    {"value": 263.0},
    {"source_date": date(2026, 9, 1)},
    {"protocol_id": None},
    {"protocol_id": "ftp_ramp"},
])
def test_a_changed_value_date_or_protocol_is_a_new_declaration(db_session, change):
    _declare_ftp(db_session)
    _, replayed = _declare_ftp(db_session, **change)
    assert replayed is False
    assert db_session.query(ThresholdAnchorCandidate).count() == 2


def test_a_reviewed_replay_is_known_by_its_activity_key_not_its_analytics_id():
    """The analytics id a declaration names is re-minted by the next transform — which the
    declaration itself queues — so the activity's durable key is what makes it the same
    evidence. A row written before the keys were stored compares by the ids it holds."""
    from traen.analytics.threshold_state.declare import _same_statement

    stored = {"declared_via": "traen_cli", "test_protocol_id": "ftp_20min", "self_reported": False,
              "activity_id": "11111111-1111-1111-1111-111111111111", "activity_keys": ["garmin-1"]}
    retransformed = stored | {"activity_id": "22222222-2222-2222-2222-222222222222"}
    assert _same_statement(stored, retransformed)
    assert not _same_statement(stored, retransformed | {"activity_keys": ["garmin-2"]})
    assert not _same_statement(stored, stored | {"self_reported": True})

    legacy = {k: v for k, v in stored.items() if k != "activity_keys"}
    assert _same_statement(legacy, stored)
    assert not _same_statement(legacy, retransformed)
    # An imported row is never a declaration's replay.
    assert not _same_statement({"source": "legacy"}, {"declared_via": "traen_cli"})
    # The channel is the row's provenance, not its identity: a repeat through the other adapter
    # (`mcp`, `cli`, or a row stamped `traen_cli` before WP42) is the same statement (O6).
    assert _same_statement(stored, stored | {"declared_via": "mcp"})
    assert _same_statement(stored | {"declared_via": "cli"}, stored | {"declared_via": "mcp"})


# ── a same-day correction stands, on every read (WP4 review, F1 and F2) ──────


def _selected_ftp(session) -> float | None:
    """The FTP the pipeline selects at the end of the athlete's today."""
    from traen.analytics.zones_view import normalise_as_of

    result = get_threshold_state(
        sports=[AnchorSport.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None,
        as_of=normalise_as_of(None), include_candidates=False,
        max_candidates_per_anchor=5, include_stale_candidates=False, session=session,
        include_execution_flags=False,
    )
    [anchor] = result.sport_states[AnchorSport.CYCLING].interpretation.authoritative_anchors
    return anchor.value


def test_a_same_day_correction_is_selected_on_every_read_path(db_session):
    """Two ftp_20min results declared the same day tie on every rank component, so the order
    the stored read hands them over decides. The SQL read and the request memo's in-memory
    read used to order them differently: declare_threshold's read-back said 260 W while
    thresholds and every zone read served 250 W. The later declaration stands, on both."""
    from traen.memo import analytics_memo

    _declare_ftp(db_session, value=250.0)
    db_session.commit()
    _declare_ftp(db_session, value=260.0)
    db_session.commit()

    assert _selected_ftp(db_session) == 260.0
    with analytics_memo():
        assert _selected_ftp(db_session) == 260.0


def test_a_correction_back_to_an_earlier_value_is_recorded_and_stands(db_session):
    """"250", "no, 260", "sorry, 250 after all" is three statements. The third matches the
    first row's key, but it is not a replay: the latest statement of that evidence is 260,
    so it is recorded — and selected — rather than swallowed as already on file."""
    first, _ = _declare_ftp(db_session, value=250.0)
    db_session.commit()
    _declare_ftp(db_session, value=260.0)
    db_session.commit()
    back, replayed = _declare_ftp(db_session, value=250.0)
    db_session.commit()

    assert replayed is False and back.id != first.id
    assert _selected_ftp(db_session) == 250.0
    # ...and a retry of that last call is a replay again.
    again, replayed = _declare_ftp(db_session, value=250.0)
    db_session.commit()
    assert replayed is True and again.id == back.id
    assert db_session.query(ThresholdAnchorCandidate).count() == 3


def test_an_overlapping_replay_waits_for_the_first_and_is_recognised():
    """Two calls in flight at once (WP4 review, F3): without serialization both read nothing
    and both insert. The second now waits on the anchor's declaration lock — here it gives
    up after a short lock timeout, which is the proof it waited — and once the first has
    committed, the same declaration is a replay."""
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    with open_session() as first:
        _declare_ftp(first)  # holds the lock until this transaction ends
        with pytest.raises(OperationalError) as waited, open_session() as second:
            second.execute(text("SET LOCAL lock_timeout = '300ms'"))
            _declare_ftp(second)
        assert waited.value.orig.sqlstate == "55P03"  # lock_not_available
    with open_session() as third:
        _, replayed = _declare_ftp(third)
        count = third.query(ThresholdAnchorCandidate).count()
    assert replayed is True and count == 1
