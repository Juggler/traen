"""The fetch through Garmin's Personal API (WORKLOG D233): its listing and summary lack fields the
unofficial client's carry (``traen garmin compare`` on production, 2026-12-09/10), so a stored row
keeps its value at exactly those paths, an unchanged activity is neither rewritten nor re-transformed,
any other key the answer leaves out stays gone, and a row takes its ``deviceId`` from a Garmin-made
FIT's serial number."""

from __future__ import annotations

import copy
import datetime as dt
import io
import zipfile
from zoneinfo import ZoneInfo

from sqlalchemy import select

from tests.traen.transformers import fit_encoder as sim_fit
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.garmin.personal_api import PersonalApiClient
from traen.sync.fetch import garmin_fit_serial, keep_stored, sync_activities

ZONE = ZoneInfo("Europe/Copenhagen")
SERIAL = 3456789012
OFFICIAL = {"activityId": 101, "startTimeGMT": "2026-12-08 07:00:00", "activityName": "Run", "distance": 10000.0,
            "activityType": {"typeKey": "running", "typeId": 1}}
STORED = {**OFFICIAL, "deviceId": SERIAL, "hasSplits": True, "timeZoneId": 124,
          "activityType": {**OFFICIAL["activityType"], "isHidden": False}}
DETAIL_OFFICIAL = {"activityId": 101, "summaryDTO": {"directWorkoutRpe": 30}, "metadataDTO": {"lapCount": 3}}
DETAIL_STORED = {**DETAIL_OFFICIAL, "metadataDTO": {"lapCount": 3, "agentString": "x", "deviceMetaDataDTO": {"a": 1}}}


def _fit(serial: int | None, manufacturer: int = 1) -> bytes:  # 1 is Garmin, 260 Zwift
    created = dt.datetime(2026, 12, 8, 7, tzinfo=dt.UTC)
    file_id = {"type": 4, "manufacturer": manufacturer, "product": 3113, "time_created": created}
    if serial is not None:
        file_id["serial_number"] = serial
    return sim_fit.encode_fit([("file_id", file_id)])


class _Official:
    """The Personal API's answers: no deviceId, no bookkeeping flags."""

    listing_lacks = PersonalApiClient.listing_lacks
    summary_lacks = PersonalApiClient.summary_lacks

    def __init__(self, listing=OFFICIAL, detail=DETAIL_OFFICIAL, serial=SERIAL, manufacturer=1):
        self.listing, self.detail, self.serial, self.manufacturer = listing, detail, serial, manufacturer

    def get_activities_by_date(self, start, end=None):
        return [copy.deepcopy(self.listing)]

    def get_activity(self, activity_id):
        return copy.deepcopy(self.detail)

    def get_activity_weather(self, activity_id):
        return None

    def download_activity(self, activity_id, dl_fmt=None):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"{activity_id}_ACTIVITY.fit", _fit(self.serial, self.manufacturer))
        return buf.getvalue()


def _sync(client):
    with open_session() as s:
        sync_activities(s, client, dt.date(2026, 12, 1), dt.date(2026, 12, 9), zone=ZONE)
    with open_session() as s:
        return s.execute(select(RawActivity.raw_data, RawActivity.detail_data, RawActivity.processed)).one()


def test_a_stored_row_keeps_what_the_official_answer_lacks_and_is_not_reprocessed():
    with use_athlete(provision_user("luka@example.com")):
        with open_session() as s:
            s.add(RawActivity(provider="garmin", provider_activity_id="101", raw_data=STORED,
                              detail_data=DETAIL_STORED, weather_data={"temp": 4}, fit_data=_fit(SERIAL),
                              generated_by="sync", processed=True))
        raw, detail, processed = _sync(_Official())
    assert raw == STORED and detail == DETAIL_STORED  # nothing lost, nothing rewritten
    assert processed is True  # so no FIT re-parse for an unchanged activity


def test_a_new_value_in_the_official_answer_still_lands():
    with use_athlete(provision_user("luka@example.com")):
        with open_session() as s:
            s.add(RawActivity(provider="garmin", provider_activity_id="101", raw_data=STORED,
                              detail_data=DETAIL_STORED, fit_data=_fit(SERIAL), generated_by="sync", processed=True))
        raw, detail, processed = _sync(_Official(listing={**OFFICIAL, "activityName": "Easy run"},
                                                 detail={**DETAIL_OFFICIAL, "summaryDTO": {"directWorkoutRpe": 40}}))
    assert raw["activityName"] == "Easy run" and raw["deviceId"] == SERIAL
    assert detail["summaryDTO"] == {"directWorkoutRpe": 40} and detail["metadataDTO"]["agentString"] == "x"
    assert processed is False


def test_a_key_the_answer_drops_elsewhere_stays_gone():
    # A cleared RPE, or a re-typed activity's old parent type, is gone at Garmin too.
    stored_detail = {**DETAIL_STORED, "summaryDTO": {"directWorkoutRpe": 30, "directWorkoutFeel": 50}}
    stored_raw = {**STORED, "activityType": {**STORED["activityType"], "parentTypeId": 17}}
    with use_athlete(provision_user("luka@example.com")):
        with open_session() as s:
            s.add(RawActivity(provider="garmin", provider_activity_id="101", raw_data=stored_raw,
                              detail_data=stored_detail, fit_data=_fit(SERIAL), generated_by="sync", processed=True))
        raw, detail, _ = _sync(_Official())
    assert "directWorkoutFeel" not in detail["summaryDTO"] and "parentTypeId" not in raw["activityType"]
    assert raw["activityType"]["isHidden"] is False and raw["deviceId"] == SERIAL  # the listed paths stay


def test_a_new_activity_takes_its_device_from_a_garmin_fit_only():
    with use_athlete(provision_user("luka@example.com")):
        raw, _, _ = _sync(_Official())
    assert raw["deviceId"] == SERIAL
    for email, client in (("a@example.com", _Official(serial=None)), ("b@example.com", _Official(manufacturer=260))):
        with use_athlete(provision_user(email)):
            raw, _, _ = _sync(client)  # no serial, or another maker's: no device
        assert "deviceId" not in raw


def test_the_unofficial_route_still_stores_garmins_latest_payload():
    class _Unofficial(_Official):
        listing_lacks = summary_lacks = frozenset()

    with use_athlete(provision_user("luka@example.com")):
        with open_session() as s:
            s.add(RawActivity(provider="garmin", provider_activity_id="101", raw_data=STORED,
                              fit_data=_fit(SERIAL), generated_by="sync", processed=True))
        raw, _, _ = _sync(_Unofficial())
    assert raw == OFFICIAL


def test_keep_stored_copies_only_the_named_paths_and_never_overrides_a_value():
    stored = {"a": 9, "b": {"c": 8, "d": {"e": 1}, "x": 0}, "f": 3, "g": {"h": 1}}
    paths = frozenset({"a", "b.d", "f", "g.h"})
    assert keep_stored({"a": 1, "b": {"c": 2}}, stored, paths) == {"a": 1, "b": {"c": 2, "d": {"e": 1}}, "f": 3}
    assert keep_stored({"a": 1}, None, paths) == {"a": 1}
    assert garmin_fit_serial(b"not a fit") is None
