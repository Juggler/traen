"""WORKLOG D252: retests for an LTHR and an LT1, one action per protocol, and the lookback notice.

The LT1 anchors age on the upper anchors' bands (42 / 98 / 168 days, E-S245) and are retested once
stale; an LTHR, which never goes stale inside the 365-day lookback, is retested once aging (day 183,
E-S248); a protocol that resolves two due anchors is one action naming both; and a selected anchor
with nothing newer says, in the 30 days before it, the day it leaves the lookback (both run anchors
of 2026-03-10 leave on 2027-03-11), on the athlete's calendar on either side of UTC.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.actions import build_action_flags, merge_due_retests
from traen.analytics.threshold_state.candidates import _staleness_band_for
from traen.analytics.threshold_state.config import TALK_TEST_RULE
from traen.analytics.threshold_state.horizon import lookback_leaves_on, read_day
from traen.analytics.threshold_state.models import (
    ActionPriority,
    ActionType,
    AnchorConfidence,
    AnchorId,
    AnchorSport,
    AuthoritativeAnchor,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.view import action_flag_rows
from traen.analytics.zones_view import normalise_as_of
from traen.db.models import CandidateSourceType, ProtocolQuality
from traen.timezone import use_athlete_zone

RUN = AnchorSport.RUNNING
TESTED = date(2026, 3, 10)


def _actions(session, day: date, sport: AnchorSport = RUN) -> list[dict]:
    """The `thresholds` read's actions on athlete-local ``day``: its targeting and stale passes."""
    as_of = normalise_as_of(day)

    def read(stale: bool):
        return get_threshold_state(
            sports=[sport], anchor_ids=None, anchor_families=None, as_of=as_of, include_candidates=False,
            max_candidates_per_anchor=5, include_stale_candidates=stale, session=session,
            include_execution_flags=False,
        )

    return action_flag_rows(read(False), read(True))


def _retests(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["type"] == "retest_recommended"]


def _run_test(session, day: date, *, protocol: str = "threshold_pace_30min", lthr: bool = True) -> None:
    """A threshold-pace test on ``day`` (4:15/km), with the LTHR the 30-minute protocol also resolves."""
    add_candidate(session, RUN, AnchorId.THRESHOLD_PACE, 1000 / 255.0, "m/s", day,
                  evidence_ref={"test_protocol_id": protocol})
    if lthr:
        add_candidate(session, RUN, AnchorId.LTHR_RUNNING, 172.0, "bpm", day,
                      evidence_ref={"test_protocol_id": "threshold_pace_30min"})
    session.flush()


# ── the bands ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("anchor", [AnchorId.LT1_POWER, AnchorId.LT1_PACE, AnchorId.LT1_PACE_SWIM])
def test_lt1_ages_on_the_upper_anchors_bands(anchor):
    """Fresh at day 42, aging at 43 and at 98, stale at 99, very stale past 168 (was 56/112/182)."""
    bands = {day: _staleness_band_for(anchor, day) for day in (42, 43, 98, 99, 168, 169)}
    assert bands == {
        42: StalenessBand.FRESH, 43: StalenessBand.AGING, 98: StalenessBand.AGING,
        99: StalenessBand.STALE, 168: StalenessBand.STALE, 169: StalenessBand.VERY_STALE,
    }


def test_an_lt1_is_retested_once_stale_not_while_aging(db_session):
    """A talk test 98 days old asks for nothing; at 99 days it is stale and its retest names the talk test."""
    today = date(2026, 12, 1)
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.LT1_POWER, 214.0, "W", today - timedelta(days=98),
                  evidence_ref={"test_protocol_id": "lt1_power_talk"})
    db_session.flush()
    assert _retests(_actions(db_session, today, AnchorSport.CYCLING)) == []
    (retest,) = _retests(_actions(db_session, today + timedelta(days=1), AnchorSport.CYCLING))
    assert (retest["anchor"], retest["priority"]) == ("lt1_power", "medium")
    # How to run and declare it, before the test (D254): the rule test_review's refusal gives after it.
    assert retest["rationale"] == (
        f"lt1_power (2026-08-25) is stale, 99 days: one lt1_power_talk resolves lt1_power. {TALK_TEST_RULE}"
    )
    assert retest["on_file"] == "214 W (protocol_test, 2026-08-25)"


def test_an_lthr_is_retested_from_day_183_not_182(db_session):
    """An LTHR is aging past 182 days and never stale inside the lookback: its retest is due at 183."""
    today = date(2026, 12, 1)
    add_candidate(db_session, RUN, AnchorId.LTHR_RUNNING, 172.0, "bpm", today - timedelta(days=182),
                  evidence_ref={"test_protocol_id": "threshold_pace_30min"})
    db_session.flush()
    assert _retests(_actions(db_session, today)) == []
    (retest,) = _retests(_actions(db_session, today + timedelta(days=1)))
    assert (retest["anchor"], retest["priority"]) == ("lthr_run", "medium")
    assert retest["rationale"].startswith("lthr_run (2026-06-02) is aging, 183 days")
    assert retest["rationale"].endswith("one threshold_pace_30min resolves lthr_run")
    assert "on_file" not in retest  # the targeting read stands behind an aging LTHR


# ── one action per protocol ──────────────────────────────────────────────────────────────────────


def test_a_stale_pace_and_an_aging_lthr_are_one_threshold_pace_30min(db_session):
    """The pace's staleness retest (from the stale read) and the LTHR's (from the targeting read) are
    one test: one row, about the pace, at the higher priority, naming both, with the pace on file."""
    today = date(2026, 12, 1)
    _run_test(db_session, today - timedelta(days=200))
    (retest,) = _retests(_actions(db_session, today))
    assert (retest["anchor"], retest["priority"]) == ("threshold_pace", "high")
    assert retest["rationale"] == (
        "threshold_pace (2026-05-15) is very stale, 200 days; lthr_run (2026-05-15) is aging, 200 days: "
        "one threshold_pace_30min resolves threshold_pace and lthr_run"
    )
    assert retest["on_file"] == "4:15 min/km (protocol_test, 2026-05-15)"  # the LTHR is still selected


def test_one_test_that_resolves_both_is_named_over_the_pace_s_own(db_session):
    """A pace last tested at 20 minutes beside an aging LTHR: the 30-minute test resolves both."""
    today = date(2026, 12, 1)
    _run_test(db_session, today - timedelta(days=200), protocol="threshold_pace_20min")
    (retest,) = _retests(_actions(db_session, today))
    assert retest["rationale"].endswith("one threshold_pace_30min resolves threshold_pace and lthr_run")


def test_each_sport_keeps_what_is_on_file_for_its_own_retest(db_session):
    """Two sports read at once, each with a pace or power aged past the targeting read: each retest
    row names its own sport's result on file (a per-sport table once replaced the whole map)."""
    today = date(2026, 12, 1)
    tested = today - timedelta(days=200)
    _run_test(db_session, tested, lthr=False)
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", tested,
                  evidence_ref={"test_protocol_id": "ftp_20min"})
    db_session.flush()
    as_of = normalise_as_of(today)

    def read(stale: bool):
        return get_threshold_state(
            sports=[RUN, AnchorSport.CYCLING], anchor_ids=None, anchor_families=None, as_of=as_of,
            include_candidates=False, max_candidates_per_anchor=5, include_stale_candidates=stale,
            session=db_session, include_execution_flags=False,
        )

    on_file = {row["anchor"]: row.get("on_file") for row in _retests(action_flag_rows(read(False), read(True)))}
    assert on_file == {
        "threshold_pace": "4:15 min/km (protocol_test, 2026-05-15)",
        "ftp": "250 W (protocol_test, 2026-05-15)",
    }


def test_a_stale_dfa_alpha1_lt1_is_retested_with_the_talk_test(db_session):
    """A DFA-alpha1 reading is not a test (D253): the retest its staleness calls for is the talk test."""
    today = date(2026, 12, 1)
    add_candidate(db_session, RUN, AnchorId.LT1_PACE, 1000 / 330.0, "m/s", today - timedelta(days=120),
                  source_type=CandidateSourceType.SUBMAX_MODEL, protocol_quality=ProtocolQuality.POOR,
                  evidence_ref={"test_protocol_id": "lt1_pace_dfa", "self_reported": True})
    db_session.flush()
    (retest,) = _retests(_actions(db_session, today))
    assert retest["rationale"].endswith(f"one lt1_pace_talk resolves lt1_pace. {TALK_TEST_RULE}")


def test_merging_keeps_every_other_flag_and_separate_protocols_apart():
    def anchor(aid, band, protocol):
        return AuthoritativeAnchor(
            anchor_id=aid, selection_status=SelectionStatus.AUTHORITATIVE, value=1.0, unit="x",
            staleness_band=band, selection_reason="x", source_date=date(2026, 1, 1), protocol_id=protocol,
        )

    anchors = [
        anchor(AnchorId.FTP, StalenessBand.STALE, "ftp_ramp"),
        anchor(AnchorId.LT1_POWER, StalenessBand.VERY_STALE, "lt1_power_talk"),
    ]
    conf = [AnchorConfidence(anchor_id=a.anchor_id, confidence_level=ConfidenceLevel.LOW,
                             usable_for_zone_setting=False, usable_for_session_targeting=False) for a in anchors]
    flags = build_action_flags(anchors, conf, data_gap_sport="bike")
    merged = merge_due_retests(flags)
    retests = [f for f in merged if f.action_type is ActionType.RETEST_RECOMMENDED]
    assert [(f.protocol_id, f.resolves, f.priority) for f in retests] == [
        ("ftp_ramp", [AnchorId.FTP], ActionPriority.MEDIUM),
        ("lt1_power_talk", [AnchorId.LT1_POWER], ActionPriority.HIGH),
    ]
    # Only the talk test carries its rule.
    assert TALK_TEST_RULE not in retests[0].rationale and retests[1].rationale.endswith(f". {TALK_TEST_RULE}")
    assert merged[0].action_type is ActionType.DATA_GAP


def test_the_talk_rule_prints_once_when_both_lt1s_are_due():
    """A due bike and run LT1 are two talk retests in one read; the rule rides on the first only."""
    from traen.analytics.threshold_state.view import TALK_RULE_AGAIN, _talk_rule_once

    rows = _talk_rule_once([
        {"rationale": f"lt1_power is stale: one lt1_power_talk resolves lt1_power. {TALK_TEST_RULE}"},
        {"rationale": "ftp is stale: one ftp_ramp resolves ftp"},
        {"rationale": f"lt1_pace is stale: one lt1_pace_talk resolves lt1_pace. {TALK_TEST_RULE}"},
    ])
    assert rows[0]["rationale"].endswith(f". {TALK_TEST_RULE}")
    assert rows[1]["rationale"] == "ftp is stale: one ftp_ramp resolves ftp"
    assert rows[2]["rationale"] == f"lt1_pace is stale: one lt1_pace_talk resolves lt1_pace{TALK_RULE_AGAIN}"


# ── the lookback notice ──────────────────────────────────────────────────────────────────────────


def test_a_result_leaves_the_lookback_the_day_after_its_365th():
    assert lookback_leaves_on(TESTED) == date(2027, 3, 11)


@pytest.mark.parametrize("zone", ["UTC", "Europe/Copenhagen", "America/Los_Angeles", "Pacific/Auckland"])
def test_the_lookback_notice_starts_2027_02_09_on_either_side_of_utc(db_session, zone):
    """Both run anchors of 2026-03-10 leave the read on 2027-03-11: the notice runs 2027-02-09 to
    2027-03-10 on the athlete's calendar, one row for the one test that resolves both. West of UTC the
    read once projected its day onto UTC's calendar (a day later), so the anchor left a day early."""
    _run_test(db_session, TESTED)
    with use_athlete_zone(zone):
        assert read_day(normalise_as_of(date(2027, 2, 8))) == date(2027, 2, 8)
        before = _retests(_actions(db_session, date(2027, 2, 8)))
        first = _retests(_actions(db_session, date(2027, 2, 9)))
        last = _retests(_actions(db_session, date(2027, 3, 10)))
        gone = _actions(db_session, date(2027, 3, 11))

    assert len(before) == 1 and "lookback" not in before[0]["rationale"]
    for rows in (first, last):
        (retest,) = rows
        assert retest["priority"] == "high"
        assert "threshold_pace (2026-03-10) leaves the 365-day lookback on 2027-03-11 with nothing newer on file" in (
            retest["rationale"]
        )
        assert "lthr_run (2026-03-10) leaves the 365-day lookback on 2027-03-11" in retest["rationale"]
        assert retest["rationale"].endswith("one threshold_pace_30min resolves threshold_pace and lthr_run")
    assert _retests(gone) == []


def test_no_notice_while_something_newer_is_on_file(db_session):
    """A newer pace test is what the anchor holds after 2027-03-11, so only the LTHR, with nothing
    newer, gives notice; the 30-minute test still resolves it."""
    _run_test(db_session, TESTED)
    _run_test(db_session, date(2027, 1, 24), protocol="threshold_pace_20min", lthr=False)
    (retest,) = _retests(_actions(db_session, date(2027, 2, 12)))
    assert retest["anchor"] == "lthr_run"
    assert "threshold_pace" not in retest["rationale"].split(":")[0]
    assert "lthr_run (2026-03-10) leaves the 365-day lookback on 2027-03-11" in retest["rationale"]


def _derived(monkeypatch, anchor: AnchorId, value: float, unit: str, day: date, read_on: date) -> None:
    """A recorded test the pipeline derives from the workouts (``workout_candidates_for_sport``), dated ``day``
    as a read on ``read_on`` sees it: re-derived from the last 90 days on every read, never stored."""
    from traen.analytics.threshold_state import service
    from traen.analytics.threshold_state.models import AnchorCandidate, OutlierStatus

    days = (read_on - day).days
    candidate = AnchorCandidate(
        anchor_id=anchor, value=value, unit=unit, display_value=str(value), display_unit=unit,
        source_type=CandidateSourceType.PROTOCOL_TEST, source_date=day, recency_days=days,
        staleness_band=_staleness_band_for(anchor, days), protocol_quality=ProtocolQuality.HIGH,
        outlier_status=OutlierStatus.NONE, evidence_ref={"test_protocol_id": "threshold_pace_30min"},
    )
    monkeypatch.setattr(service, "workout_candidates_for_sport",
                        lambda *a, **k: [candidate] if days <= 90 else [])


@pytest.mark.parametrize(("derived_on", "notice"), [
    # Read through 2027-02-13, gone before the lab test leaves on 2027-03-11: it holds nothing off.
    (date(2026, 11, 14), True),
    # Still read on 2027-03-11, the day the lab test leaves: the anchor has something newer then.
    (date(2026, 12, 27), False),
])
def test_a_derived_test_holds_a_stored_notice_off_only_while_it_is_still_read(db_session, monkeypatch,
                                                                               derived_on, notice):
    """The code review: a newer derived test silenced the stored row's notice for good, though it leaves on
    its own 90-day clock. A stored lab LTHR outranks it, so the lab test is selected and leaves on
    2027-03-11."""
    read_on = date(2027, 2, 12)
    add_candidate(db_session, RUN, AnchorId.LTHR_RUNNING, 172.0, "bpm", TESTED,
                  source_type=CandidateSourceType.LAB_TEST)
    db_session.flush()
    _derived(monkeypatch, AnchorId.LTHR_RUNNING, 175.0, "bpm", derived_on, read_on)
    rationales = [row["rationale"] for row in _retests(_actions(db_session, read_on))]
    said = any("lthr_run (2026-03-10) leaves the 365-day lookback on 2027-03-11" in r for r in rationales)
    assert said is notice


def test_a_selected_derived_test_gives_no_lookback_notice(db_session, monkeypatch):
    """A derived test is not read for 365 days but for 90: a 365-day notice for it would name a day it never
    reaches. The stored row it outranks is not selected, so it gives none either."""
    read_on = date(2027, 2, 12)
    _run_test(db_session, TESTED, lthr=False)
    _derived(monkeypatch, AnchorId.THRESHOLD_PACE, 1000 / 250.0, "m/s", date(2027, 1, 24), read_on)
    assert not any("lookback" in row["rationale"] for row in _retests(_actions(db_session, read_on)))
