"""The side-by-side check (WORKLOG D219): Garmin's Personal API against what the unofficial sign-in
stored, reported as counts and field names only, and clean when the two agree on everything but
what the Personal API lacks."""

from __future__ import annotations

import copy
import datetime as dt
import io
import json
import zipfile

import httpx
import pytest
from cryptography.fernet import Fernet

from tests.traen.transformers import fit_encoder as sim_fit
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import compare, store
from traen.garmin.compare import differing_paths
from traen.sync.wellness import GarminWellnessFetcher, ingest_wellness_range

_KEY = Fernet.generate_key().decode()
TODAY = dt.date(2026, 12, 9)

SERIAL = 3456789012
LISTING = {"activityId": 101, "startTimeGMT": "2026-12-08 07:00:00", "activityName": "Run", "isFavorite": False,
           "deviceId": SERIAL}
DETAIL = {"activityId": 101, "summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 75}}
FIT = sim_fit.encode_fit([("file_id", {"type": 4, "manufacturer": 1, "product": 3113, "serial_number": SERIAL,
                                       "time_created": dt.datetime(2026, 12, 8, 7, tzinfo=dt.UTC)})])


def _day(day: str) -> dict:
    return {
        "summary": {"includesWellnessData": True, "restingHeartRate": 44, "averageStressLevel": 21,
                    "bodyBatteryHighestValue": 88, "bodyBatteryLowestValue": 19},
        "sleep": {"dailySleepDTO": {"sleepTimeSeconds": 27000, "sleepScores": {"overall": {"value": 81}},
                                    "sleepWindowConfirmed": True, "sleepFromDevice": True}},
        "hrv": {"hrvSummary": {"lastNightAvg": 62, "weeklyAvg": 60, "status": "BALANCED"}},
        "weight": {"dateWeightList": [{"weight": 70500.0}], "totalAverage": {"weight": 70500.0}},
        "endurance": {"overallScore": 7000},
    }


class _Garmin:
    """Either route, answering the client methods the sync calls."""

    def __init__(self, *, official: bool, listing=LISTING, detail=DETAIL, fit=FIT, days=None, extra=(), fail=()):
        self.official = official
        self.listing, self.detail, self.fit = listing, detail, fit
        self.days = days or {}
        self.extra = list(extra)  # more listing rows
        self.fail = set(fail)  # the calls that raise as a throttled Garmin would

    def _of(self, day):
        return self.days.get(day) or _day(day)

    def _raise_if(self, call):
        if call in self.fail:
            request = httpx.Request("GET", "https://personal.connectapi.garmin.com/x")
            raise httpx.HTTPStatusError("429", request=request, response=httpx.Response(429, request=request))

    def get_activities_by_date(self, start, end=None):
        return [copy.deepcopy(self.listing), *copy.deepcopy(self.extra)]

    def get_activity(self, activity_id):
        self._raise_if("summary")
        return copy.deepcopy(self.detail)

    def download_activity(self, activity_id, dl_fmt=None):
        self._raise_if("fit")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"{activity_id}_ACTIVITY.fit", self.fit)
        return buf.getvalue()

    def get_user_summary(self, d):
        self._raise_if("user_summary")
        return self._of(d)["summary"]

    def get_sleep_data(self, d):
        return self._of(d)["sleep"]

    def get_hrv_data(self, d):
        return self._of(d)["hrv"]

    def get_body_composition(self, s, e=None):
        return self._of(s)["weight"]

    def get_endurance_score(self, d, e=None):
        return {} if self.official else self._of(d)["endurance"]


@pytest.fixture
def athlete(monkeypatch):
    monkeypatch.setenv("GARMIN_VAULT_KEY", _KEY)
    monkeypatch.setattr(compare.personal_api, "PERSONAL_API_LIVE", False)  # the check runs only before the switch
    aid = provision_user("luka@example.com")
    with use_athlete(aid):
        with open_session() as s:
            store.put_api_key(s, key="pk-1", expires_on=None)
            s.add(RawActivity(provider="garmin", provider_activity_id="101", raw_data=LISTING,
                              detail_data=DETAIL, fit_data=FIT, generated_by="sync", processed=True))
        with open_session() as s:
            fetcher = GarminWellnessFetcher(_Garmin(official=False))
            ingest_wellness_range(s, fetcher, TODAY - dt.timedelta(days=3), TODAY - dt.timedelta(days=2), refetch=True)
        yield aid


def _report(**kw):
    return compare.compare_recent(days=3, client=_Garmin(official=True, **kw), today=TODAY)


def test_agreeing_routes_are_clean_but_for_what_the_personal_api_lacks(athlete):
    with use_athlete(athlete):
        report = _report(listing={**LISTING, "isFavorite": True})  # a flip the listing makes on its own
    acts, well = report["activities"], report["wellness"]
    assert report["clean"] is True
    assert acts["official"] == acts["stored"] == 1 and acts["only_official"] == acts["only_stored"] == 0
    assert acts["listing"] == {"compared": 1, "equal": 1, "fields": {}}
    assert acts["summary"] == {"compared": 1, "equal": 1, "fields": {}}
    assert acts["fit"] == {"compared": 1, "equal": 1} and acts["errors"] == {}
    assert acts["device_from_fit"] == {"compared": 1, "equal": 1}  # the FIT's serial is the deviceId
    assert well["days"] == 2 and well["failed_days"] == 0 and well["rows"] > 0
    assert well["metrics"] == {} and well["expected_missing"] == {"endurance_score": 2}


def test_a_difference_is_named_by_field_never_by_value(athlete):
    other_day = _day("x")
    other_day["summary"] = {**other_day["summary"], "restingHeartRate": 51}
    with use_athlete(athlete):
        report = _report(
            detail={**DETAIL, "summaryDTO": {"directWorkoutRpe": 40, "directWorkoutFeel": 75}},
            fit=b"OTHER",
            days={(TODAY - dt.timedelta(days=3)).isoformat(): other_day},
        )
    assert report["clean"] is False
    assert report["activities"]["summary"]["fields"] == {"summaryDTO.directWorkoutRpe": 1}
    assert report["activities"]["fit"] == {"compared": 1, "equal": 0}
    assert report["wellness"]["metrics"] == {"resting_hr": 1}
    text = json.dumps(report, default=str)
    assert "51" not in text and "40" not in text  # values never leave the check


def test_an_activity_on_one_side_only_is_counted(athlete):
    with use_athlete(athlete):
        report = _report(listing={**LISTING, "activityId": 202})
    assert report["activities"]["only_official"] == 1 and report["activities"]["only_stored"] == 1
    assert report["clean"] is False


def test_an_activity_on_the_windows_edge_days_is_not_held_against_either_side(athlete):
    # Listed by the device's local date on the window's first day, or reaching Garmin after the
    # slot's sync today: only the inner days judge which activities each side holds.
    first_day = {**LISTING, "activityId": 303, "startTimeGMT": "2026-12-06 08:00:00"}
    today = {**LISTING, "activityId": 404, "startTimeGMT": "2026-12-09 06:00:00"}
    with use_athlete(athlete):
        report = _report(extra=[first_day, today])
    assert report["activities"]["official"] == 3
    assert report["activities"]["only_official"] == 0 and report["clean"] is True


def test_a_failed_call_is_counted_apart_and_the_check_goes_on(athlete):
    with use_athlete(athlete):
        report = _report(fail={"summary", "fit", "user_summary"})
    acts, well = report["activities"], report["wellness"]
    assert acts["errors"] == {"summary": 1, "fit": 1}
    assert acts["summary"]["compared"] == 0 and acts["fit"]["compared"] == 0
    assert acts["listing"] == {"compared": 1, "equal": 1, "fields": {}}  # the rest still ran
    assert well["failed_days"] == 2 and well["metrics"] == {}  # a throttle is no difference
    assert report["clean"] is False


def test_a_run_that_compared_nothing_is_not_clean(athlete):
    with use_athlete(athlete):
        report = compare.compare_recent(days=3, client=_Garmin(official=True), today=TODAY + dt.timedelta(days=30))
    assert report["activities"]["listing"]["compared"] == 0
    assert report["clean"] is False


def test_no_key_or_a_live_route_skips_the_check(athlete, monkeypatch):
    other = provision_user("other@example.com")
    with use_athlete(other):
        assert compare.compare_recent(client=_Garmin(official=True), today=TODAY) == {"skipped": "no key stored"}
    monkeypatch.setattr(compare.personal_api, "PERSONAL_API_LIVE", True)
    with use_athlete(athlete):
        assert "skipped" in compare.compare_recent(client=_Garmin(official=True), today=TODAY)


def test_differing_paths_compares_numbers_as_numbers_and_names_the_side_that_lacks_a_field():
    assert differing_paths({"a": 1, "b": {"c": 2.0}}, {"a": 1.0, "b": {"c": 2}}) == set()
    assert differing_paths({"a": 1, "b": {"c": [1]}}, {"b": {"c": [2]}, "d": None}) == {
        "a (not stored)", "b.c", "d (not in official)"}
    assert differing_paths({"a": True}, {"a": 1}) == {"a"}


def test_a_device_the_fit_does_not_name_is_counted(athlete):
    # The Personal API's listing has no deviceId (production, 2026-12-09): the check counts whether
    # the FIT's own serial number is the one the old listing stored, the device's other source.
    with use_athlete(athlete):
        with open_session() as s:
            s.query(RawActivity).update({RawActivity.raw_data: {**LISTING, "deviceId": 42}})
        report = _report(listing={k: v for k, v in LISTING.items() if k != "deviceId"})
    acts = report["activities"]
    assert acts["device_from_fit"] == {"compared": 1, "equal": 0}
    assert acts["listing"]["fields"] == {"deviceId (not in official)": 1}


def test_the_command_prints_one_line_per_athlete_by_id(athlete, monkeypatch):
    from typer.testing import CliRunner

    from traen.cli import app

    def fake(days):
        return {"clean": True, "days_asked": days}

    monkeypatch.setattr(compare, "compare_recent", fake)
    result = CliRunner().invoke(app, ["garmin", "compare", "--all", "--days", "5"])
    assert result.exit_code == 0, result.output
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines == [{"event": "garmin_personal_compare", "athlete": str(athlete), "clean": True, "days_asked": 5}]
    assert "luka@example.com" not in result.output
