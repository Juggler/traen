"""ingest_wellness_range resume semantics: a stored day is skipped once it is
final — all eleven rows, none a vendor gap, every one written at least
`WELLNESS_SETTLE_HOURS` after the day ended — but the trailing edge (the last
two days) is always re-fetched: sleep, HRV, stress and body battery for "today"
are still mutable at Garmin, so a morning sync must not freeze the day at its
mid-day partials forever. An explicit re-pull (``refetch=True``) fetches every
day in the window.

What a fetch may overwrite: an observed row is replaced only by an observed
value, and a vendor gap (an endpoint that raised) writes nothing at all — a
transient 429 on a re-fetch erased observed days for good (bug hunt BH-29).

Also the ingest-time HRV availability relabel: a device with no HRV feature
must not read "worn, no signal" forever (one athlete: 3 705 of 3 705 days) —
while an HRV-capable watch that spends its nights on the charger must."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import time_machine
from sqlalchemy import select

from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.session import open_session
from traen.sync import wellness
from traen.sync.wellness import (
    HRV_ABSENT_MIN_WORN_NIGHTS,
    RawBundle,
    RawEndpointResult,
    ingest_wellness_range,
)
from traen.timezone import use_athlete_zone


class RecordingFetcher:
    """Returns empty bundles; records which dates were fetched."""

    def __init__(self):
        self.fetched: list[str] = []

    def fetch_bundle(self, date_str: str) -> RawBundle:
        self.fetched.append(date_str)
        empty = RawEndpointResult(outcome="empty")
        return RawBundle(
            user_summary=empty,
            sleep_data=empty,
            hrv_data=empty,
            body_composition=empty,
            endurance_score=empty,
        )


def test_trailing_edge_is_reingested_interior_days_skipped():
    end = date(2026, 7, 10)
    start = end - timedelta(days=3)

    with open_session() as s:
        first = RecordingFetcher()
        stats = ingest_wellness_range(s, first, start, end)
        assert stats.days_processed == len(first.fetched) == 4

    with open_session() as s:
        second = RecordingFetcher()
        stats = ingest_wellness_range(s, second, start, end)

    # Interior days resume-skip; yesterday + today always re-fetch.
    assert second.fetched == [(end - timedelta(days=1)).isoformat(), end.isoformat()]
    assert stats.days_processed == 2


# ── what a re-fetch may overwrite, and when a stored day is final ─────────────

CPH = ZoneInfo("Europe/Copenhagen")
DAY = date(2026, 10, 13)


def _local(day: date, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=CPH)


def _raised() -> RawEndpointResult:
    return RawEndpointResult(outcome="exception")


class DayFetcher:
    """Five endpoints per day in the census's shapes. ``summary`` overrides the user summary per
    date (a dict payload); ``raising`` names the dates every endpoint raises on."""

    def __init__(self, *, summary: dict[date, dict] | None = None, raising: set[date] = frozenset()):
        self.summary = summary or {}
        self.raising = raising
        self.fetched: list[date] = []

    def fetch_bundle(self, date_str: str) -> RawBundle:
        day = date.fromisoformat(date_str)
        self.fetched.append(day)
        if day in self.raising:
            return RawBundle(user_summary=_raised(), sleep_data=_raised(), hrv_data=_raised(),
                             body_composition=_raised(), endurance_score=_raised())
        ok = lambda payload: RawEndpointResult(outcome="ok", payload=payload)  # noqa: E731
        summary = self.summary.get(day, {
            "includesWellnessData": True, "restingHeartRate": 47, "averageStressLevel": 29,
            "bodyBatteryHighestValue": 93, "bodyBatteryLowestValue": 21,
        })
        return RawBundle(
            user_summary=ok(summary),
            sleep_data=ok({"dailySleepDTO": {
                "sleepTimeSeconds": 26_100, "sleepFromDevice": True, "sleepWindowConfirmed": True,
                "sleepStartTimestampGMT": 1_792_000_000_000, "sleepEndTimestampGMT": 1_792_027_600_000,
                "sleepScores": {"overall": {"value": 81}, "stress": {"qualifierKey": "FAIR"}},
            }}),
            hrv_data=ok({"hrvSummary": {"lastNightAvg": 55, "weeklyAvg": 52, "status": "BALANCED"},
                         "hrvReadings": [{"hrvValue": 55}] * 84}),
            body_composition=ok({"dateWeightList": [], "totalAverage": {"weight": None}}),
            endurance_score=ok({"overallScore": 6112}),
        )


def _ingest_at(when: dt.datetime, fetcher: DayFetcher, start: date, end: date, **kwargs):
    with use_athlete_zone(CPH), time_machine.travel(when, tick=False), open_session() as s:
        return ingest_wellness_range(s, fetcher, start, end, **kwargs)


def _stored(day: date) -> dict[WellnessMetric, tuple]:
    with open_session() as s:
        rows = s.execute(select(WellnessObservation).where(WellnessObservation.date == day)).scalars().all()
        return {r.metric: (r.status, r.value, r.quality, r.updated_at) for r in rows}


def test_a_vendor_gap_writes_nothing_over_a_stored_row(monkeypatch):
    """The day was observed at 18:00. A re-fetch at 02:00 that every endpoint answers with a 429
    hands all eleven rows a vendor gap, and leaves them exactly as they were — values, statuses,
    quality and write time."""
    _ingest_at(_local(DAY, 18), DayFetcher(), DAY, DAY)
    before = _stored(DAY)
    assert len(before) == 11 and before[WellnessMetric.OVERNIGHT_HRV][:2] == (WellnessStatus.OBSERVED, 55.0)

    offered: list[WellnessStatus] = []
    upsert = wellness._upsert_observation

    def recording(db, obs, existing, **kwargs):
        offered.append(obs.status)
        upsert(db, obs, existing, **kwargs)

    monkeypatch.setattr(wellness, "_upsert_observation", recording)
    stats = _ingest_at(_local(DAY + timedelta(days=1), 2), DayFetcher(raising={DAY}), DAY, DAY)
    assert stats.days_processed == 1 and (stats.observations_written, stats.observations_observed) == (11, 0)
    assert offered == [WellnessStatus.MISSING_VENDOR_GAP] * 11
    assert _stored(DAY) == before


def test_an_observed_row_is_replaced_only_by_an_observed_value():
    """A later answer with no value (the summary says no wellness data that day) keeps the stored
    observation; a later observed value replaces it."""
    _ingest_at(_local(DAY, 18), DayFetcher(), DAY, DAY)
    _ingest_at(_local(DAY + timedelta(days=1), 10), DayFetcher(summary={DAY: {"includesWellnessData": False}}),
               DAY, DAY)
    assert _stored(DAY)[WellnessMetric.RESTING_HR][:2] == (WellnessStatus.OBSERVED, 47.0)

    _ingest_at(_local(DAY + timedelta(days=1), 18), DayFetcher(summary={DAY: {"restingHeartRate": 45}}), DAY, DAY)
    assert _stored(DAY)[WellnessMetric.RESTING_HR][:2] == (WellnessStatus.OBSERVED, 45.0)


def test_a_legacy_row_observed_at_the_stress_sentinel_is_not_a_reading():
    """Rows stored as observed at Garmin's -1/-2 "not measured" sentinel before the extractor
    learnt it (BH-36) hold no reading, so the keep-the-observation rule does not protect them:
    a re-fetch that answers the sentinel again records the honest hole."""
    _ingest_at(_local(DAY, 18), DayFetcher(), DAY, DAY)
    with open_session() as s:
        row = s.query(WellnessObservation).filter(
            WellnessObservation.date == DAY, WellnessObservation.metric == WellnessMetric.STRESS_SCORE
        ).one()
        row.value, row.status = -1.0, WellnessStatus.OBSERVED

    sentinel = {"includesWellnessData": True, "restingHeartRate": 47, "averageStressLevel": -1}
    _ingest_at(_local(DAY + timedelta(days=1), 18), DayFetcher(summary={DAY: sentinel}), DAY, DAY)
    status, value, quality, _ = _stored(DAY)[WellnessMetric.STRESS_SCORE]
    assert (status, value) == (WellnessStatus.MISSING_WORN_NO_SIGNAL, None)
    assert "sentinel" in quality["notes"][0]


def test_a_vendor_gap_hole_is_filled_by_the_next_answer():
    """A day first fetched as a vendor gap is recorded as one (the hole is visible), and the next
    answer — observed or not — replaces it."""
    _ingest_at(_local(DAY, 18), DayFetcher(raising={DAY}), DAY, DAY)
    assert {status for status, *_ in _stored(DAY).values()} == {WellnessStatus.MISSING_VENDOR_GAP}

    _ingest_at(_local(DAY + timedelta(days=1), 10), DayFetcher(), DAY, DAY)
    stored = _stored(DAY)
    assert stored[WellnessMetric.STRESS_SCORE][:2] == (WellnessStatus.OBSERVED, 29.0)
    assert WellnessStatus.MISSING_VENDOR_GAP not in {status for status, *_ in stored.values()}


def test_an_interior_day_is_skipped_only_once_a_fetch_has_seen_it_settled():
    """Day D written at 02:00 the next morning (before the watch's morning upload) is not final:
    an ingest two days later fetches it again although it is no longer on the edge. Written then,
    it is final, and the next ingest skips it."""
    d1 = DAY + timedelta(days=1)
    _ingest_at(_local(d1, 2), DayFetcher(), DAY, d1)

    later = DayFetcher()
    _ingest_at(_local(DAY + timedelta(days=3), 12), later, DAY, DAY + timedelta(days=3))
    # D: written 2 h after it ended. D+1: written before it ended. Both are fetched again.
    assert later.fetched == [DAY + timedelta(days=n) for n in range(4)]

    last = DayFetcher()
    stats = _ingest_at(_local(DAY + timedelta(days=3), 13), last, DAY, DAY + timedelta(days=3))
    assert last.fetched == [DAY + timedelta(days=2), DAY + timedelta(days=3)]
    assert stats.days_processed == 2


def test_the_settle_bound_is_hours_after_the_local_day_ended():
    """Written at 11:59 the next day the row is not final yet; at 12:00 it is (12 h after the
    Copenhagen midnight that ended it)."""
    from traen.sync.wellness import WELLNESS_SETTLE_HOURS

    assert WELLNESS_SETTLE_HOURS == 12
    d2 = DAY + timedelta(days=2)
    for written, refetched in ((_local(DAY + timedelta(days=1), 11, 59), True),
                               (_local(DAY + timedelta(days=1), 12, 0), False)):
        with open_session() as s:
            s.query(WellnessObservation).delete()
        _ingest_at(written, DayFetcher(), DAY, DAY)
        probe = DayFetcher()
        _ingest_at(_local(d2 + timedelta(days=1), 12), probe, DAY, d2 + timedelta(days=1))
        assert (DAY in probe.fetched) is refetched, written


def test_a_vendor_gap_day_inside_the_window_is_fetched_again():
    """A day the vendor answered with gaps is never final, so an ingest over it retries it."""
    start, end = DAY - timedelta(days=3), DAY
    _ingest_at(_local(DAY, 12), DayFetcher(raising={DAY - timedelta(days=2)}), start, end)
    retry = DayFetcher()
    _ingest_at(_local(DAY, 12, 30), retry, start, end)
    assert retry.fetched == [DAY - timedelta(days=2), DAY - timedelta(days=1), DAY]


def test_refetch_fetches_every_day_in_the_window():
    """The explicit re-pull (`days` on every surface) fetches what it names, final or not."""
    start, end = DAY - timedelta(days=3), DAY
    _ingest_at(_local(DAY, 12), DayFetcher(), start, end)
    again = DayFetcher()
    stats = _ingest_at(_local(DAY, 12, 30), again, start, end, refetch=True)
    assert again.fetched == [start + timedelta(days=n) for n in range(4)]
    assert stats.days_processed == 4


# ── HRV availability: "worn, no signal" vs "the device has no HRV" ───────────


def _always(day: date) -> bool:
    return True


class WatchFetcher:
    """A watch as the five endpoints see it, one day at a time.

    ``day_wear`` → the user summary carries resting HR (Garmin computes it from
    daytime wear). ``night_wear`` → the night's sleep record is device-tracked;
    False means the watch was on the charger and the sleep, if any, came from
    the phone (``sleepFromDevice: false``). ``hrv_on`` names the dates an HRV
    summary appears at all; every other day the HRV endpoint answers with no
    summary in it — the shape of a device that has no HRV feature.
    """

    def __init__(
        self,
        *,
        hrv_on: set[date] = frozenset(),
        day_wear: Callable[[date], bool] = _always,
        night_wear: Callable[[date], bool] = _always,
    ):
        self.hrv_on = hrv_on
        self.day_wear = day_wear
        self.night_wear = night_wear

    def fetch_bundle(self, date_str: str) -> RawBundle:
        day = date.fromisoformat(date_str)
        summary = (
            {"restingHeartRate": 44, "includesWellnessData": True}
            if self.day_wear(day)
            else {"includesWellnessData": False}
        )
        sleep = {
            "dailySleepDTO": {
                "sleepTimeSeconds": 25200,
                "sleepFromDevice": self.night_wear(day),
                "sleepStartTimestampGMT": 1_784_000_000_000,
                "sleepEndTimestampGMT": 1_784_025_200_000,
            }
        }
        hrv = {"hrvSummary": {"lastNightAvg": 50, "weeklyAvg": 49}} if day in self.hrv_on else {}
        empty = RawEndpointResult(outcome="ok", payload={})
        return RawBundle(
            user_summary=RawEndpointResult(outcome="ok", payload=summary),
            sleep_data=RawEndpointResult(outcome="ok", payload=sleep),
            hrv_data=RawEndpointResult(outcome="ok", payload=hrv),
            body_composition=empty,
            endurance_score=empty,
        )


END = date(2026, 7, 31)
START = END - timedelta(days=20)  # 21 days
DAYS = [START + timedelta(days=i) for i in range(21)]
N = HRV_ABSENT_MIN_WORN_NIGHTS


def _rows(metric: WellnessMetric) -> dict[date, WellnessObservation]:
    with open_session() as s:
        rows = s.execute(
            select(WellnessObservation).where(WellnessObservation.metric == metric)
        ).scalars().all()
        s.expunge_all()
    return {r.date: r for r in rows}


def _ingest(fetcher: WatchFetcher) -> None:
    with open_session() as s:
        ingest_wellness_range(s, fetcher, START, END)


def _clear() -> None:
    with open_session() as s:
        s.query(WellnessObservation).delete()


def test_hrv_holes_become_not_available_once_the_device_has_proved_it_has_no_hrv():
    """Night by night the proof builds from stored rows; the first day with
    HRV_ABSENT_MIN_WORN_NIGHTS device-tracked nights and no HRV behind it is
    written `not_available_in_source`, and both HRV-endpoint metrics move
    together. History is never rewritten: the nights that built the proof keep
    the status they were honestly written with."""
    _ingest(WatchFetcher())

    overnight = _rows(WellnessMetric.OVERNIGHT_HRV)
    weekly = _rows(WellnessMetric.HRV_7DAY_AVG)
    proving, proven = DAYS[:N], DAYS[N:]
    assert all(overnight[d].status == WellnessStatus.MISSING_WORN_NO_SIGNAL for d in proving)
    assert all(overnight[d].status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE for d in proven)
    assert all(weekly[d].status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE for d in proven)
    first = overnight[proven[0]]
    assert first.quality["hrv_absent_worn_nights"] == N
    assert "the source provides no HRV" in first.quality["notes"][0]
    # The count keeps growing with the evidence; the value stays a hole.
    assert overnight[proven[-1]].quality["hrv_absent_worn_nights"] == len(DAYS) - 1
    assert all(overnight[d].value is None for d in DAYS)


def test_one_hrv_observation_in_the_lookback_keeps_the_hole_honest():
    """An HRV summary on any night proves the device CAN measure it, so every
    later hole stays "worn, no signal" — and the observation itself is observed."""
    seen = DAYS[5]
    _ingest(WatchFetcher(hrv_on={seen}))

    overnight = _rows(WellnessMetric.OVERNIGHT_HRV)
    assert overnight[seen].status == WellnessStatus.OBSERVED and overnight[seen].value == 50.0
    assert all(overnight[d].status == WellnessStatus.MISSING_WORN_NO_SIGNAL for d in DAYS if d != seen)


def test_a_night_charging_athlete_with_a_capable_watch_is_never_relabelled():
    """Worn every day (resting HR observed), on the charger every night (sleep
    from the phone), no HRV summary: exactly the athlete the coach should be
    asking to wear the watch at night. Counting worn DAYS would relabel this
    device as HRV-less from the fifteenth day and end that ask; counting
    device-tracked NIGHTS never does, because there are none."""
    _ingest(WatchFetcher(night_wear=lambda d: False))

    resting = _rows(WellnessMetric.RESTING_HR)
    sleep = _rows(WellnessMetric.SLEEP_DURATION)
    overnight = _rows(WellnessMetric.OVERNIGHT_HRV)
    assert all(resting[d].status == WellnessStatus.OBSERVED for d in DAYS)
    assert all(
        sleep[d].status == WellnessStatus.OBSERVED and sleep[d].quality["sleep_from_device"] is False
        for d in DAYS
    )
    assert all(overnight[d].status == WellnessStatus.MISSING_WORN_NO_SIGNAL for d in DAYS)


def test_nights_off_the_wrist_neither_count_nor_reset():
    """A night on the charger proves nothing about the device: 21 of them never
    relabel, and three of them after a full proof do not restart the count."""
    _ingest(WatchFetcher(day_wear=lambda d: False, night_wear=lambda d: False))
    overnight = _rows(WellnessMetric.OVERNIGHT_HRV)
    # The summary says the day holds no wellness data, so the empty HRV answer reads "not
    # worn" (bug hunt BH-56; it read "worn, no signal"), and a not-worn night is never
    # relabelled as a device without HRV.
    assert all(overnight[d].status == WellnessStatus.MISSING_DEVICE_NOT_WORN for d in DAYS)

    _clear()
    charging = set(DAYS[N:N + 3])
    _ingest(WatchFetcher(night_wear=lambda d: d not in charging))
    overnight = _rows(WellnessMetric.OVERNIGHT_HRV)
    back_on = DAYS[N + 3]
    assert overnight[back_on].status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE
    assert overnight[back_on].quality["hrv_absent_worn_nights"] == N
