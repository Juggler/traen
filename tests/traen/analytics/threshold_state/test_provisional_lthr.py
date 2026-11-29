"""The provisional LTHR read out of ordinary sessions (audit §2.5).

An athlete with no protocol test used to stay anchorless forever: every session
``unclassified``, every load a per-hour constant. These tests pin the recipe
(``config.PROVISIONAL_LTHR_*``), the emission rule (never when the anchor has
any stored candidate), the selector's dominance for the trustworthy sources,
and the sentence the ``thresholds`` view carries. Direct
``ThresholdAnchorCandidate`` inserts below are sanctioned test seeding only.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import (
    LTHR_AS_OF,
    STEP_S,
    derive_lthr,
    hr_session,
    steady_series,
)
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state import candidates, config, service
from traen.analytics.threshold_state.candidates import (
    ProvisionalLthrEvidence,
    _best_steady_window_mean,
)
from traen.analytics.threshold_state.models import (
    ActionFlag,
    ActionPriority,
    ActionType,
    AnchorCandidate,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.models import AnchorSport as PA
from traen.analytics.threshold_state.selector import select_authoritative
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.view import agent_view, served_zone_rows
from traen.analytics.zones_view import get_current_training_zones
from traen.db.models import (
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
)
from traen.enums import HrSource, SportType
from traen.memo import analytics_memo


def _interval_series(high_bpm: float, low_bpm: float, minutes: int) -> list[float]:
    """2 min on / 2 min off for ``minutes`` — no 20-minute window is steady."""
    out: list[float] = []
    for minute in range(minutes):
        out.extend([high_bpm if (minute // 2) % 2 == 0 else low_bpm] * (60 // STEP_S))
    return out


def _seed_stored(db, anchor_id: AnchorId, value: float, source_type: CandidateSourceType, source_date: date) -> None:
    add_candidate(db, AnchorSport.RUNNING, anchor_id, value, "bpm", source_date, source_type=source_type,
                  protocol_quality=ProtocolQuality.ACCEPTABLE)
    db.flush()


# ── the recipe ───────────────────────────────────────────────────────────────


def test_wrist_only_runner_gets_a_provisional_lthr_running(db_session):
    """Three ordinary wrist-HR runs, each with a steady 20+-minute block, and
    nothing on file: the athlete gets a SUBMAX_MODEL / POOR LTHR_RUNNING equal
    to the median of the three session bests (factor 1.0), dated by the most
    recent contributing session, with the sensor mix and the citation in the
    derivation and the coach's sentence in the summary."""
    hr_session(db_session, days_ago=20, hr=steady_series(168, 25))
    hr_session(db_session, days_ago=12, hr=steady_series(172, 22))
    hr_session(db_session, days_ago=5, hr=steady_series(165, 30), hr_source=HrSource.PAIRED_SENSOR)

    (candidate,) = derive_lthr(db_session)
    assert candidate.anchor_id == AnchorId.LTHR_RUNNING
    assert candidate.source_type == CandidateSourceType.SUBMAX_MODEL
    assert candidate.protocol_quality == ProtocolQuality.POOR
    assert candidate.unit == "bpm"
    assert candidate.value == pytest.approx(168.0 * config.PROVISIONAL_LTHR_FACTOR, abs=0.5)
    assert candidate.display_value == "168" and candidate.display_unit == "bpm"
    assert candidate.source_date == (LTHR_AS_OF - timedelta(days=5)).date()
    assert candidate.staleness_band == StalenessBand.FRESH
    assert candidate.supporting_efforts_count == 3
    assert candidate.outlier_status == OutlierStatus.NONE

    assert candidate.derivation_method is not None
    assert candidate.derivation_method.startswith("provisional: median of top-3 best steady 20-min mean HR x 1")
    assert "wrist_optical 2, paired_sensor 1" in candidate.derivation_method
    assert config.PROVISIONAL_LTHR_CITATION in candidate.derivation_method

    evidence = ProvisionalLthrEvidence.model_validate(candidate.evidence_ref)
    assert evidence.sessions_qualifying == 3 and evidence.sessions_scanned == 3
    assert evidence.session_bests_bpm == sorted(evidence.session_bests_bpm, reverse=True)
    assert [round(b) for b in evidence.session_bests_bpm] == [172, 168, 165]
    assert evidence.hr_sources == {"wrist_optical": 2, "paired_sensor": 1}
    assert evidence.factor == config.PROVISIONAL_LTHR_FACTOR
    assert evidence.unstable is False and evidence.floor_suspected is False
    assert len(evidence.contributing_activity_ids) == 3

    sentence = candidate.evidence_summary or ""
    assert "not a test" in sentence
    assert "for load and session classification, never a zone, a prescription or an export target" in sentence
    assert "test_review" in sentence and "declare_threshold" in sentence


def test_below_the_minimum_number_of_sessions_nothing_is_emitted(db_session):
    for i in range(config.PROVISIONAL_LTHR_MIN_SESSIONS - 1):
        hr_session(db_session, days_ago=5 + i, hr=steady_series(168, 25))
    assert derive_lthr(db_session) == []


def test_interval_sessions_have_no_steady_window_and_do_not_count(db_session):
    """Two steady runs plus one interval run: the interval run's alternating
    HR never gives a 20-minute window under the steadiness bound, so only two
    sessions qualify — below the minimum — and nothing is emitted. Its
    whole-session average would have read as a threshold number."""
    hr_session(db_session, days_ago=20, hr=steady_series(168, 25))
    hr_session(db_session, days_ago=12, hr=steady_series(172, 22))
    hr_session(db_session, days_ago=5, hr=_interval_series(178, 128, 40))
    assert derive_lthr(db_session) == []


def test_best_steady_window_is_the_hardest_steady_twenty_minutes_not_the_session_mean():
    series = steady_series(170, 25)
    best = _best_steady_window_mean(series, step_s=STEP_S)
    assert best == pytest.approx(170.0, abs=0.6)
    assert best > sum(series) / len(series)
    assert _best_steady_window_mean(_interval_series(178, 128, 40), step_s=STEP_S) is None
    assert _best_steady_window_mean(steady_series(170, 25)[: 15 * 60 // STEP_S], step_s=STEP_S) is None


def test_sessions_too_short_without_a_stream_with_a_blocking_anomaly_or_too_old_are_skipped(db_session):
    hr_session(db_session, days_ago=20, hr=steady_series(168, 25))
    hr_session(db_session, days_ago=12, hr=steady_series(172, 22))
    # A 25-minute session, however hard, is below the session floor.
    hr_session(db_session, days_ago=8, hr=steady_series(180, 10), duration_minutes=25)
    # A summary-only row (no stream) has no window to read.
    hr_session(db_session, days_ago=7, hr=steady_series(175, 25), stream=False)
    # The transform saw a sustained HR gap: the HR channel is suspect.
    hr_session(db_session, days_ago=6, hr=steady_series(175, 25), anomalies=["hr_dropouts"])
    # Outside the lookback window.
    hr_session(db_session, days_ago=config.PROVISIONAL_LTHR_LOOKBACK_DAYS + 3, hr=steady_series(175, 25))
    assert derive_lthr(db_session) == []

    # One more ordinary run tips it over the floor — and none of the skipped
    # sessions' numbers appear in the estimate.
    hr_session(db_session, days_ago=3, hr=steady_series(165, 25))
    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(168.0, abs=0.5)
    assert ProvisionalLthrEvidence.model_validate(candidate.evidence_ref).sessions_qualifying == 3


def test_bike_sessions_yield_lthr_cycling_and_swims_never_anything(db_session):
    for days_ago, bpm in ((20, 160), (12, 158), (4, 163)):
        hr_session(db_session, sport=SportType.BIKE, days_ago=days_ago, hr=steady_series(bpm, 25))
    (candidate,) = derive_lthr(db_session, PA.CYCLING)
    assert candidate.anchor_id == AnchorId.LTHR_CYCLING
    assert candidate.value == pytest.approx(160.0, abs=0.5)
    assert derive_lthr(db_session, PA.RUNNING) == []
    assert derive_lthr(db_session, PA.SWIMMING) == []


def test_median_of_the_top_three_is_robust_to_one_hot_day(db_session):
    """Five sessions whose hardest is an outlier (a hot day, an optical
    artefact): the single maximum would be 184; the top-3 median is 170, and the
    spread across the three is reported and flagged as unstable past the MDC."""
    for days_ago, bpm in ((30, 160), (24, 164), (17, 170), (10, 184), (3, 166)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))
    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(170.0, abs=0.5)
    evidence = ProvisionalLthrEvidence.model_validate(candidate.evidence_ref)
    assert [round(b) for b in evidence.session_bests_bpm] == [184, 170, 166]
    assert evidence.spread_bpm > config.PROVISIONAL_LTHR_UNSTABLE_SPREAD_BPM
    assert evidence.unstable is True
    assert "disagree by" in (candidate.evidence_summary or "")


def test_a_floor_well_below_the_highest_hr_seen_is_said_in_the_sentence(db_session):
    """Sessions whose steady blocks sit far below their own peaks (a hill sprint
    inside an easy run): the estimate is still emitted — better than a per-hour
    constant — but the sentence says it is a floor."""
    for days_ago, bpm in ((20, 140), (12, 142), (5, 141)):
        series = steady_series(bpm, 25)
        # A 90-second surge to 185 in the cool-down.
        surge = [185.0] * (90 // STEP_S)
        hr_session(db_session, days_ago=days_ago, hr=series + surge)
    (candidate,) = derive_lthr(db_session)
    evidence = ProvisionalLthrEvidence.model_validate(candidate.evidence_ref)
    assert evidence.peak_60s_hr_bpm == pytest.approx(185.0, abs=0.5)
    assert evidence.fraction_of_peak is not None
    assert evidence.fraction_of_peak < config.PROVISIONAL_LTHR_LOW_FRACTION_OF_PEAK
    assert evidence.floor_suspected is True
    assert "read it as a floor" in (candidate.evidence_summary or "")
    # The peak is over every session SCANNED, not over the three the median was
    # taken from — the sentence has to say the population it actually measured.
    assert f"in the {evidence.sessions_scanned} sessions scanned" in (candidate.evidence_summary or "")


def test_a_full_page_of_interval_and_anomalous_sessions_does_not_crowd_out_the_steady_ones(db_session):
    """The pool is ordered by WHOLE-SESSION mean HR, which interval sessions win.

    Twelve of them — a full `PROVISIONAL_LTHR_SCAN_LIMIT` page, six alternating
    hard/easy and six whose HR channel the transform flagged — all rank above
    the three ordinary steady runs underneath. Reading one page returned
    nothing at all, so the hardest-training athlete in the circle was the one
    the estimate refused. The scan pages on until enough sessions qualify.
    """
    for i in range(6):
        hr_session(db_session, days_ago=30 + i, hr=_interval_series(200, 160, 40))
        hr_session(db_session, days_ago=40 + i, hr=steady_series(190, 25), anomalies=["hr_dropouts"])
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))

    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(168.0, abs=0.5)
    evidence = ProvisionalLthrEvidence.model_validate(candidate.evidence_ref)
    assert evidence.sessions_qualifying == 3
    # Page 1 (the six interval sessions, the six anomalous ones filtered out
    # before their streams were read) plus page 2 (the three steady runs).
    assert evidence.sessions_scanned == 9
    assert [round(b) for b in evidence.session_bests_bpm] == [172, 168, 165]


def test_the_paged_scan_is_bounded(db_session, monkeypatch):
    """Paging is not "read everything": it stops at PROVISIONAL_LTHR_MAX_SCAN.

    The constants are bound into `candidates` at import, so they are patched
    there — the real 12/48 pair would need 51 seeded streams to say the same
    thing. Four sessions with no steady window exhaust the budget and the two
    steady ones below them are never reached; lifting the budget reaches them.
    """
    monkeypatch.setattr(candidates, "PROVISIONAL_LTHR_SCAN_LIMIT", 2)
    monkeypatch.setattr(candidates, "PROVISIONAL_LTHR_MAX_SCAN", 4)
    for i in range(4):
        hr_session(db_session, days_ago=30 + i, hr=_interval_series(200, 160, 40))
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))

    assert derive_lthr(db_session) == []
    monkeypatch.setattr(candidates, "PROVISIONAL_LTHR_MAX_SCAN", 12)
    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(168.0, abs=0.5)


def test_a_strap_is_preferred_over_the_wrist_when_the_athlete_has_three_of_them(db_session):
    """Cadence lock is the artefact this recipe cannot see — a locked wrist trace
    is FLATTER than a real effort, so the steadiness bound admits it, and it
    lands inside the plausible LTHR band. When three qualifying sessions carry a
    paired sensor, the estimate is taken from those alone even though the wrist
    sessions read harder."""
    for days_ago, bpm in ((25, 180), (18, 182), (11, 184)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))
    for days_ago, bpm in ((20, 160), (13, 162), (6, 164)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25), hr_source=HrSource.PAIRED_SENSOR)

    (candidate,) = derive_lthr(db_session)
    assert candidate.value == pytest.approx(162.0, abs=0.5)
    evidence = ProvisionalLthrEvidence.model_validate(candidate.evidence_ref)
    assert evidence.sensor_basis == "paired_sensor"
    assert evidence.hr_sources == {"paired_sensor": 3}
    assert evidence.sessions_qualifying == 6 and candidate.supporting_efforts_count == 3
    assert candidate.source_date == (LTHR_AS_OF - timedelta(days=6)).date()

    # Two straps are not a population: the estimate falls back to every
    # qualifying session, and says so.
    other = derive_lthr(db_session, PA.CYCLING)
    assert other == []
    for days_ago, bpm in ((24, 150), (17, 152)):
        hr_session(db_session, sport=SportType.BIKE, days_ago=days_ago, hr=steady_series(bpm, 25))
    hr_session(
        db_session, sport=SportType.BIKE, days_ago=10, hr=steady_series(170, 25), hr_source=HrSource.PAIRED_SENSOR
    )
    (bike,) = derive_lthr(db_session, PA.CYCLING)
    assert bike.value == pytest.approx(152.0, abs=0.5)
    assert ProvisionalLthrEvidence.model_validate(bike.evidence_ref).sensor_basis == "mixed"


# ── emission and dominance ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "source_type",
    [
        CandidateSourceType.PROTOCOL_TEST,
        CandidateSourceType.LAB_TEST,
        CandidateSourceType.RACE_DERIVED,
    ],
)
def test_any_stored_lthr_candidate_suppresses_the_provisional_one(db_session, source_type):
    """The pipeline hands the deriver the anchors its stored read found; a
    stored LTHR of any source but a bare declaration or a device estimate — a
    test, a race — means the provisional estimate is not emitted at all."""
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))
    _seed_stored(db_session, AnchorId.LTHR_RUNNING, 175.0, source_type, (LTHR_AS_OF - timedelta(days=200)).date())

    result = get_threshold_state(
        sports=[PA.RUNNING],
        anchor_ids=None,
        anchor_families=None,
        as_of=LTHR_AS_OF,
        include_candidates=True,
        max_candidates_per_anchor=5,
        include_stale_candidates=True,
        session=db_session,
    )
    state = result.sport_states[PA.RUNNING]
    sources = {c.source_type for c in state.raw_evidence.candidate_sets[AnchorId.LTHR_RUNNING]}
    assert CandidateSourceType.SUBMAX_MODEL not in sources
    assert sources == {source_type}
    # Direct call, same answer: the exclusion is the deriver's own rule.
    assert derive_lthr(db_session, stored={AnchorId.LTHR_RUNNING}) == []


@pytest.mark.parametrize("source_type", [CandidateSourceType.MANUAL_ENTRY, CandidateSourceType.VENDOR_ESTIMATE])
def test_a_bare_declared_lthr_does_not_suppress_the_provisional_one(db_session, source_type):
    """WP42 (F43, and its science post-review's vendor case): a typed-in number (MANUAL_ENTRY) or a
    device's estimate (VENDOR_ESTIMATE) ranks below the estimate (SUBMAX_MODEL) and is context-only
    for load, so it no longer holds the estimate off: both are candidates, and the estimate is the
    one selected."""
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))
    _seed_stored(db_session, AnchorId.LTHR_RUNNING, 175.0, source_type, (LTHR_AS_OF - timedelta(days=200)).date())

    result = get_threshold_state(
        sports=[PA.RUNNING],
        anchor_ids=None,
        anchor_families=None,
        as_of=LTHR_AS_OF,
        include_candidates=True,
        max_candidates_per_anchor=5,
        include_stale_candidates=True,
        session=db_session,
    )
    state = result.sport_states[PA.RUNNING]
    sources = {c.source_type for c in state.raw_evidence.candidate_sets[AnchorId.LTHR_RUNNING]}
    assert sources == {source_type, CandidateSourceType.SUBMAX_MODEL}
    selected = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.LTHR_RUNNING)
    assert selected.source_type == CandidateSourceType.SUBMAX_MODEL


def test_the_scan_is_skipped_outright_and_memoised_per_day(db_session, monkeypatch):
    """Cost, not just correctness. A sync or retransform resolves anchors as of
    each activity's own DAY, so the pipeline runs once per distinct day (three
    times, for the two threshold passes and the zone sets). An athlete with an
    LTHR on file must therefore pay nothing at all — not even a call that
    returns [] — and one without must pay a single scan per day while a request
    memo is active."""
    calls: list[tuple] = []
    real = service.derive_provisional_lthr_candidates

    def counting(db, sport, as_of, *, stored_anchor_ids, activity_horizon=None):
        calls.append((sport, as_of))
        return real(db, sport, as_of, stored_anchor_ids=stored_anchor_ids, activity_horizon=activity_horizon)

    monkeypatch.setattr(service, "derive_provisional_lthr_candidates", counting)

    def read(sport, as_of):
        return get_threshold_state(
            sports=[sport],
            anchor_ids=None,
            anchor_families=None,
            as_of=as_of,
            include_candidates=False,
            max_candidates_per_anchor=5,
            include_stale_candidates=False,
            session=db_session,
        )

    days = [LTHR_AS_OF - timedelta(days=d) for d in (1, 2, 3)]
    # Dated before every day read: a candidate the read's own `as_of` predates
    # is not on file YET, and that day's scan runs — which is the point of
    # resolving anchors per activity day.
    _seed_stored(db_session, AnchorId.LTHR_RUNNING, 175.0, CandidateSourceType.PROTOCOL_TEST,
                 (LTHR_AS_OF - timedelta(days=30)).date())
    with analytics_memo():
        for day in days:
            read(PA.RUNNING, day)
    assert calls == []

    # Cycling has nothing on file: one scan per (sport, day), however many
    # consumers ask for that day inside the one memo.
    with analytics_memo():
        for day in days:
            read(PA.CYCLING, day)
            read(PA.CYCLING, day)
    assert calls == [(PA.CYCLING, day) for day in days]


def test_a_stored_candidate_for_another_anchor_does_not_suppress_it(db_session):
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))
    (candidate,) = derive_lthr(db_session, stored={AnchorId.THRESHOLD_PACE, AnchorId.HR_MAX_RUNNING})
    assert candidate.anchor_id == AnchorId.LTHR_RUNNING


def _lthr_band(days: int) -> StalenessBand:
    # STALENESS_BANDS[LTHR_*] == (182, 365, None): never very stale.
    if days <= 42:
        return StalenessBand.FRESH
    return StalenessBand.AGING if days <= 70 else StalenessBand.STALE


def _candidate(source_type, value, days, **overrides) -> AnchorCandidate:
    base = dict(
        anchor_id=AnchorId.LTHR_RUNNING,
        value=value,
        unit="bpm",
        display_value=str(round(value)),
        display_unit="bpm",
        source_type=source_type,
        source_date=(LTHR_AS_OF - timedelta(days=days)).date(),
        recency_days=days,
        staleness_band=_lthr_band(days),
        protocol_quality=ProtocolQuality.ACCEPTABLE,
        outlier_status=OutlierStatus.NONE,
        sport_specificity_ok=True,
    )
    base.update(overrides)
    return AnchorCandidate(**base)


@pytest.mark.parametrize(
    "trusted",
    [CandidateSourceType.PROTOCOL_TEST, CandidateSourceType.LAB_TEST, CandidateSourceType.RACE_DERIVED],
)
def test_selector_never_lets_a_fresher_provisional_outrank_a_trustworthy_source(trusted):
    """Belt and braces: even if a SUBMAX_MODEL LTHR reached the selector beside
    a trustworthy candidate, the source tier ranks it below — fresher, more
    efforts and a higher value notwithstanding."""
    provisional = _candidate(
        CandidateSourceType.SUBMAX_MODEL, 182.0, 3, protocol_quality=ProtocolQuality.POOR, supporting_efforts_count=12
    )
    test = _candidate(trusted, 171.0, 60, supporting_efforts_count=1)
    selected = select_authoritative(AnchorId.LTHR_RUNNING, [provisional, test], LTHR_AS_OF)
    assert selected.source_type == trusted
    assert selected.value == 171.0
    assert selected.selection_status == SelectionStatus.AUTHORITATIVE


# ── what the pipeline and the thresholds view say ───────────────────────────


def test_pipeline_selects_it_provisional_low_unusable_with_the_sentence_on_the_anchor(db_session):
    for days_ago, bpm in ((20, 168), (12, 172), (5, 165)):
        hr_session(db_session, days_ago=days_ago, hr=steady_series(bpm, 25))

    result = get_threshold_state(
        sports=[PA.RUNNING],
        anchor_ids=None,
        anchor_families=None,
        as_of=LTHR_AS_OF,
        include_candidates=True,
        max_candidates_per_anchor=5,
        include_stale_candidates=False,
        session=db_session,
    )
    state = result.sport_states[PA.RUNNING]
    anchor = next(a for a in state.interpretation.authoritative_anchors if a.anchor_id == AnchorId.LTHR_RUNNING)
    confidence = next(c for c in state.confidence.per_anchor if c.anchor_id == AnchorId.LTHR_RUNNING)
    assert anchor.selection_status == SelectionStatus.PROVISIONAL
    assert anchor.source_type == CandidateSourceType.SUBMAX_MODEL
    assert anchor.value == pytest.approx(168.0, abs=0.5)
    assert anchor.selection_reason.startswith("best available source is submax_model: provisional LTHR estimated")
    assert confidence.confidence_level == ConfidenceLevel.LOW
    assert confidence.usable_for_zone_setting is False
    assert confidence.usable_for_session_targeting is False
    assert "best source is submax_model" in confidence.limiting_factors
    # No usable anchor: no served run zone carries a number, the zone use-cases are empty.
    run_zones = served_zone_rows(get_current_training_zones(db_session, as_of=LTHR_AS_OF), ["run"])
    assert run_zones and all(row["anchor"] is None for row in run_zones)
    assert all(r.recommended_anchor is None for r in state.interpretation.recommended_anchor_by_use_case)
    # The stored-row data gap still fires — the coach is still told to test.
    assert state.interpretation.action_flags[-1] == ActionFlag(
        action_type=ActionType.DATA_GAP,
        priority=ActionPriority.HIGH,
        about_anchor=None,
        rationale="no candidates in last 120 days for run",
    )

    view = agent_view(result)
    (row,) = [r for r in view["anchors"] if r["anchor_id"] == "lthr_run"]
    assert row["status"] == "provisional" and row["confidence"] == "low"
    assert row["usable_zones"] == "false" and row["usable_targeting"] == "false"
    assert row["source_type"] == "submax_model"
    assert "never a zone, a prescription or an export target" in row["selection_reason"]
    assert "lthr_run" not in view["unsupported"]["run"]
