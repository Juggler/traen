"""A swim's pace has one stored unit — min:sec per km, the column's convention — and the
dashboard shows it per 100 m (the bug hunt's BH-13, BH-65 and BH-81).

The Garmin transformer always wrote swim paces per km (``title_generator`` reads them that
way, and ``adherence._speed_from_pace`` assumes it); the swim-report and
manual writers wrote per 100 m into the same columns, so the dashboard printed every watch
swim ten times slow under its "/100m" label and the graded comparator read a reported swim's
laps ten times fast. A reported swim's splits now also look like a device's laps: numbered
from 0, a wall rest typed ``recovery``. Every pace string rounds its total seconds before
splitting them, so 119.6 s reads 2:00, never 1:60.

Fixtures: a summary-only Garmin pool swim (the census's ``lap_swimming`` listing keys) and a
confirmed swim report of the same pace, and FIT laps built as ``FitLap`` directly.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from traen.analytics.adherence import _lap_bouts
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.enums import SportType
from traen.llm.swim_parse import build_user_prompt
from traen.pages.dashboard.activity_detail import build_activity_detail_payload
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.sync.manual import log_manual_activity
from traen.sync.service import SyncService
from traen.transformers.fit_parser import FitLap
from traen.transformers.garmin import _build_splits_from_laps
from traen.transformers.manual import ManualTransformer
from traen.transformers.swim_report import build_splits, resolve_report

pytestmark = pytest.mark.usefixtures("copenhagen_midday")


def _report() -> SwimReport:
    """10 x 100 m at 2:00 straight through, then 4 x 50 m at 2:00/100 m with 15 s at the wall, every rep
    timed: 1 200 m in 1 440 s of swimming, so 2:00 per 100 m and 20:00 per km."""
    return SwimReport(
        text="10x100 steady 2:00\n4x50 @1:00 15 sec rest",
        total_minutes=26,
        pool_length_m=25,
        css_seconds_per_100m=100.0,
        confirmed=True,
        sets=[
            SwimSet(order=1, label="10x100 steady 2:00", intent="work", reps=10, rep_distance_m=100,
                    rep_seconds=120, stated=["rep_distance_m", "rep_seconds"]),
            SwimSet(order=2, label="4x50 @1:00 15 sec rest", intent="work", reps=4, rep_distance_m=50,
                    rep_seconds=60, rest_seconds=15, stated=["rep_distance_m", "rep_seconds", "rest_seconds"]),
        ],
    )


def _pool_swim_listing() -> dict:
    """The device's summary of the same swim: 1 200 m in 1 440 s, no FIT."""
    return {
        "activityId": 21500000201,
        "activityName": "Pool Swim",
        "startTimeGMT": "2026-10-13 05:30:00",
        "activityType": {"typeKey": "lap_swimming"},
        "duration": 1440.0,
        "movingDuration": 1440.0,
        "distance": 1200.0,
        "poolLength": 25.0,
        "calories": 260.0,
        "manualActivity": False,
    }


def test_a_device_pool_swim_and_a_reported_swim_of_the_same_pace_store_one_unit():
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        reported = log_manual_activity(s, ManualActivityLog(
            sport="swim", title="Club swim", date=dt.date(2026, 10, 12), duration_minutes=26,
            swim_report=_report(), source="dashboard",
        ))
        raw = RawActivity(provider="garmin", provider_activity_id="21500000201", raw_data=_pool_swim_listing(),
                          generated_by="sync", processed=False)
        s.add(raw)
        s.flush()
        SyncService(s).transform_one(raw)

    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        by_key = {
            key: a for a, key in s.execute(
                select(ActivityResult, RawActivity.provider_activity_id)
                .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            ).all()
        }
        manual, device = by_key[reported.activity_key], by_key["21500000201"]
        # One unit in the column: per km, from either writer.
        assert manual.avg_pace == device.avg_pace == "20:00"
        laps = sorted(manual.splits, key=lambda split: split.split_order)
        assert {lap.avg_pace for lap in laps if lap.distance_meters} == {"20:00"}

        # The dashboard shows a swim per 100 m, which is what its "/100m" label says.
        for activity, key in ((manual, reported.activity_key), (device, "21500000201")):
            payload = build_activity_detail_payload(activity, key=key, stream_row=None, peaks=[], report=None)
            assert payload.headline.avg_pace == "2:00", key
        laps_shown = build_activity_detail_payload(
            manual, key=reported.activity_key, stream_row=None, peaks=[], report=None,
        ).laps
        assert {lap.avg_pace for lap in laps_shown if lap.distance_m} == {"2:00"}


def test_a_reported_rep_and_a_device_lap_of_the_same_pace_read_as_the_same_speed():
    """The graded comparator turns a lap's pace back into speed per km: it must get the
    same 0.83 m/s from a watch lap and a reported rep, not ten times that from the rep."""
    device = _build_splits_from_laps(
        [FitLap(start=None, duration_s=120, distance_m=100.0, avg_hr=None, max_hr=None, avg_power=None,
                avg_cadence=None)],
        SportType.SWIM,
    )
    reported = [split for split in build_splits(resolve_report(_report())) if split.distance_meters == 100]
    assert device[0].avg_pace == reported[0].avg_pace == "20:00"

    def speeds(splits):
        return [b.avg_speed for b in _lap_bouts(
            [{"duration_seconds": x.duration_seconds, "distance_meters": x.distance_meters, "avg_pace": x.avg_pace}
             for x in splits]
        )]

    assert speeds(device) == speeds(reported[:1]) == [pytest.approx(100 / 120)]


def test_a_reported_swims_splits_are_numbered_and_typed_like_a_devices_laps():
    splits = build_splits(resolve_report(_report()))
    assert [split.split_order for split in splits] == list(range(len(splits)))  # 0-based, as device laps
    rests = [split for split in splits if split.distance_meters is None]
    assert len(rests) == 3 and {split.split_type for split in rests} == {"recovery"}
    assert all(split.split_type != "rest" for split in splits)


# ── one formatter: round the total seconds, then split them ─────────────────


@pytest.mark.parametrize("seconds, text", [(119.6, "2:00"), (1199.6, "20:00"), (59.5, "1:00"), (83.4, "1:23")])
def test_a_pace_clock_rounds_before_it_splits(seconds, text):
    from traen.clock_text import clock_text as pace_clock

    assert pace_clock(seconds) == text


def test_a_rep_of_119_96_seconds_per_100_m_never_reads_m_60():
    report = SwimReport(
        text="1x100 hard", total_minutes=5, pool_length_m=25, css_seconds_per_100m=100.0, confirmed=True,
        sets=[SwimSet(order=1, label="1x100 hard", intent="work", reps=1, rep_distance_m=100,
                      rep_seconds=119.96, stated=["rep_distance_m", "rep_seconds"])],
    )
    [split] = build_splits(resolve_report(report))
    assert split.avg_pace == "20:00"
    transformed = ManualTransformer().transform({
        "sport": "swim", "title": "Pool", "date": "2026-10-12", "duration_minutes": 5, "source": "chat",
        "swim_report": report.model_dump(mode="json"),
    })
    assert transformed.avg_pace == "20:00"


def test_a_manual_runs_pace_rounds_its_seconds():
    """7 km in 33 minutes is 282.9 s per km: 4:43, not the truncated 4:42."""
    transformed = ManualTransformer().transform({
        "sport": "run", "title": "Tempo", "date": "2026-10-12", "duration_minutes": 33, "distance_km": 7.0,
        "source": "chat",
    })
    assert transformed.avg_pace == "4:43"


def test_the_swim_parse_prompt_states_the_css_rounded():
    prompt = build_user_prompt("400 easy", css_seconds_per_100m=119.6, constants=None)
    assert "Athlete CSS: 2:00 per 100 m." in prompt


def test_the_dashboard_converts_a_stored_per_km_swim_pace_with_the_same_rounding():
    """19:56 per km is 119.6 s per 100 m, which the dashboard shows as 2:00."""
    activity = ActivityResult(
        sport_type=SportType.SWIM, started_at=dt.datetime(2026, 10, 12, 6, 0), duration_minutes=24,
        distance_km=1.2, avg_pace="19:56", data_tier="full", generated_by="sync",
    )
    activity.splits = []
    payload = build_activity_detail_payload(activity, key="k", stream_row=None, peaks=[], report=None)
    assert payload.headline.avg_pace == "2:00"
    run = ActivityResult(
        sport_type=SportType.RUN, started_at=dt.datetime(2026, 10, 12, 6, 0), duration_minutes=40,
        distance_km=8.0, avg_pace="5:00", data_tier="full", generated_by="sync",
    )
    run.splits = []
    shown = build_activity_detail_payload(run, key="r", stream_row=None, peaks=[], report=None)
    assert shown.headline.avg_pace == "5:00"


# ── a recorded swim's pace is over the time it swam (E-S175) ─────────────────


def _listing(**clocks) -> dict:
    """A summary of a 1 500 m pool swim: invented clocks, no FIT unless the test adds one."""
    return {
        "activityId": 21500000307, "activityName": "Pool Swim", "startTimeGMT": "2026-10-14 05:30:00",
        "activityType": {"typeKey": "lap_swimming"}, "distance": 1500.0, "poolLength": 25.0, **clocks,
    }


def _transformed(listing: dict, *, stream: bool = False, detail: dict | None = None):
    from tests.traen.transformers.fit_factory import make_run_fit_data
    from traen.transformers.garmin import GarminTransformer

    fit = make_run_fit_data(duration_s=int(listing["duration"]), distance_m=1500.0) if stream else None
    return GarminTransformer().transform(listing, {}, fit_data=fit, detail_data=detail)


@pytest.mark.parametrize("stream", [False, True], ids=["summary", "stream"])
def test_a_watch_swims_pace_is_over_its_moving_time_when_that_is_shorter_than_the_timer(stream):
    """1 500 m swum in 1 525 s inside a 2 410 s timer: the pace is the swimming's, not the wall's."""
    from traen.clock_text import pace_per_km

    swim = _transformed(_listing(duration=2410.0, movingDuration=1525.0), stream=stream)
    assert swim.avg_pace == pace_per_km(1525.0, 1500.0) == "16:57"
    assert swim.duration_minutes == 40  # the timer's, as before


@pytest.mark.parametrize(
    "clocks",
    [
        {"duration": 2410.0},
        {"duration": 2410.0, "movingDuration": 2410.0},
        {"duration": 2410.0, "movingDuration": 2500.0},
        {"duration": 2410.0, "movingDuration": 0.0},
        {"duration": 2410.0, "elapsedDuration": 1525.0},  # never the elapsed time
    ],
    ids=["no moving time", "moving equals timer", "moving past timer", "moving zero", "elapsed only"],
)
def test_without_a_shorter_moving_time_a_watch_swims_pace_is_over_its_timer(clocks):
    from traen.clock_text import pace_per_km

    assert _transformed(_listing(**clocks)).avg_pace == pace_per_km(2410.0, 1500.0) == "26:47"


def test_the_detail_fills_the_moving_time_a_swims_pace_reads():
    from traen.clock_text import pace_per_km

    swim = _transformed(_listing(duration=2410.0), detail={"summaryDTO": {"movingDuration": 1525.0}})
    assert swim.avg_pace == pace_per_km(1525.0, 1500.0)


def test_the_moving_pace_moves_no_load_and_no_run():
    from traen.clock_text import pace_per_km
    from traen.swim_load import swim_load

    swim = _transformed(_listing(duration=2410.0, movingDuration=1525.0, elapsedDuration=2700.0))
    assert swim.load_score == swim_load(2700.0)  # the full clock times the rate (D146)
    run = _transformed({**_listing(duration=2410.0, movingDuration=1525.0), "activityType": {"typeKey": "running"}})
    assert run.avg_pace == pace_per_km(2410.0, 1500.0)


# ── a swim faster than any swimmer is a recording error (E-S176) ─────────────


def _speed_listing(distance: float, **clocks) -> dict:
    return {**_listing(**clocks), "distance": distance}


@pytest.mark.parametrize("stream", [False, True], ids=["summary", "stream"])
@pytest.mark.parametrize(
    "distance, clocks, flagged",
    [
        (5000.0, {"duration": 3400.0, "movingDuration": 2480.0}, True),  # 2.02 m/s over the moving time
        (400.0, {"duration": 219.96}, False),  # 1.82 m/s: under the bound
        (400.0, {"duration": 210.0}, True),  # 1.90 m/s and a little over
        (400.0, {"duration": 300.0, "movingDuration": 210.0}, True),  # the swum clock, as the pace reads it
        (5000.0, {"duration": 2480.0, "elapsedDuration": 3400.0}, True),  # never the elapsed time
        (399.0, {"duration": 150.0}, False),  # no bound under 400 m
        (400.0, {"duration": 212.25}, False),  # the 400 m short-course record, 1.88 m/s
        (1500.0, {"duration": 846.88}, False),  # the 1500 m short-course record, 1.77 m/s
        (400.0, {"duration": 210.53}, False),  # 1.8999 m/s: at the bound, not over it
    ],
    ids=["5 km over the bound", "400 m under it", "400 m over it", "moving time", "not elapsed", "under 400 m",
         "400 m short-course record", "1500 m short-course record", "at the bound"],
)
def test_a_swim_of_400_m_or_more_faster_than_1_90_m_per_s_is_an_unrealistic_speed(stream, distance, clocks, flagged):
    swim = _transformed(_speed_listing(distance, **clocks), stream=stream)
    assert ("unrealistic_speed" in swim.anomalies) is flagged


def test_the_bound_is_a_swims_alone():
    """A run keeps its own bound: 5 km in 2 480 s is an ordinary run, not an unrealistic one."""
    run = _transformed({**_speed_listing(5000.0, duration=2480.0), "activityType": {"typeKey": "running"}})
    assert "unrealistic_speed" not in run.anomalies


@pytest.mark.parametrize("type_key", ["open_water_swimming", "swimming"])
def test_only_a_pool_swims_pace_and_bound_read_its_moving_time(type_key):
    """An open-water swim's moving time comes from GPS speed, which drops on every stroke, and is
    unchecked (E-S175): its pace and its speed bound stay on the timer, as any non-pool swim's do."""
    from traen.clock_text import pace_per_km

    listing = {**_listing(duration=2410.0, movingDuration=1525.0), "activityType": {"typeKey": type_key}}
    assert _transformed(listing).avg_pace == pace_per_km(2410.0, 1500.0)
    fast = {**_speed_listing(5000.0, duration=3400.0, movingDuration=2480.0), "activityType": {"typeKey": type_key}}
    assert "unrealistic_speed" not in _transformed(fast).anomalies
