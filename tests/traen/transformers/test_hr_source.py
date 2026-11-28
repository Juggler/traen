"""hr_source — which sensor produced the HR stream (LTHR spec, phase 1).

Wrist optical HR degrades exactly where a threshold test is measured, so an
LTHR derived from a wrist trace is not evidence. The FIT already says which
sensor was used in its ``device_info`` messages; the parser used to walk past
them. These tests pin the classification and the wiring that carries it to the
row.

The rule that matters: PAIRED_SENSOR needs positive evidence, of which there
are two forms — a device_info announcing an HR sensor, or an app-authored file
carrying HR at all (its creator has no onboard HR sensor, so the stream can
only be an external device; owner ruling 2026-08-20). Everything else is
UNKNOWN, never an assumed negative — callers gate on PAIRED_SENSOR, so a wrong
guess either fabricates evidence for a threshold or silently bins a valid test.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.traen.transformers.fit_factory import make_run_fit_data, zwift_ride_without_hr_strap
from traen.enums import HrSource
from traen.transformers.fit_parser import (
    FitData,
    FitDeviceInfo,
    FitRecord,
    FitSession,
    classify_hr_source,
    parse_fit,
)
from traen.transformers.garmin import GarminTransformer

_ZWIFT_FIT = Path(__file__).parent / "fixtures" / "zwift_app_authored.fit"


def _fit(
    *device_infos: FitDeviceInfo, hr: int | None = 150, creator: str | None = "garmin"
) -> FitData:
    start = datetime(2026, 7, 31, 6, 0, tzinfo=timezone.utc)
    records = [
        FitRecord(
            timestamp=start + timedelta(seconds=i), hr=hr, power=None,
            speed=3.0, cadence=170, position=None, altitude=None,
        )
        for i in range(10)
    ]
    return FitData(
        records=records,
        laps=[],
        session=FitSession(sport="running", total_time_s=10, total_distance_m=30.0),
        device_infos=list(device_infos),
        creator_manufacturer=creator,
    )


def _device(**kw) -> FitDeviceInfo:
    base = {
        "device_type": None, "antplus_device_type": None, "ant_device_type": None,
        "source_type": None, "manufacturer": None, "product": None,
    }
    return FitDeviceInfo(**(base | kw))


_WATCH = _device(device_type="fitness_equipment", source_type="local", manufacturer="garmin")


# ── classification ───────────────────────────────────────────────────────────


def test_antplus_heart_rate_device_is_a_paired_sensor():
    fit = _fit(_WATCH, _device(antplus_device_type="heart_rate", source_type="antplus"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_undecoded_antplus_type_number_still_reads_as_a_paired_sensor():
    """fitparse resolves a known enum to its profile name, but leaves an
    unprofiled value as the raw int — 120 is heart_rate."""
    fit = _fit(_WATCH, _device(antplus_device_type=120, source_type="antplus"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_bluetooth_strap_is_a_paired_sensor():
    fit = _fit(_WATCH, _device(device_type="heart_rate", source_type="bluetooth_low_energy"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_bluetooth_strap_reported_as_a_RAW_NUMBER_is_a_paired_sensor():
    """The regression. `device_info.device_type` is a SUBFIELD whose enum is
    chosen by `source_type`, and fitparse has no `ble_device_type` in its
    profile at all — so a Bluetooth-paired strap arrives as the bare int 1,
    never as the string above.

    Measured against production FITs on 2026-08-10: every Bluetooth-paired
    strap in the archive was classifying as WRIST_OPTICAL because 1 was being
    read against the ANT+ table (where it is `antfs`) instead of the BLE one
    (where it is heart_rate). The test that was supposed to cover this passed
    a decoded name the real parser never produces.
    """
    fit = _fit(_WATCH, _device(device_type=1, source_type="bluetooth_low_energy"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_antplus_device_type_1_is_NOT_heart_rate():
    """The other half of the same rule: 1 means heart_rate only under BLE. In
    the ANT+ enum it is `antfs`, so reading one table for both sources would
    now fabricate a strap instead of missing one."""
    fit = _fit(_WATCH, _device(device_type=1, source_type="antplus"))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL


def test_app_authored_fit_with_unannounced_hr_is_a_paired_sensor():
    """The second regression (2026-08-19 FTP test), at its final answer. Zwift
    writes exactly one device_info — its own creator record — and never
    announces the sensors it paired, so a chest-strap ride arrives with HR and
    no announcement. The old fallback asserted WRIST_OPTICAL off a premise
    ("on a Garmin watch") that an app-authored file breaks; the 2026-08-20 fix
    first took the cautious UNKNOWN, and the owner's ruling the same day
    upgraded it: the creator is a computer/tablet with no onboard HR sensor,
    so the stream can only be an externally paired device. Hand-built objects
    in Zwift's shape; the fixture test below pins the same shape through FIT
    bytes and the real decoder."""
    zwift_creator = _device(ant_device_type=0, source_type="ant", manufacturer="zwift")
    fit = _fit(zwift_creator, creator="zwift")
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_app_authored_fit_without_hr_is_unknown():
    """The deduction runs off an HR READING — an app-authored file with no HR
    proves nothing and must not ride the creator to a label.

    In production's shape (the 2026-10 census, BH-05): Zwift with no strap
    paired writes ``heart_rate = 0`` on every record, never an absent field.
    This test used to build ``hr=None``, a shape no device sends, and passed
    while the archive's no-strap rides were labelled paired sensors. Built
    from FIT bytes in the census shape, through the real decoder and parser."""
    fit = parse_fit(zwift_ride_without_hr_strap().fit_bytes)
    assert fit.creator_manufacturer == "zwift"
    assert len(fit.device_infos) == 1 and fit.device_infos[0].ant_device_type == 0
    assert classify_hr_source(fit) == HrSource.UNKNOWN


def test_a_pause_sample_is_not_an_hr_reading():
    """The gap-fill writes HR 0 on a pause-filled second, so a file whose only
    "HR" is a pause sample has no reading and stays UNKNOWN."""
    zwift_creator = _device(ant_device_type=0, source_type="ant", manufacturer="zwift")
    fit = _fit(zwift_creator, hr=None, creator="zwift")
    fit.records[5] = replace(fit.records[5], hr=0, power=0, speed=0.0, cadence=0, is_pause=True)
    assert classify_hr_source(fit) == HrSource.UNKNOWN


def test_app_authored_creator_with_no_device_info_at_all_stays_unknown():
    """No real app-authored file has ever arrived without its creator record
    (Zwift always writes one), so a file_id claiming an app author while the
    device section is entirely absent is an unobserved shape — classify it
    conservatively rather than extending the ruling to files nobody has seen."""
    fit = _fit(creator="zwift")
    assert classify_hr_source(fit) == HrSource.UNKNOWN


def test_a_fit_with_no_stated_creator_earns_neither_fallback():
    """A FitData whose file never said who authored it gets no wrist
    assumption — and no paired-sensor deduction either: both fallbacks rest on
    knowing WHO wrote the file, and None creator means neither premise is
    verified."""
    fit = _fit(_WATCH, creator=None)
    assert classify_hr_source(fit) == HrSource.UNKNOWN


def test_ant_legacy_hr_sensor_is_a_paired_sensor():
    """fitparse renames the device_type subfield to `ant_device_type` when the
    message's source_type is legacy ANT — a field the parser never used to
    read, which made the `source_type == "ant"` branch unreachable. Legacy ANT
    shares the ANT+ numbering: 120 is heart_rate."""
    fit = _fit(_WATCH, _device(ant_device_type=120, source_type="ant"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_zwifts_creator_record_is_not_an_hr_sensor():
    """The same renamed subfield with value 0 (Zwift announcing itself) must
    not read as a sensor ANNOUNCEMENT. App-authored files do earn
    PAIRED_SENSOR now, but through the HR-presence deduction — an announcement
    match here would fire before the HR check and label even an HR-less Zwift
    file as a paired sensor."""
    fit = _fit(_device(ant_device_type=0, source_type="ant", manufacturer="zwift"))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL  # garmin creator, so the fallback


def test_device_type_120_with_no_source_stated_is_a_paired_sensor():
    """A device_info can carry device_type 120 with source_type absent, which
    the per-source branches used to discard. 120 exists in no other device-type
    namespace (BLE tops out at 8, local at 12), so it is still unambiguous."""
    fit = _fit(_WATCH, _device(device_type=120))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_device_type_1_with_no_source_stated_stays_ambiguous():
    """1 with no source could be ANT+ `antfs` as well as BLE heart_rate, so it
    must not be read as a strap."""
    fit = _fit(_WATCH, _device(device_type=1))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL


def test_classic_bluetooth_strap_is_a_paired_sensor():
    """source_type `bluetooth` (classic, raw 2) was in neither source table.
    Classic BT has no device-type enum of its own in the FIT profile; the BLE
    numbering is the one that applies, and 1 is heart_rate."""
    fit = _fit(_WATCH, _device(device_type=1, source_type="bluetooth"))
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_a_ble_device_that_is_not_hr_does_not_count():
    """A Bluetooth power meter or footpod is external and is not a heart-rate
    sensor. `ble_device_type` 2 is bike_power."""
    fit = _fit(_WATCH, _device(device_type=2, source_type="bluetooth_low_energy"))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL


def test_the_watchs_own_ble_chipset_is_not_a_strap():
    """`source_type='local'` with a low device_type is the watch's internal
    hardware announcing itself (its BLE chipset, its GPS). Production FITs
    carry several of these on every activity, and matching one would call
    every watch-only run a paired sensor — the exact inverse of the bug."""
    fit = _fit(_device(device_type=1, source_type="local", manufacturer="garmin"))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL


def test_watch_only_with_hr_is_wrist_optical():
    """The watch announced itself, HR was recorded, nothing external appeared."""
    assert classify_hr_source(_fit(_WATCH)) == HrSource.WRIST_OPTICAL


def test_watchs_own_hr_sensor_is_not_a_paired_sensor():
    """source_type 'local' is the watch's internal hardware. Garmin labels it
    device_type=heart_rate too, which is the trap this rule exists for."""
    fit = _fit(_device(device_type="heart_rate", source_type="local", manufacturer="garmin"))
    assert classify_hr_source(fit) == HrSource.WRIST_OPTICAL


def test_no_device_info_at_all_is_unknown_not_optical():
    """A FIT that names no devices proves nothing about the sensor. Calling it
    optical would silently disqualify every valid test in that file."""
    assert classify_hr_source(_fit()) == HrSource.UNKNOWN


def test_no_hr_recorded_is_unknown():
    assert classify_hr_source(_fit(_WATCH, hr=None)) == HrSource.UNKNOWN


def test_factory_fit_data_defaults_to_no_device_infos():
    """The pre-existing fixtures keep working — device_infos is optional."""
    assert make_run_fit_data(duration_s=60, num_laps=1).device_infos == []


# ── the Zwift file ───────────────────────────────────────────────────────────


def test_the_zwift_fit_classifies_paired_sensor():
    """Pinned against FIT bytes in the layout of the incident's Zwift ride
    (``fixtures/zwift_app_authored.fit``, synthesized by its generator beside
    it): ridden with a chest strap that Zwift never announced, it classified
    wrist_optical and the LTHR gate refused it as "wrist" with no wrist device
    anywhere in the loop. Under the 2026-08-20 owner ruling such a ride's HR is
    what it physically has to be: an externally paired sensor.

    Gap 8's lesson (wiki/testing.md, "Pipeline and plan-write
    tests"): a hand-built fixture is not coverage of
    a parser — the BLE bug survived a test that passed a decoded name fitparse
    never emits. This test runs the whole path — fitparse vocabulary, parse_fit
    wiring, classifier — over FIT bytes in the app's layout, decoded by the real
    fitparse, and additionally pins the file's shape so a fitparse upgrade that
    changes the vocabulary fails here rather than silently reclassifying the
    archive."""
    fit = parse_fit(_ZWIFT_FIT.read_bytes())

    assert fit.creator_manufacturer == "zwift"
    # The whole file announces exactly one device: Zwift itself, as the
    # renamed legacy-ANT subfield with a non-HR value.
    assert len(fit.device_infos) == 1
    creator = fit.device_infos[0]
    assert creator.manufacturer == "zwift"
    assert creator.source_type == "ant"
    assert creator.ant_device_type == 0
    assert creator.device_type is None
    assert creator.antplus_device_type is None
    # HR is present throughout — the classification below exercises the
    # unannounced-HR fallback, not the no-HR branch.
    assert any(r.hr is not None for r in fit.records)

    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


# ── the parse branch ─────────────────────────────────────────────────────────


class _FakeField:
    def __init__(self, name, value):
        self.name, self.value = name, value


class _FakeMessage:
    def __init__(self, name, values):
        self.name = name
        self.fields = [_FakeField(k, v) for k, v in values.items()]


def test_parse_fit_collects_device_info_messages():
    """The field names are the fragile part — pin them against fitparse's
    vocabulary rather than only testing the classifier on hand-built objects."""
    messages = [
        _FakeMessage("device_info", {
            "device_type": "heart_rate", "antplus_device_type": "heart_rate",
            "source_type": "antplus", "manufacturer": "wahoo", "garmin_product": None,
        }),
        _FakeMessage("session", {"sport": "running", "total_timer_time": 600.0}),
    ]
    fake = type("F", (), {"parse": lambda self: None, "get_messages": lambda self: iter(messages)})()
    with patch("fitparse.FitFile", return_value=fake):
        fit = parse_fit(b"\x0e\x10irrelevant-because-FitFile-is-patched")

    assert len(fit.device_infos) == 1
    info = fit.device_infos[0]
    assert info.antplus_device_type == "heart_rate"
    assert info.source_type == "antplus"
    assert info.manufacturer == "wahoo"
    assert classify_hr_source(fit) == HrSource.PAIRED_SENSOR


def test_parse_fit_falls_back_to_product_when_garmin_product_absent():
    messages = [_FakeMessage("device_info", {"source_type": "local", "product": 3121})]
    fake = type("F", (), {"parse": lambda self: None, "get_messages": lambda self: iter(messages)})()
    with patch("fitparse.FitFile", return_value=fake):
        fit = parse_fit(b"anything")
    assert fit.device_infos[0].product == 3121


def test_parse_fit_reads_file_id_and_the_ant_renamed_subfield():
    """The two field names the 2026-08-19 fix depends on: `manufacturer` off
    the file_id message, and `ant_device_type` — the name fitparse gives the
    device_type subfield when source_type is legacy ANT."""
    messages = [
        _FakeMessage("file_id", {"manufacturer": "zwift", "product": 0, "type": "activity"}),
        _FakeMessage("device_info", {
            "manufacturer": "zwift", "device_index": "creator",
            "ant_device_type": 0, "source_type": "ant",
        }),
    ]
    fake = type("F", (), {"parse": lambda self: None, "get_messages": lambda self: iter(messages)})()
    with patch("fitparse.FitFile", return_value=fake):
        fit = parse_fit(b"anything")
    assert fit.creator_manufacturer == "zwift"
    assert fit.device_infos[0].ant_device_type == 0
    assert fit.device_infos[0].device_type is None


# ── transformer wiring ───────────────────────────────────────────────────────


@pytest.fixture
def normalized_run():
    return GarminTransformer().normalize({
        "activityId": 1,
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-07-31T06:00:00.0",
        "duration": 600.0,
        "distance": 2000.0,
        "averageHR": 150.0,
        "maxHR": 165.0,
    })


def test_compute_carries_hr_source_off_the_fit(normalized_run):
    fit = _fit(_WATCH, _device(antplus_device_type="heart_rate", source_type="antplus"))
    computed = GarminTransformer().compute(normalized_run, {}, fit)
    assert computed["hr_source"] == HrSource.PAIRED_SENSOR


def test_compute_without_a_fit_leaves_hr_source_none(normalized_run):
    """None means "we never looked" — a different statement from UNKNOWN, and
    the reason the column is nullable rather than defaulting."""
    computed = GarminTransformer().compute(normalized_run, {}, None)
    assert computed["hr_source"] is None
