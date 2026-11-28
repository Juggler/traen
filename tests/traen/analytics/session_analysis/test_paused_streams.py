"""A pause is a gap on the stored stream the session toolkit reads (pipeline bug hunt 2026-10, BH-17).

The gap-fill writes a paused second as HR 0 / 0 W / 0 m/s / cadence 0, and the stream builder
binned those as readings: ``session_stats`` averaged them in, a rest's recovery block found its
nadir at 0 bpm, and the bin straddling a pause averaged real seconds with zeros. The interval
analytics had masked them since audit 2.15; the stored stream never was. New payloads carry the
masking and say so (``StreamPayload.pause_masked``); a payload stored before it is read with its
HR and cadence zeros as gaps: an HR of 0 is never a reading, and a cadence of 0 cannot be told
from a pause at read (power and speed stay as stored — a 0 there is as often coasting or
standing).
"""

from __future__ import annotations

import datetime as dt
import statistics
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import select

from tests.traen import session_analysis_fixtures as fx
from tests.traen.transformers import fit_factory as ff
from traen.analytics.session_analysis.toolkit_reads import session_kinetics, session_stats
from traen.analytics.streams import read_stream
from traen.db.context import use_athlete
from traen.db.models import ActivityStream, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.memo import analytics_memo
from traen.schemas.session_analysis import SessionKinetics, SessionStats
from traen.schemas.streams import StreamPayload, encode_stream
from traen.sync.service import SyncService
from traen.transformers.fit_parser import FitRecord, _fill_timestamp_gaps
from traen.transformers.stream_builder import build_stream_payload

COPENHAGEN = ZoneInfo("Europe/Copenhagen")
#: The paused ride's own day (``fit_factory.FIT_T0``), midday in Copenhagen.
RIDE_CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
#: The 5 x 5's Friday after (``session_analysis_fixtures``), midday in Copenhagen.
TOOLKIT_CLOCK = dt.datetime(2026, 7, 10, 12, 0, tzinfo=COPENHAGEN)
SUBJECT = "paused-stream@example.invalid"
RIDE_KEY = "7100000001"


def _stored(payload: StreamPayload) -> ActivityStream:
    """A stream row as the database hands it to ``read_stream`` (transient: nothing reads its ids)."""
    return ActivityStream(step_s=payload.step_s, payload=encode_stream(payload))


class TestTheReadSideGuard:
    def test_an_unmarked_payload_reads_its_hr_and_cadence_zeros_as_gaps(self):
        stored = StreamPayload(step_s=5, interpolated_seconds=0, channels={
            "hr": [150.0, 0.0, 60.0], "cadence": [90.0, 0.0, 36.0],
            "power": [200.0, 0.0, 80.0], "speed": [8.0, 0.0, 3.2],
        })
        read = read_stream(_stored(stored), hr_source=None)
        assert read.payload.channels["hr"] == [150.0, None, 60.0]
        assert read.payload.channels["cadence"] == [90.0, None, 36.0]
        assert read.payload.channels["power"] == [200.0, 0.0, 80.0]
        assert read.payload.channels["speed"] == [8.0, 0.0, 3.2]
        assert read.payload.pause_masked is None  # still unmarked: power and speed are as stored

    def test_a_marked_payload_is_read_as_stored(self):
        """On a marked payload a pause is already a gap, so a 0 there is a reading (coasting)."""
        stored = StreamPayload(step_s=5, interpolated_seconds=0, pause_masked=True,
                               channels={"hr": [150.0, None], "cadence": [0.0, 85.0]})
        read = read_stream(_stored(stored), hr_source=None)
        assert read.payload.channels["cadence"] == [0.0, 85.0]
        assert read.payload.pause_masked is True


def test_session_stats_over_a_paused_ride_reads_the_recorded_seconds():
    """The whole production write path: FIT bytes with a 120 s auto-pause, ``transform_one``,
    the stored stream, ``session_stats`` over ``steady``."""
    shape = ff.ride_with_an_auto_pause()
    with time_machine.travel(RIDE_CLOCK, tick=False):
        aid = provision_user(SUBJECT)
        with use_athlete(aid), open_session() as s:
            raw = RawActivity(
                provider="garmin", provider_activity_id=RIDE_KEY, raw_data={**shape.listing, "activityId": RIDE_KEY},
                fit_data=shape.fit_bytes, generated_by="sync", processed=False,
            )
            s.add(raw)
            s.flush()
            SyncService(s).transform_one(raw)
        with use_athlete(aid), analytics_memo(), open_session() as s:
            stats = SessionStats.model_validate(session_stats(
                s, activity_key=RIDE_KEY, segments=["steady"], channels=["hr", "power", "cadence", "speed"],
                stats=["mean", "min"],
            ))
    resumed = ff.PAUSE_BEFORE_S + ff.PAUSE_S
    recorded = [*range(ff.PAUSE_BEFORE_S), *range(resumed, resumed + ff.PAUSE_AFTER_S)]
    truth = {
        "hr": statistics.mean(ff.paused_ride_hr(t) for t in recorded),
        "power": statistics.mean(200 + (t % 7) for t in recorded),
        "cadence": 90.0,
        "speed": ff.PAUSE_SPEED,
    }
    rows = {row.channel: {v.stat: v.value for v in row.stats} for row in stats.rows}
    for channel, mean in truth.items():
        assert rows[channel]["mean"] == pytest.approx(mean, abs=1.0), channel
        assert rows[channel]["min"] > 0, channel
    assert stats.coverage.channels["hr"] == "present"


def _paused_five_by_five_payload(pause: tuple[int, int]) -> StreamPayload:
    """The 5 x 5's planted stream rebuilt the way a transform builds it: 1 Hz records carrying
    each planted bin's values for its five seconds, the watch auto-paused over ``pause`` (no
    records), gap-filled against that pause budget and binned by the real builder."""
    planted = fx.five_by_five_channels()
    start = dt.datetime.combine(fx.DAY, dt.time(9, 0), tzinfo=dt.UTC)
    records = []
    for t in range(fx.TOTAL_S):
        if pause[0] <= t < pause[1]:
            continue
        b = t // fx.STEP_S
        records.append(FitRecord(
            timestamp=start + dt.timedelta(seconds=t), hr=planted["hr"][b], power=planted["power"][b],
            speed=planted["speed"][b], cadence=planted["cadence"][b], position=None, altitude=planted["altitude"][b],
        ))
    built = build_stream_payload(_fill_timestamp_gaps(records, pause_seconds=pause[1] - pause[0]), step_s=fx.STEP_S)
    assert built is not None
    return built[0]


def test_the_recovery_nadir_over_a_paused_rest_is_a_reading():
    """The watch auto-paused for a minute inside rest 1. The nadir is the planted decay's floor,
    as on the unpaused ride (test_toolkit_ii), not the pause's 0 bpm; the HRR reading 60 s in sits
    inside the pause and says so, instead of a 165 bpm "drop" to zero."""
    rest_start, _rest_end = fx.RESTS[0]
    pause = (rest_start + 55, rest_start + 115)
    with time_machine.travel(TOOLKIT_CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        with use_athlete(aid), open_session() as s:
            row = s.execute(select(ActivityStream)).scalar_one()
            row.payload = encode_stream(_paused_five_by_five_payload(pause))
        with use_athlete(aid), analytics_memo(), open_session() as s:
            kinetics = SessionKinetics.model_validate(
                session_kinetics(s, activity_key=fx.KEY, segment="rest:1", channel="hr")
            )
    recovery = kinetics.recovery
    assert recovery is not None and recovery.nadir is not None
    assert recovery.nadir.value == pytest.approx(125.208, abs=0.01)
    drops = {d.after_s: d for d in recovery.hrr}
    assert drops[60].status == "no_samples" and drops[60].drop is None
    assert drops[30].status == "ok" and drops[120].status == "ok"
