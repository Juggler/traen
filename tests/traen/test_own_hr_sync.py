"""The athlete's own heart-rate line from the hourly sync to the planned ride (WORKLOG D307): the job fits and stores
it, a plan write reads it with its anchors and records the range, and the ride's screen shows it.

What a line is and where it stays silent is ``tests/traen/analytics/response/test_own_hr.py``.
"""

from __future__ import annotations

import datetime as dt
import json
import random
from datetime import UTC

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup
from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import write_session
from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.prediction.snapshot import AnchorSnapshot
from traen.analytics.response.own_hr import FURTHEST_AHEAD_DAYS, OwnHr, band_of
from traen.analytics.zones_view import anchor_reader
from traen.app.surface import use_tool_caller
from traen.coach.write import repredict_sessions
from traen.db.coach_models import PlanRevision
from traen.db.context import use_athlete
from traen.db.hr_quality_models import Finding
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivityStream,
    AnchorId,
    AnchorSport,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.own_hr_models import OwnHrLine
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource, SportType
from traen.pages.dashboard.plan_view import build_session_view
from traen.plan.loader import load_week_file
from traen.schemas.streams import StreamPayload, encode_stream
from traen.sync import own_hr as job

SUBJECT = "ownhr@example.com"
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)  # a Monday
TODAY = CLOCK.date()
WEEK = "2026-W39"
STEP = 5


def _channels(watts: float, bpm: float, minutes: int = 40) -> dict[str, list[float | None]]:
    bins = minutes * 60 // STEP
    return {"power": [watts] * bins, "hr": [bpm - 20.0] * 24 + [bpm] * (bins - 24)}


def _ride(s, day: dt.date, *, watts: float = 160.0, bpm: float = 130.0, **fields):
    started = dt.datetime.combine(day, dt.time(7, 0))
    row = add_activity(s, started, sport=SportType.BIKE, minutes=40, avg_hr=round(bpm),
                       raw_data={"activityType": {"typeKey": "indoor_cycling"}},
                       **{"hr_source": HrSource.PAIRED_SENSOR, **fields})
    s.add(ActivityStream(activity_result_id=row.id, step_s=STEP, start_ts=started, payload=encode_stream(
        StreamPayload(step_s=STEP, channels=_channels(watts, bpm), interpolated_seconds=0))))
    return row


@pytest.fixture
def athlete():
    """Twenty indoor zone 2 rides, one every third day, on a line of their own; an FTP and an LTHR; a month's nights."""
    aid = provision_user(SUBJECT)
    rng = random.Random(3)
    with use_athlete(aid):
        dated = TODAY - dt.timedelta(days=14)
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", source_date=dated)
        seed_candidate(AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 165.0, "bpm", source_date=dated)
        unit, source_kind, tier = METRIC_ATTRIBUTES[WellnessMetric.RESTING_HR]
        with open_session() as s:
            for k in range(40):
                s.add(WellnessObservation(
                    date=TODAY - dt.timedelta(days=k), metric=WellnessMetric.RESTING_HR, status=WellnessStatus.OBSERVED,
                    value=50.0, unit=unit, source_kind=source_kind, evidence_tier=tier, quality={},
                    source_endpoint="test"))
            for k in range(20):
                watts = rng.uniform(145, 185)
                _ride(s, TODAY - dt.timedelta(days=3 * k + 1), watts=watts,
                      bpm=128.0 + 0.35 * (watts - 160.0) + rng.gauss(0, 2))
    return aid


def _refresh(aid, clock: dt.datetime = CLOCK) -> OwnHrLine | None:
    with time_machine.travel(clock, tick=False):
        job.refresh_own_hr(aid)
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(OwnHrLine)).scalar_one_or_none()
        s.expunge_all()
        return row


def _write(aid, day: str, *steps: dict, sid: str = "s_ownhr00001") -> PredictionRecord:
    """The record a plan write cuts for one ride of this week."""
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_session(json.dumps(session_dict("bike", "endurance", *steps, sid=sid, day=day)), week=WEEK,
                      base_revision="new", reason="the athlete asked for a ride")
    return _latest(aid, sid)[1]


def _latest(aid, sid: str) -> tuple[int, PredictionRecord]:
    with use_athlete(aid), open_session() as s:
        row = s.execute(select(PlanRevision).where(PlanRevision.entity_id == sid)
                        .order_by(PlanRevision.revision.desc())).scalars().first()
        return row.revision, PredictionRecord.model_validate(row.prediction)


HOUR = (warmup(10, pct=55), seg(min_=60, zone="Z2", of="ftp", name="Steady"), cooldown(5, pct=55))


# ── the fit ──────────────────────────────────────────────────────────────────


def test_the_sync_fits_the_line_and_writes_it_again_only_when_it_changed(athlete):
    row = _refresh(athlete)
    own = OwnHr.model_validate(row.fitted)
    assert own.fitted_for == TODAY + dt.timedelta(days=1) and own.passes
    assert (own.line.sessions, own.line.stretches, own.judged) == (20, 20, 17)
    assert _refresh(athlete, CLOCK + dt.timedelta(hours=1)).fitted_at == row.fitted_at
    with use_athlete(athlete), open_session() as s:
        _ride(s, TODAY)
    later = _refresh(athlete, CLOCK + dt.timedelta(hours=2))
    assert OwnHr.model_validate(later.fitted).line.sessions == 21


def test_the_line_goes_when_nothing_supports_it(athlete):
    """Three weeks with no training: what was fitted before the break no longer counts."""
    assert _refresh(athlete) is not None
    assert _refresh(athlete, CLOCK + dt.timedelta(days=21)) is None


def test_a_ride_whose_heart_rate_cannot_be_read_is_left_out(athlete):
    with use_athlete(athlete), open_session() as s:
        _ride(s, TODAY, hr_source=HrSource.WRIST_OPTICAL, bpm=170.0)
        _ride(s, TODAY, anomalies=["athlete_flagged"], bpm=170.0)
        _ride(s, TODAY, weather={"temp_c": 31.0}, bpm=170.0)
        _ride(s, TODAY, bpm=170.0, key="faulty")
        s.add(Finding(finding_type="hr_stretch", provider="garmin", shape="start_plateau", start_s=0, end_s=900,
                      provider_activity_id="faulty", detector_version=1, numbers={},
                      status="open"))
    assert OwnHr.model_validate(_refresh(athlete).fitted).line.sessions == 20


def test_an_ill_days_ride_is_left_out(athlete):
    first, last = TODAY - dt.timedelta(days=7), TODAY - dt.timedelta(days=4)  # the rides 7 and 4 days ago
    with use_athlete(athlete), open_session() as s:
        seed_item(s, "i_ownhrill0001", {
            "kind": "episode", "status": "resolved", "episode_type": "illness", "site": "nose and throat",
            "onset": first.isoformat(), "closed_on": last.isoformat(), "next_check_on": "not stated",
            "rests_on": "i_illfact00001", "current_state": "not stated",
        })
    assert OwnHr.model_validate(_refresh(athlete).fitted).line.sessions == 18


def test_a_fit_that_fails_never_fails_the_sync(athlete, monkeypatch):
    before = _refresh(athlete)

    def broken(*_args, **_kw):
        raise RuntimeError("no fit")

    monkeypatch.setattr(job, "fit_current", broken)
    assert _refresh(athlete).fitted == before.fitted


def test_a_line_is_read_by_its_own_athlete_alone(athlete):
    _refresh(athlete)
    other = provision_user("ownhr-other@example.com")
    with use_athlete(other), open_session() as s:
        assert s.execute(select(OwnHrLine)).all() == []
    assert _refresh(other) is None


# ── the plan ─────────────────────────────────────────────────────────────────


def test_a_planned_zone_two_ride_records_the_athletes_own_range_and_shows_it(athlete):
    own = OwnHr.model_validate(_refresh(athlete).fitted)
    record = _write(athlete, "wed", *HOUR)
    (steady,) = record.expected_hr
    assert steady.hr.basis == "own_rides_indoors" and steady.hr.seconds == 3600.0
    wednesday = TODAY + dt.timedelta(days=2)
    assert steady.hr == own.expected(band_of("bike", 162.5, 250.0), 3600.0, None, start_s=600.0, after_harder=False,
                                     day=wednesday, ftp=250.0, lthr=165.0)
    assert record.inputs.own_hr.model_dump() == {
        "fitted_for": own.fitted_for, "rides": 20, "judged": 17, "held": own.held}

    with use_athlete(athlete), open_session() as s:
        (ride,) = load_week_file(s, WEEK).sessions
    view = build_session_view(TODAY, ride, report=None, today=TODAY, prediction=record)
    line = next(step.expected for step in view.structure.steps if step.name == "Steady")
    assert line.hr == f"HR {steady.hr.low_bpm}–{steady.hr.high_bpm} bpm if ridden indoors"
    assert "if ridden indoors" in line.label and line.label.startswith("Expected, not a target: ")
    assert "estimate" in line.note and "last 90 days" in line.note and f"held {own.held} of 17" in line.note


def test_a_ride_moved_past_the_days_tested_shows_no_range(athlete):
    """The move keeps the record (D1), so it is read again against the ride's new day (the science review's finding,
    2026-12-23)."""
    own = OwnHr.model_validate(_refresh(athlete).fitted)
    record = _write(athlete, "wed", *HOUR)
    with use_athlete(athlete), open_session() as s:
        (ride,) = load_week_file(s, WEEK).sessions

    def shown(day: dt.date) -> str | None:
        monday = day - dt.timedelta(days=2)  # the ride is a Wednesday's
        view = build_session_view(monday, ride, report=None, today=TODAY, prediction=record)
        line = next(step.expected for step in view.structure.steps if step.name == "Steady")
        return line and line.hr

    last = own.fitted_for + dt.timedelta(days=FURTHEST_AHEAD_DAYS)
    assert shown(last) is not None and shown(last + dt.timedelta(days=1)) is None
    assert record.expected_hr_on(last) == record.expected_hr
    assert record.expected_hr_on(last + dt.timedelta(days=1)) == []


def test_a_set_of_zone_two_efforts_shows_the_range_of_its_first_and_its_last(athlete):
    _refresh(athlete)
    record = _write(athlete, "wed", warmup(10, pct=55), rep(3, seg(min_=20, zone="Z2", of="ftp", name="Steady"),
                                                            rest(min_=5)))
    ranges = [e.hr for e in sorted(record.expected_hr, key=lambda e: e.orders)]
    first, last = ranges[0], ranges[-1]
    assert first.high_bpm < last.high_bpm
    with use_athlete(athlete), open_session() as s:
        (ride,) = load_week_file(s, WEEK).sessions
    view = build_session_view(TODAY, ride, report=None, today=TODAY, prediction=record)
    (line,) = [child.expected for step in view.structure.steps for child in step.children if child.name == "Steady"]
    assert line.hr == (f"HR {first.low_bpm}–{first.high_bpm} bpm, {last.low_bpm}–{last.high_bpm} by rep 3, "
                       "if ridden indoors")


@pytest.mark.parametrize(("steps", "given"), [
    ([warmup(10, pct=55), seg(min_=60, pct=62)], 1),
    ([warmup(10, pct=55), seg(min_=60, pct=74)], 0),  # near the zone's edge, where no ride was written
    ([warmup(10, pct=55), seg(min_=60, zone="Z2-high", of="ftp")], 0),  # the zone's top third
    ([seg(min_=10, zone="Z2", of="lthr_bike", intent="warmup"), seg(min_=60, pct=62)], 1),  # easy on its own scale
    ([warmup(10), seg(min_=60, pct=62)], 1),  # a warm-up written at nothing
    ([warmup(10, pct=55), seg(min_=20, pct=62), seg(min_=20, pct=90), seg(min_=30, pct=62)], 1),  # the first alone
])
def test_a_ride_written_at_a_percent_gets_the_range_where_one_was_tested(athlete, steps, given):
    _refresh(athlete)
    record = _write(athlete, "wed", *steps)
    own = [e for e in record.expected_hr if e.hr.basis == "own_rides_indoors"]
    assert [e.orders for e in own] == [[1]] * given


def test_a_bout_after_one_that_cannot_be_timed_gets_no_range(athlete):
    """Its place in the session is not known, and the range is read by it."""
    _refresh(athlete)
    record = _write(athlete, "wed", seg(m=5000, rpe=3, intent="warmup", name="To the hill"),
                    seg(min_=40, zone="Z2", of="ftp"))
    assert record.expected_hr == [] and record.inputs.own_hr is None


def test_no_line_or_one_that_has_not_held_gives_no_range(athlete):
    assert _write(athlete, "wed", *HOUR).expected_hr == []
    fitted = _refresh(athlete).fitted
    with use_athlete(athlete), open_session() as s:
        s.execute(select(OwnHrLine)).scalar_one().fitted = {**fitted, "held": 5}
    assert _write(athlete, "thu", *HOUR, sid="s_ownhr00002").expected_hr == []


def test_a_line_stored_in_another_shape_costs_the_write_nothing(athlete):
    _refresh(athlete)
    with use_athlete(athlete), open_session() as s:
        s.execute(select(OwnHrLine)).scalar_one().fitted = {"an": "older shape"}
    record = _write(athlete, "wed", *HOUR)
    assert record.status == "predicted" and record.expected_hr == [] and record.load.tss > 0


def test_a_repredict_brings_the_range_to_a_ride_planned_before_there_was_one(athlete):
    """Its record is issued again once, for the heart rate it gained, and not a second time."""
    assert _write(athlete, "wed", *HOUR).expected_hr == []
    _refresh(athlete)

    def run(dry_run: bool):
        with time_machine.travel(CLOCK, tick=False), use_athlete(athlete):
            return repredict_sessions(get_engine(), reason="test: the own range", dry_run=dry_run,
                                      read_anchors=anchor_reader(get_engine()), read_executed=lambda _s, _ids: set())

    (found,) = run(dry_run=True).sessions
    assert (found.hr_bouts_before, found.hr_bouts_after) == (0, 1) and _latest(athlete, "s_ownhr00001")[0] == 1
    assert len(run(dry_run=False).sessions) == 1
    revision, record = _latest(athlete, "s_ownhr00001")
    assert revision == 2 and record.expected_hr[0].hr.basis == "own_rides_indoors"
    assert run(dry_run=False).sessions == []


def test_a_threshold_that_makes_a_table_range_possible_re_issues_nothing():
    """D1: a moved anchor alone issues nothing, a zone 3 bout that an LTHR now gives the tables' range included (the
    code review's finding, 2026-12-23)."""
    aid = provision_user("ownhr-nolthr@example.com")
    with use_athlete(aid):
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", source_date=TODAY - dt.timedelta(days=14))
    with time_machine.travel(CLOCK, tick=False), use_subject("ownhr-nolthr@example.com"), use_tool_caller("chat"):
        write_session(json.dumps(session_dict("bike", "tempo", warmup(10, pct=55), seg(min_=30, zone="Z3", of="ftp"),
                                              sid="s_ownhr00003", day="wed")), week=WEEK, base_revision="new",
                      reason="the athlete asked for a ride")
    assert _latest(aid, "s_ownhr00003")[1].expected_hr == []
    known = AnchorSnapshot.from_values({"ftp": 250.0, "lthr_bike": 165.0}, read_on=TODAY, build="test")
    with time_machine.travel(CLOCK, tick=False), use_athlete(aid):
        found = repredict_sessions(get_engine(), reason="test: an LTHR", dry_run=True, read_anchors=lambda: known,
                                   read_executed=lambda _s, _ids: set())
    assert found.sessions == [] and found.unchanged == 1
