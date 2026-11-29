"""The horizon an activity is scored at (``horizon.scoring_horizon``, E-S185).

Scoring day D reads the activity-derived candidates only from activities started before the local midnight
that opens D, while a stored candidate dated D still counts and every recency is counted on D. These pin
both halves at the pipeline: an east-of-UTC declaration dated D (where that midnight is still D - 1 on UTC's
calendar), and a hard session on D left out of its own provisional-LTHR pool. Direct
``ThresholdAnchorCandidate`` inserts are sanctioned test seeding only; dates and numbers are invented.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import (
    LTHR_AS_OF,
    hr_session,
    protocol_activity,
    seed_wrist_runs,
    steady_series,
)
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.threshold_state.candidates import derive_provisional_lthr_candidates, derive_workout_candidates
from traen.analytics.threshold_state.models import AnchorSport as PA
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.zones_view import build_threshold_dict, normalise_as_of, scoring_horizon
from traen.db.models import AnchorId, AnchorSport, CandidateSourceType
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.timezone import use_athlete_zone

#: A winter Thursday: Berlin is UTC+1, so the midnight that opens it is 23:00 UTC the day before.
BERLIN_DAY = date(2026, 1, 15)


def _ftp_candidates(db, as_of) -> list:
    state = get_threshold_state(
        sports=[PA.CYCLING], anchor_ids=[AnchorId.FTP], anchor_families=None,
        as_of=normalise_as_of(as_of), activity_horizon=getattr(as_of, "activity_horizon", None),
        include_candidates=True, max_candidates_per_anchor=5, include_stale_candidates=True, session=db,
    )
    return state.sport_states[PA.CYCLING].raw_evidence.candidate_sets.get(AnchorId.FTP, [])


def test_the_two_instants_come_from_the_day_east_of_utc():
    """Berlin in winter: the day ends at 22:59:59.999999 UTC on D, as a read of the threshold now ends it,
    and the activity evidence ends the microsecond before 23:00 UTC on D - 1."""
    with use_athlete_zone("Europe/Berlin"):
        scored = scoring_horizon(BERLIN_DAY)
        assert scored.as_of == normalise_as_of(BERLIN_DAY) == datetime(2026, 1, 15, 22, 59, 59, 999999)
        assert scored.activity_horizon == datetime(2026, 1, 14, 22, 59, 59, 999999)
        assert scored.activity_horizon.date() == date(2026, 1, 14)  # why the day is never read back off it


def test_the_day_a_clock_change_opens_ends_an_hour_earlier_in_utc():
    """Berlin's spring change (2026-03-29, UTC+1 to UTC+2): the day opens at 23:00 UTC on the 28th and
    ends at 22:00 UTC on the 29th, so each instant takes its own date's offset."""
    with use_athlete_zone("Europe/Berlin"):
        scored = scoring_horizon(date(2026, 3, 29))
        assert scored.activity_horizon == datetime(2026, 3, 28, 22, 59, 59, 999999)
        assert scored.as_of == datetime(2026, 3, 29, 21, 59, 59, 999999)


@pytest.mark.parametrize(("zone", "started", "absent_on", "present_on"), [
    # 00:30 in Berlin on D is 23:30 UTC on D - 1: the test belongs to D, so D + 1 reads it, D does not.
    ("Europe/Berlin", datetime(2026, 1, 14, 23, 30), BERLIN_DAY, BERLIN_DAY + timedelta(days=1)),
    # 23:30 in Berlin on D - 1 is 22:30 UTC on D - 1: before D, so D reads it.
    ("Europe/Berlin", datetime(2026, 1, 14, 22, 30), None, BERLIN_DAY),
    # 21:00 in New York on D - 1 is 02:00 UTC on D: still before D on the athlete's calendar.
    ("America/New_York", datetime(2026, 1, 15, 2, 0), None, BERLIN_DAY),
], ids=["berlin 00:30 on D", "berlin 23:30 the evening before", "new york 21:00 the evening before"])
def test_a_protocol_test_counts_from_the_athletes_next_local_day(db_session, zone, started, absent_on, present_on):
    """A planned ftp_20min (20 min at 300 W, FTP 285 W) is evidence for the days after its own local day,
    on either side of UTC: the athlete's midnight decides, never UTC's."""
    with use_athlete_zone(zone):
        protocol_activity(db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
                          channel="power", main_value=300, started_at=started)
        db_session.flush()

        def tested(day):
            return [c.value for c in _ftp_candidates(db_session, scoring_horizon(day))
                    if c.source_type == CandidateSourceType.PROTOCOL_TEST]

        if absent_on is not None:
            assert tested(absent_on) == []
        assert tested(present_on) == [pytest.approx(285.0)]


def test_two_tests_started_together_tie_on_the_recording_not_the_result_row(db_session):
    """Two ftp_20min readings with the same start (285 and 294.5 W) leave in the order of their recordings'
    ids, higher first, whatever the result rows' ids: a re-transform mints new result ids, and a same-day tie
    the result id broke could select the other test after it. The result ids here run against the raw ids."""
    started = datetime(2026, 4, 1, 17, 0)
    for watts, raw_id, result_id in ((300, "f" * 32, "0" * 32), (310, "1" * 32, "e" * 32)):
        protocol_activity(db_session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
                          channel="power", main_value=watts, started_at=started,
                          raw_id=uuid.UUID(raw_id), activity_id=uuid.UUID(result_id))
    db_session.flush()
    out = derive_workout_candidates(db_session, PA.CYCLING, as_of=datetime(2026, 4, 6))
    assert [c.value for c in out] == [pytest.approx(285.0), pytest.approx(294.5)]


def test_a_declaration_dated_the_day_counts_on_it_east_of_utc(db_session):
    """A UTC+1 athlete's FTP declared on D scores D, and its recency is the one a read of D now gives: the
    stored candidates bound on D's own end, never on the activity horizon's UTC calendar day (D - 1)."""
    with use_athlete_zone("Europe/Berlin"):
        add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 262.0, "W", BERLIN_DAY)
        db_session.flush()
        with analytics_memo():
            scored = _ftp_candidates(db_session, scoring_horizon(BERLIN_DAY))
            now = _ftp_candidates(db_session, BERLIN_DAY)
            served = build_threshold_dict(db_session, as_of=scoring_horizon(BERLIN_DAY), include_stale=True)
            assert served["ftp"] == 262.0
        assert [(c.value, c.source_date) for c in scored] == [(262.0, BERLIN_DAY)]
        assert [(c.recency_days, c.staleness_band) for c in scored] == [(c.recency_days, c.staleness_band) for c in now]
        assert scored[0].recency_days == 0


def test_a_hard_session_on_the_day_is_absent_from_its_own_provisional_pool(db_session):
    """Three steady runs before D (168, 172, 165) and a hard steady hour on D itself (185). Scoring D reads
    only the three: 168, and the D run is no contributor. A read of D now takes it: 172 (185, 172, 168)."""
    day = LTHR_AS_OF.date()
    with use_athlete_zone("UTC"):
        seed_wrist_runs(db_session)
        hard = hr_session(db_session, days_ago=0, hr=steady_series(185, 40))
        scored = scoring_horizon(day)

        (own,) = derive_provisional_lthr_candidates(
            db_session, PA.RUNNING, scored.as_of, stored_anchor_ids=frozenset(),
            activity_horizon=scored.activity_horizon,
        )
        (now,) = derive_provisional_lthr_candidates(
            db_session, PA.RUNNING, scored.as_of, stored_anchor_ids=frozenset(),
        )
        assert own.value == pytest.approx(168.0, abs=0.5)
        assert str(hard.id) not in own.evidence_ref["contributing_activity_ids"]
        assert own.source_date == day - timedelta(days=5)  # the latest run before D
        assert now.value == pytest.approx(172.0, abs=0.5)
        assert str(hard.id) in now.evidence_ref["contributing_activity_ids"]

        with analytics_memo():
            assert build_threshold_dict(db_session, as_of=scored, include_stale=True)["lthr_run"] == pytest.approx(
                168.0, abs=0.5)
            assert build_threshold_dict(db_session, as_of=day, include_stale=True)["lthr_run"] == pytest.approx(
                172.0, abs=0.5)
