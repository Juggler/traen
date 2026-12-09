"""The side-by-side check (WORKLOG D219): Garmin's Personal API against what the unofficial sign-in
stored, reported as counts and field names only, and clean when the two agree on everything but
what the Personal API lacks."""

from __future__ import annotations

import copy
import datetime as dt
import io
import json
import zipfile

import pytest
from cryptography.fernet import Fernet

from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin import compare, store
from traen.garmin.compare import differing_paths
from traen.sync.wellness import GarminWellnessFetcher, ingest_wellness_range

_KEY = Fernet.generate_key().decode()
TODAY = dt.date(2026, 12, 9)

LISTING = {"activityId": 101, "startTimeGMT": "2026-12-08 07:00:00", "activityName": "Run", "isFavorite": False}
DETAIL = {"activityId": 101, "summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 75}}
FIT = b"FIT-BYTES"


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

    def __init__(self, *, official: bool, listing=LISTING, detail=DETAIL, fit=FIT, days=None):
        self.official = official
        self.listing, self.detail, self.fit = listing, detail, fit
        self.days = days or {}

    def _of(self, day):
        return self.days.get(day) or _day(day)

    def get_activities_by_date(self, start, end=None):
        return [copy.deepcopy(self.listing)]

    def get_activity(self, activity_id):
        return copy.deepcopy(self.detail)

    def download_activity(self, activity_id, dl_fmt=None):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"{activity_id}_ACTIVITY.fit", self.fit)
        return buf.getvalue()

    def get_user_summary(self, d):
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
    assert acts["fit"] == {"compared": 1, "equal": 1}
    assert well["days"] == 2 and well["metrics"] == {} and well["expected_missing"] == {"endurance_score": 2}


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


def test_no_key_or_a_live_route_skips_the_check(athlete, monkeypatch):
    other = provision_user("other@example.com")
    with use_athlete(other):
        assert compare.compare_recent(client=_Garmin(official=True), today=TODAY) == {"skipped": "no key stored"}
    monkeypatch.setattr(compare.personal_api, "PERSONAL_API_LIVE", True)
    with use_athlete(athlete):
        assert "skipped" in compare.compare_recent(client=_Garmin(official=True), today=TODAY)


def test_differing_paths_compares_numbers_as_numbers():
    assert differing_paths({"a": 1, "b": {"c": 2.0}}, {"a": 1.0, "b": {"c": 2}}) == set()
    assert differing_paths({"a": 1, "b": {"c": [1]}}, {"b": {"c": [2]}, "d": None}) == {"a", "b.c", "d"}
    assert differing_paths({"a": True}, {"a": 1}) == {"a"}


def test_the_command_prints_one_line_per_athlete_by_position(athlete, monkeypatch):
    from typer.testing import CliRunner

    from traen.cli import app

    def fake(days):
        return {"clean": True, "days_asked": days}

    monkeypatch.setattr(compare, "compare_recent", fake)
    result = CliRunner().invoke(app, ["garmin", "compare", "--all", "--days", "5"])
    assert result.exit_code == 0, result.output
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert lines == [{"event": "garmin_personal_compare", "athlete": 0, "clean": True, "days_asked": 5}]
    assert "luka@example.com" not in result.output
