"""The wellness sync at the cron slots, for an athlete on their own calendar (bug hunt WP5).

The mirror's wellness rows come from five Garmin endpoints a day, eleven rows a day, and four
rules hold them honest:

- **Nothing observed is erased** (BH-29). A re-fetch that Garmin answers with a 429 or a timeout
  is a vendor gap, and a vendor gap never overwrites a row. Before the fix the trailing-edge
  re-fetch replaced the day's observed values with holes, and no later run fetched the day again.
- **An explicit `days` re-pulls the whole window** (BH-30). `sync_now(days)`, `traen sync --days`
  and `POST /api/sync?days=` reach `SyncService.sync(days=N)`; it fetched two days and said so.
- **A day is fetched until a fetch has seen it settled** (BH-31). The re-fetch edge was the run's
  own window, so for a Copenhagen athlete yesterday was final at 02:20, and a mid-day partial
  followed by a missed day was final forever. Now the window overlaps the last one by a day, the
  edge (yesterday and today) is always fetched, and a stored day is skipped only once every row was
  written at least `WELLNESS_SETTLE_HOURS` after the day ended (the resume-skip, kept).
- **A vendor gap is fetched again until an answer fills it** (outside review, WORKLOG D268). A gap
  day was never final, but only the window's one-day overlap fetched it again, so once the window
  had passed it the day stayed a hole until an explicit `days` re-pull. Now a scheduled run reaches
  back to the oldest gap of the last `WELLNESS_GAP_RETRY_DAYS` days, on either Garmin route.

Each test drives the real `SyncService.sync` at the instants the `mirror-sync` Job fires it
(`20 */8 * * *` UTC, `infra/scaleway/jobs.tf`), travelling to them as zoned instants on the
athlete's stored calendar, against a Garmin fake that answers in the shapes the read-only
production census recorded, synthesized here: user summaries carrying `includesWellnessData`,
sleep DTOs with `sleepScores` sub-scores, HRV summaries with their `hrvReadings`, weigh-ins in
grams, and 429s, 5xx and read timeouts from any endpoint (the HTTP errors worded as
garminconnect raises them). The Personal API route (`traen.garmin.personal_api`) answers through
`PersonalApiGarmin`, a mock transport on its paths.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import httpx
import pytest
import time_machine
from garminconnect import GarminConnectConnectionError, GarminConnectTooManyRequestsError
from sqlalchemy import select

from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import personal_api
from traen.sync.service import SyncService
from traen.sync.wellness import WELLNESS_GAP_RETRY_DAYS

D = dt.date(2026, 10, 13)  # a Tuesday, summer time on both calendars below

#: The three mirror-sync fires (00:20, 08:20 and 16:20 UTC) as local wall times, from day D's
#: evening on: Copenhagen is UTC+2 and New York UTC-4 in October 2026.
SLOTS = {
    "Europe/Copenhagen": [(0, "18:20"), (1, "02:20"), (1, "10:20"), (1, "18:20"), (2, "02:20")],
    "America/New_York": [(0, "20:20"), (1, "04:20"), (1, "12:20"), (1, "20:20"), (2, "04:20")],
}


def _at(zone: str, day: dt.date, hhmm: str) -> dt.datetime:
    hour, minute = map(int, hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=ZoneInfo(zone))


def _rate_limited() -> Exception:
    return GarminConnectTooManyRequestsError("Rate limit exceeded: API Error 429 - Too Many Requests")


def _timed_out() -> Exception:
    return GarminConnectConnectionError(
        "Connection error: HTTPSConnectionPool(host='connectapi.garmin.com', port=443): "
        "Read timed out. (read timeout=15)"
    )


def _http_error(status: int, reason: str) -> Exception:
    """An HTTP error from a data endpoint as garminconnect 0.3.2 raises it: the native client's
    `API Error <status>`, which the `connectapi` wrapper re-raises as an `HTTP error` (it finds no
    status attribute to map, so even a 429 arrives as a connection error)."""
    native = GarminConnectConnectionError(f"API Error {status} - {reason}")
    error = GarminConnectConnectionError(f"HTTP error: {native}")
    error.__cause__ = native
    return error


class CensusGarmin:
    """The Garmin calls `SyncService.sync` makes, answering in the census's payload shapes.

    ``days`` overrides a day's user-summary values (``bb_low``, ``stress`` — Garmin's -1/-2 "not
    measured" sentinel included —, ``rhr``); every other day reads an ordinary worn day.
    ``backfilled`` names the nights whose HRV answer carries no ``hrvReadings`` list, as on the
    nights Garmin backfilled. ``weigh_ins`` names the days the scale reported a weight. ``failing``
    maps a day to the exception every one of its five endpoints raises, or to ``{endpoint:
    exception}`` for some of them. ``answers`` scripts an endpoint's whole answer for a day
    (``{day: {endpoint: payload or exception}}``). ``fetched`` records each day whose wellness was
    asked for, once per day.
    """

    def __init__(self, days: dict | None = None, failing: dict | None = None, backfilled: set = frozenset(),
                 weigh_ins: set = frozenset(), answers: dict | None = None):
        self.days = days or {}
        self.failing = failing or {}
        self.backfilled = backfilled
        self.weigh_ins = weigh_ins
        self.answers = answers or {}
        self.fetched: list[dt.date] = []

    def get_activities_by_date(self, start, end=None, *args, **kwargs):
        return []

    def _gate(self, endpoint: str, cdate: str) -> dict:
        day = dt.date.fromisoformat(cdate)
        if endpoint == "user_summary":
            self.fetched.append(day)
        failure = self.failing.get(day)
        if isinstance(failure, dict):
            failure = failure.get(endpoint)
        if failure is not None:
            raise failure
        return self.days.get(day, {})

    def _scripted(self, endpoint: str, cdate: str, payload):
        """The endpoint's answer: the one ``answers`` scripts for the day, else ``payload``."""
        answer = self.answers.get(dt.date.fromisoformat(cdate), {}).get(endpoint, payload)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get_user_summary(self, cdate):
        values = self._gate("user_summary", cdate)
        return self._scripted("user_summary", cdate, {
            "calendarDate": cdate,
            "includesWellnessData": True,
            "restingHeartRate": values.get("rhr", 47),
            "averageStressLevel": values.get("stress", 29),
            "maxStressLevel": 91,
            "bodyBatteryHighestValue": 93,
            "bodyBatteryLowestValue": values.get("bb_low", 21),
            "lastSyncTimestampGMT": f"{cdate}T16:02:11.0",
        })

    def get_sleep_data(self, cdate):
        self._gate("sleep", cdate)
        end_ms = int(dt.datetime.fromisoformat(f"{cdate}T05:10:00+00:00").timestamp() * 1000)
        return self._scripted("sleep", cdate, {"dailySleepDTO": {
            "calendarDate": cdate, "sleepTimeSeconds": 26_100, "sleepFromDevice": True,
            "sleepWindowConfirmed": True, "unmeasurableSleepSeconds": 0, "awakeCount": 1, "retro": False,
            "sleepStartTimestampGMT": end_ms - 27_600_000, "sleepEndTimestampGMT": end_ms,
            "sleepScores": {
                "overall": {"value": 81, "qualifierKey": "GOOD"},
                "totalDuration": {"qualifierKey": "GOOD"},
                "stress": {"qualifierKey": "FAIR"},
                "awakeCount": {"qualifierKey": "GOOD"},
                "remPercentage": {"value": 22, "qualifierKey": "GOOD"},
            },
        }})

    def get_hrv_data(self, cdate):
        self._gate("hrv", cdate)
        answer = {
            "hrvSummary": {"calendarDate": cdate, "weeklyAvg": 52, "lastNightAvg": 55, "lastNight5MinHigh": 71,
                           "status": "BALANCED", "createTimeStamp": f"{cdate}T05:41:22.0"},
        }
        if dt.date.fromisoformat(cdate) not in self.backfilled:
            answer["hrvReadings"] = [{"hrvValue": 55, "readingTimeGMT": f"{cdate}T03:00:00.0"}] * 84
        return self._scripted("hrv", cdate, answer)

    def get_body_composition(self, start, end=None):
        self._gate("body_composition", start)
        if dt.date.fromisoformat(start) in self.weigh_ins:
            answer = {"dateWeightList": [{"calendarDate": start, "weight": 72_400.0, "sourceType": "INDEX_SCALE"}],
                      "totalAverage": {"weight": 72_400.0}}
        else:
            answer = {"dateWeightList": [], "totalAverage": {"weight": None}}
        return self._scripted("body_composition", start, answer)

    def get_endurance_score(self, cdate):
        self._gate("endurance_score", cdate)
        return self._scripted("endurance_score", cdate,
                              {"calendarDate": cdate, "overallScore": 6112, "classification": 3})


def _athlete(subject: str, zone: str):
    athlete = provision_user(subject)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, zone)
    return athlete


def _run(athlete, when: dt.datetime, garmin: CensusGarmin, *, days: int | None = None) -> dict:
    with time_machine.travel(when, tick=False), use_athlete(athlete), open_session() as s:
        return SyncService(s).sync(garmin, days=days)


def _day(athlete, day: dt.date) -> dict[WellnessMetric, tuple[WellnessStatus, float | None]]:
    with use_athlete(athlete), open_session() as s:
        rows = s.execute(select(WellnessObservation).where(WellnessObservation.date == day)).scalars().all()
        return {r.metric: (r.status, r.value) for r in rows}


@pytest.mark.parametrize("zone", sorted(SLOTS))
def test_the_last_value_of_yesterday_wins_at_every_slot(zone):
    """Body Battery's low for day D keeps falling until the watch uploads the evening, the next
    morning. Before the fix only the first run after local midnight re-fetched D, so D froze at
    that run's answer (28 here) and never took Garmin's final value. Now every run of D+1 fetches
    it, the last answer stands, and once a run has seen D settled the next run skips it."""
    athlete = _athlete(f"wp5-slots-{zone.split('/')[1].lower()}@example.invalid", zone)
    answers = [35, 28, 19, 19, 99]  # 99: an answer no run may fetch any more
    seen = []
    for i, ((offset, hhmm), bb_low) in enumerate(zip(SLOTS[zone], answers)):
        garmin = CensusGarmin(days={D: {"bb_low": bb_low}})
        _run(athlete, _at(zone, D + dt.timedelta(days=offset), hhmm), garmin, days=1 if i == 0 else None)
        seen.append((garmin.fetched, _day(athlete, D)[WellnessMetric.BODY_BATTERY_LOW]))

    fetched = [days for days, _ in seen]
    stored = [value for _, (status, value) in seen]
    assert all(D in days for days in fetched[:4]), fetched  # every run of D+1 asks for D
    assert stored[:4] == [35.0, 28.0, 19.0, 19.0]  # the last value wins
    # The fifth run's window overlaps the last one by a day, so D is in it, but D was written at
    # D+1's last slot, after it settled: the resume-skip keeps it, Garmin's late 99 is never asked.
    assert D not in fetched[4] and stored[4] == 19.0
    assert len(_day(athlete, D)) == len(WellnessMetric) == 11


#: The two 2026 autumn clock changes: Europe's on Sunday 25 October, the United States' on Sunday 1 November.
FALL_BACK = {"Europe/Copenhagen": dt.date(2026, 10, 25), "America/New_York": dt.date(2026, 11, 1)}


@pytest.mark.parametrize("zone", sorted(FALL_BACK))
def test_every_scheduled_run_asks_for_two_days_across_the_clock_change(zone):
    """The steady-state cost and the settle rule, over a clock change: every mirror-sync fire
    (00:20, 08:20 and 16:20 UTC) from three days before it to three after asks Garmin for exactly
    the athlete's yesterday and today, ten calls. The day before yesterday, which the first run
    after local midnight reaches through the window's overlap, was settled by yesterday's last run
    and is never asked for again; it keeps that run's answer."""
    tz = ZoneInfo(zone)
    athlete = _athlete("wp5-clock-change@example.invalid", zone)
    change = FALL_BACK[zone]
    fires = [dt.datetime.combine(change + dt.timedelta(days=n), dt.time(hour, 20), tzinfo=dt.UTC)
             for n in range(-3, 4) for hour in (0, 8, 16)]
    last_answer: dict[dt.date, int] = {}
    for i, when in enumerate(fires):
        local_today = when.astimezone(tz).date()
        edge = [local_today - dt.timedelta(days=1), local_today]
        garmin = CensusGarmin(days={day: {"bb_low": i} for day in edge})
        _run(athlete, when, garmin, days=1 if i == 0 else None)
        assert sorted(set(garmin.fetched)) == edge, when.astimezone(tz)
        last_answer.update(dict.fromkeys(edge, i))

    settled = [day for day in last_answer if day + dt.timedelta(days=2) <= fires[-1].astimezone(tz).date()]
    assert len(settled) >= 5
    for day in settled:
        assert _day(athlete, day)[WellnessMetric.BODY_BATTERY_LOW] == (WellnessStatus.OBSERVED, last_answer[day])


def test_a_mid_day_partial_followed_by_a_missed_day_is_fetched_again_until_it_settles():
    """D is fetched once at 10:20 with its stress so far (14). D's evening run and every run of D+1
    are missed. Before the fix the next run's window began at D but skipped every stored day before
    its own yesterday, so 14 stayed D's stress forever. Now D is fetched again (33, Garmin's final),
    and the next day that a run reaches only before it settled is fetched again too."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-missed-day@example.invalid", zone)
    _run(athlete, _at(zone, D, "10:20"), CensusGarmin(days={D: {"stress": 14, "bb_low": 41}}), days=1)

    third = CensusGarmin(days={D: {"stress": 33, "bb_low": 19}})
    _run(athlete, _at(zone, D + dt.timedelta(days=2), "02:20"), third)
    assert sorted(set(third.fetched)) == [D - dt.timedelta(days=1), D, D + dt.timedelta(days=1),
                                          D + dt.timedelta(days=2)]
    assert _day(athlete, D)[WellnessMetric.STRESS_SCORE] == (WellnessStatus.OBSERVED, 33.0)
    assert _day(athlete, D)[WellnessMetric.BODY_BATTERY_LOW] == (WellnessStatus.OBSERVED, 19.0)

    late = CensusGarmin(days={D: {"stress": 99}, D + dt.timedelta(days=1): {"stress": 44}})
    _run(athlete, _at(zone, D + dt.timedelta(days=2), "10:20"), late)
    assert D not in late.fetched and _day(athlete, D)[WellnessMetric.STRESS_SCORE][1] == 33.0

    # D+2's 18:20 run is missed as well: D+1 was last written at 10:20 on D+2, before it settled
    # at noon, so the first run of D+3 fetches it again although it is no longer yesterday.
    final = CensusGarmin(days={D + dt.timedelta(days=1): {"stress": 37}})
    _run(athlete, _at(zone, D + dt.timedelta(days=3), "02:20"), final)
    assert D + dt.timedelta(days=1) in final.fetched and D not in final.fetched
    assert _day(athlete, D + dt.timedelta(days=1))[WellnessMetric.STRESS_SCORE][1] == 37.0


def test_a_rate_limited_refetch_never_erases_what_an_earlier_fetch_observed():
    """D is observed at 18:20. At 02:20 Garmin answers every one of D's endpoints with a 429:
    before the fix the upsert overwrote all eleven rows with value-less vendor gaps, and no later
    scheduled run fetched D again. Now the gap writes nothing, and the 10:20 run refreshes D."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-no-erase@example.invalid", zone)
    slots = SLOTS[zone]
    _run(athlete, _at(zone, D, slots[0][1]), CensusGarmin(), days=1)
    observed = _day(athlete, D)
    assert observed[WellnessMetric.OVERNIGHT_HRV] == (WellnessStatus.OBSERVED, 55.0)

    limited = CensusGarmin(failing={D: _rate_limited()})
    stats = _run(athlete, _at(zone, D + dt.timedelta(days=1), slots[1][1]), limited)
    assert D in limited.fetched
    assert _day(athlete, D) == observed  # every value and status as it was
    assert stats["wellness_days"] == 2

    # A timeout on one endpoint only: that endpoint's rows keep their values, the others refresh.
    partial = CensusGarmin(days={D: {"bb_low": 17}}, failing={D: {"hrv": _timed_out()}})
    _run(athlete, _at(zone, D + dt.timedelta(days=1), slots[2][1]), partial)
    after = _day(athlete, D)
    assert after[WellnessMetric.OVERNIGHT_HRV] == (WellnessStatus.OBSERVED, 55.0)
    assert after[WellnessMetric.HRV_7DAY_AVG] == (WellnessStatus.OBSERVED, 52.0)
    assert after[WellnessMetric.BODY_BATTERY_LOW] == (WellnessStatus.OBSERVED, 17.0)
    assert WellnessStatus.MISSING_VENDOR_GAP not in {status for status, _ in after.values()}


_ENDPOINTS = ("user_summary", "sleep", "hrv", "body_composition", "endurance_score")


def _answers_without_a_reading() -> dict[str, dict]:
    """Every way a re-fetch can answer with no reading in it, by name: the HTTP errors and the
    timeout as garminconnect raises them, and the partial or empty payloads Garmin sends for a
    day it holds nothing (or nothing yet) for. Built afresh per test, so no exception instance is
    raised twice."""
    return {
        "a 429 on every endpoint": {e: _http_error(429, "Too Many Requests") for e in _ENDPOINTS},
        "a 503 on every endpoint": {e: _http_error(503, "Service Unavailable") for e in _ENDPOINTS},
        "a read timeout on every endpoint": {e: _timed_out() for e in _ENDPOINTS},
        "a summary with no values in it": {"user_summary": {"includesWellnessData": True}},
        "a summary that says the day holds no wellness data": {"user_summary": {"includesWellnessData": False}},
        "a null summary": {"user_summary": None},
        "a summary that is not an object": {"user_summary": []},
        "a sleep answer with no night in it": {"sleep": {"dailySleepDTO": {"sleepTimeSeconds": None}}},
        "an empty sleep answer": {"sleep": {}},
        "an HRV answer with no content (HTTP 204)": {"hrv": None},
        "an HRV summary with no values": {"hrv": {"hrvSummary": {"lastNightAvg": None, "weeklyAvg": None}}},
        "the weigh-in gone": {"body_composition": {"dateWeightList": [], "totalAverage": {"weight": None}}},
        "the endurance score gone": {"endurance_score": {}},
        "every endpoint empty": {"user_summary": {"includesWellnessData": False}, "sleep": {"dailySleepDTO": None},
                                 "hrv": None, "body_composition": None, "endurance_score": None},
    }


@pytest.mark.parametrize("repull", [False, True], ids=["incremental", "explicit-days"])
@pytest.mark.parametrize("case", sorted(_answers_without_a_reading()))
def test_no_answer_without_a_reading_erases_an_observed_day(case, repull):
    """BH-29's invariant, over every failure shape: D was observed on all eleven metrics at 18:20,
    and the 02:20 re-fetch — the scheduled one, or an explicit `days` re-pull — gets an answer
    with no reading in it. Every value and status D held survives it."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-no-erase-matrix@example.invalid", zone)
    _run(athlete, _at(zone, D, "18:20"), CensusGarmin(weigh_ins={D}), days=1)
    observed = _day(athlete, D)
    assert len(observed) == 11 and {status for status, _ in observed.values()} == {WellnessStatus.OBSERVED}

    garmin = CensusGarmin(weigh_ins={D}, answers={D: _answers_without_a_reading()[case]})
    _run(athlete, _at(zone, D + dt.timedelta(days=1), "02:20"), garmin, days=2 if repull else None)
    assert D in garmin.fetched
    assert _day(athlete, D) == observed


def test_an_explicit_days_repull_fetches_the_whole_window_and_fills_a_vendor_gap():
    """The first `sync(days=7)` is rate-limited on one day, which reads eleven vendor gaps. Before the
    fix a second `sync(days=7)` against a healthy Garmin fetched only yesterday and today, reported
    `wellness_days: 2`, and left the gap. Now an explicit `days` re-pulls every day it names."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-repull@example.invalid", zone)
    today = dt.date(2026, 10, 14)
    gap_day = today - dt.timedelta(days=4)
    noon = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))

    # Garmin could not assess one day's stress (its -2 sentinel), and one night was backfilled.
    sentinel_day, backfilled_night = today - dt.timedelta(days=2), today - dt.timedelta(days=6)
    shapes = {"days": {sentinel_day: {"stress": -2}}, "backfilled": {backfilled_night}}
    _run(athlete, noon, CensusGarmin(failing={gap_day: _rate_limited()}, **shapes), days=7)
    assert {status for status, _ in _day(athlete, gap_day).values()} == {WellnessStatus.MISSING_VENDOR_GAP}
    assert len(_day(athlete, gap_day)) == 11

    healthy = CensusGarmin(**shapes)
    stats = _run(athlete, noon + dt.timedelta(minutes=30), healthy, days=7)
    assert sorted(set(healthy.fetched)) == [today - dt.timedelta(days=n) for n in range(7, -1, -1)]
    assert stats["wellness_days"] == 8
    assert _day(athlete, gap_day)[WellnessMetric.RESTING_HR] == (WellnessStatus.OBSERVED, 47.0)
    assert WellnessStatus.MISSING_VENDOR_GAP not in {status for status, _ in _day(athlete, gap_day).values()}
    # The census's other shapes on the way through: the stress sentinel is a hole, not a reading,
    # and a backfilled night (no readings list) is observed with an unknown reading count.
    assert _day(athlete, sentinel_day)[WellnessMetric.STRESS_SCORE] == (WellnessStatus.MISSING_WORN_NO_SIGNAL, None)
    with use_athlete(athlete), open_session() as s:
        night = s.execute(select(WellnessObservation).where(
            WellnessObservation.date == backfilled_night, WellnessObservation.metric == WellnessMetric.OVERNIGHT_HRV
        )).scalar_one()
        assert (night.status, night.value, night.quality["hrv_reading_count"]) == (WellnessStatus.OBSERVED, 55.0, None)


def test_an_interrupted_first_sync_resumes_without_refetching_its_settled_days(monkeypatch):
    """The resume-skip stays: a first-ever pull that dies after its wellness landed is retried from
    the same window (a failed run never advances it), and only the days that are not final yet are
    fetched again — the edge, and the day Garmin rate-limited."""
    import traen.sync.service as service

    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-resume@example.invalid", zone)
    today = dt.date(2026, 10, 14)
    noon = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))
    monkeypatch.setattr(service, "DEFAULT_PULL_DAYS", 6)

    def interrupted(self):
        raise RuntimeError("the job was stopped")

    with monkeypatch.context() as m:
        m.setattr(SyncService, "_transform_unprocessed", interrupted)
        with pytest.raises(RuntimeError, match="stopped"):
            _run(athlete, noon, CensusGarmin(failing={today - dt.timedelta(days=3): _rate_limited()}))

    resumed = CensusGarmin()
    stats = _run(athlete, noon + dt.timedelta(minutes=30), resumed)
    assert sorted(set(resumed.fetched)) == [today - dt.timedelta(days=3), today - dt.timedelta(days=1), today]
    assert stats["wellness_days"] == 3
    assert _day(athlete, today - dt.timedelta(days=3))[WellnessMetric.RESTING_HR] == (WellnessStatus.OBSERVED, 47.0)


# ── a vendor gap the window has passed (outside review, WORKLOG D268) ───────────


class PersonalApiGarmin:
    """Garmin's Personal API on a mock transport, for the route a stored key takes
    (``traen.garmin.service._pull_with_key``): an empty activity listing, and an ordinary worn day
    on each wellness path, except that every wellness path of a day in ``failing`` answers 503.
    ``fetched`` records each day whose user summary was asked for. ``client()`` signs in anew."""

    def __init__(self, failing: set[dt.date] = frozenset()):
        self.failing = set(failing)
        self.fetched: list[dt.date] = []

    def _answer(self, request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, request.url.params
        if path == personal_api.TOKEN_PATH:
            return httpx.Response(200, text="aaa.bbb.ccc")
        if path == "/activitylist-service/activities/search/activities":
            return httpx.Response(200, json=[])
        if path == "/usersummary-service/usersummary/daily":
            day = params["calendarDate"]
            self.fetched.append(dt.date.fromisoformat(day))
            answer = {"calendarDate": day, "includesWellnessData": True, "restingHeartRate": 47,
                      "averageStressLevel": 29, "bodyBatteryHighestValue": 93, "bodyBatteryLowestValue": 21}
        elif path == "/sleep-service/sleep/dailySleep":
            day = params["date"]
            answer = {"calendarDate": day, "sleepTimeSeconds": 26_100, "sleepFromDevice": True,
                      "sleepWindowConfirmed": True, "sleepStartTimestampGMT": 1_792_000_000_000,
                      "sleepEndTimestampGMT": 1_792_027_600_000, "sleepScores": {"overall": {"value": 81}}}
        elif path.startswith("/hrv-service/hrv/"):
            day = path.rsplit("/", 1)[1]
            answer = {"hrvSummary": {"lastNightAvg": 55, "weeklyAvg": 52, "status": "BALANCED"},
                      "hrvReadings": [{"hrvValue": 55}] * 84}
        elif path.startswith("/weight-service/weight/range/"):
            day = path.split("/")[-2]
            answer = {"dailyWeightSummaries": [], "totalAverage": {"weight": None}}
        else:
            return httpx.Response(404, json={"message": "not found"})
        if dt.date.fromisoformat(day) in self.failing:
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, json=answer)

    def client(self) -> personal_api.PersonalApiClient:
        http = httpx.Client(base_url=personal_api.BASE_URL, transport=httpx.MockTransport(self._answer))
        return personal_api.PersonalApiClient("an-invented-key", http=http)


def _unofficial(failing: set[dt.date] = frozenset()):
    """The unofficial sign-in's route: ``(the client, the days it was asked for)``, every endpoint
    of a day in ``failing`` rate-limited."""
    garmin = CensusGarmin(failing={day: _rate_limited() for day in failing})
    return garmin, garmin.fetched


def _personal(failing: set[dt.date] = frozenset()):
    """The Personal API's route, as :func:`_unofficial`: every wellness path of a failing day 503s."""
    garmin = PersonalApiGarmin(failing)
    return garmin.client(), garmin.fetched


def _statuses(athlete, day: dt.date) -> set[WellnessStatus]:
    return {status for status, _ in _day(athlete, day).values()}


@pytest.mark.parametrize("route", [_unofficial, _personal], ids=["unofficial", "personal-api"])
def test_a_vendor_gap_the_window_has_passed_is_fetched_until_an_answer_fills_it(route):
    """Garmin fails on D at every run that reaches it, and by D+2's 10:20 run the window's one-day
    overlap has passed D. Before the fix no scheduled run asked for D again, and it stayed a vendor
    gap until an explicit `days` re-pull. Now every run reaches back to it, the first healthy
    answer fills it, and the runs after that ask for yesterday and today alone."""
    zone = "Europe/Copenhagen"
    athlete = _athlete(f"wp5-gap-retry-{route.__name__.strip('_')}@example.invalid", zone)

    garmin, _ = route({D})
    _run(athlete, _at(zone, D + dt.timedelta(days=1), "18:20"), garmin, days=3)
    assert WellnessStatus.MISSING_VENDOR_GAP in _statuses(athlete, D)

    garmin, fetched = route({D})
    _run(athlete, _at(zone, D + dt.timedelta(days=2), "02:20"), garmin)
    assert D in fetched  # the overlap: the last window ended on D+1

    garmin, fetched = route({D})
    _run(athlete, _at(zone, D + dt.timedelta(days=2), "10:20"), garmin)
    assert sorted(set(fetched)) == [D, D + dt.timedelta(days=1), D + dt.timedelta(days=2)]  # past the overlap
    assert WellnessStatus.MISSING_VENDOR_GAP in _statuses(athlete, D)

    garmin, fetched = route()
    stats = _run(athlete, _at(zone, D + dt.timedelta(days=2), "18:20"), garmin)
    assert sorted(set(fetched)) == [D, D + dt.timedelta(days=1), D + dt.timedelta(days=2)]
    assert stats["wellness_days"] == 3
    assert WellnessStatus.MISSING_VENDOR_GAP not in _statuses(athlete, D)
    assert _day(athlete, D)[WellnessMetric.RESTING_HR] == (WellnessStatus.OBSERVED, 47.0)
    assert _day(athlete, D)[WellnessMetric.OVERNIGHT_HRV] == (WellnessStatus.OBSERVED, 55.0)

    garmin, fetched = route()
    _run(athlete, _at(zone, D + dt.timedelta(days=3), "02:20"), garmin)
    assert sorted(set(fetched)) == [D + dt.timedelta(days=2), D + dt.timedelta(days=3)]


def test_the_reach_stops_at_its_bound_and_fetches_no_final_day_on_the_way():
    """Two days Garmin failed on: one `WELLNESS_GAP_RETRY_DAYS` before today, one a day older. The
    next run reaches back to the first and fills it; the older one is past the bound and stays a
    gap, and no later run asks for it. The thirteen settled days between the gap and the window
    are final, and none of them is fetched."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-gap-bound@example.invalid", zone)
    today = dt.date(2026, 10, 14)
    noon = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))
    at_bound = today - dt.timedelta(days=WELLNESS_GAP_RETRY_DAYS)
    beyond = at_bound - dt.timedelta(days=1)

    garmin, _ = _unofficial({beyond, at_bound})
    _run(athlete, noon, garmin, days=WELLNESS_GAP_RETRY_DAYS + 1)
    assert _statuses(athlete, beyond) == _statuses(athlete, at_bound) == {WellnessStatus.MISSING_VENDOR_GAP}

    garmin, fetched = _unofficial()
    stats = _run(athlete, noon + dt.timedelta(minutes=30), garmin)
    assert sorted(set(fetched)) == [at_bound, today - dt.timedelta(days=1), today]
    assert stats["wellness_days"] == 3
    assert WellnessStatus.MISSING_VENDOR_GAP not in _statuses(athlete, at_bound)
    assert _statuses(athlete, beyond) == {WellnessStatus.MISSING_VENDOR_GAP}

    garmin, fetched = _unofficial()
    _run(athlete, noon + dt.timedelta(minutes=60), garmin)
    assert sorted(set(fetched)) == [today - dt.timedelta(days=1), today]


def test_a_day_with_a_genuine_hole_is_not_fetched_again():
    """The watch was off the wrist on H: Garmin answered, with nothing in it, so H holds holes and no
    vendor gap, and once settled it is final. The run that reaches back past H to an older vendor
    gap G skips H, and once G is filled H's holes pull no run back: a missing measurement is the
    answer, not a failure to fetch one."""
    zone = "Europe/Copenhagen"
    athlete = _athlete("wp5-gap-genuine-hole@example.invalid", zone)
    today = dt.date(2026, 10, 14)
    noon = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))
    gap, hole = today - dt.timedelta(days=8), today - dt.timedelta(days=5)
    unworn = {"user_summary": {"includesWellnessData": False}, "sleep": {"dailySleepDTO": None}, "hrv": None,
              "endurance_score": {}}

    _run(athlete, noon, CensusGarmin(failing={gap: _rate_limited()}, answers={hole: unworn}), days=10)
    held = _day(athlete, hole)
    assert len(held) == 11 and WellnessStatus.OBSERVED not in _statuses(athlete, hole)
    assert WellnessStatus.MISSING_VENDOR_GAP not in _statuses(athlete, hole)

    garmin = CensusGarmin()
    _run(athlete, noon + dt.timedelta(minutes=30), garmin)
    assert sorted(set(garmin.fetched)) == [gap, today - dt.timedelta(days=1), today]
    assert _day(athlete, gap)[WellnessMetric.RESTING_HR] == (WellnessStatus.OBSERVED, 47.0)
    assert _day(athlete, hole) == held

    garmin = CensusGarmin()
    _run(athlete, noon + dt.timedelta(minutes=60), garmin)
    assert sorted(set(garmin.fetched)) == [today - dt.timedelta(days=1), today]
    assert _day(athlete, hole) == held
