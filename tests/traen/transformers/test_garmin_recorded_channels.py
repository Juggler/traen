"""What a session recorded decides what the Garmin transform reads from it (bug hunt WP2).

- BH-02: a second without an HR reading is unknown, not rest. The HR load sums the
  observed seconds and scales them to the timer, a ride with no reading at all takes
  the duration fallback, and a power dropout is no 0 W second in the histogram.
- BH-18: the intent metric follows the channels the activity recorded. A ride without
  a power meter is classified on its HR, a run without a speed channel on its HR.
- BH-19: a rep read off its lap keeps the lap's timer duration and speed across an
  auto-pause inside it.
- BH-46 (in part): a pause-filled second is no intensity sample inside a bout.
- A second without a reading — a dropout, or WP1's missing sample inside a hole the watch
  never filled — is unknown: no intensity sample and no rest.
- BH-68: fallback splits (a FIT with no lap message) carry stream offsets, so each
  reads its zones from its own records.
- BH-07: a FIT whose watch clock jumped forward carries the ``clock_jump`` anomaly.

The FIT shapes are synthesized in the shapes the read-only census recorded: strap
dropouts of tens of seconds to minutes, road rides without a power meter under an FTP,
a strap-less Zwift ride writing HR 0, auto-pause gaps the parser pause-fills. A
pause-filled sample is built both ways the parser may write it (zeros today, None once
WP1's parser lands), so the transform is held to both.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.traen.transformers import fit_factory as ff
from traen.analytics.zones_view import TransformAnchor, transform_zone_sets
from traen.enums import LoadBasis, SportType
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession, parse_fit
from traen.transformers.garmin import (
    PEAK_SERIES_BREAK_S,
    GarminTransformer,
    _peak_powers,
)
from traen.transformers.peak_calculator import PeakWindow
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

T0 = datetime(2026, 10, 14, 6, 0, tzinfo=timezone.utc)

#: A ride's three strap dropouts — 40 s, 2 min 20 s and 7 min, ten minutes in all —
#: as ``(first second, length)``.
STRAP_DROPOUTS = ((720, 40), (1500, 140), (2400, 420))


def _record(second: int, **values) -> FitRecord:
    fields = {"hr": None, "power": None, "speed": None, "cadence": None, "position": None, "altitude": 12.0}
    fields.update(values)
    return FitRecord(timestamp=T0 + timedelta(seconds=second), **fields)


def _pause_record(second: int, fill: int | None) -> FitRecord:
    """A pause-filled second: zeros as today's gap-fill writes it, or None once WP1's lands."""
    return FitRecord(
        timestamp=T0 + timedelta(seconds=second),
        hr=fill,
        power=fill,
        speed=None if fill is None else 0.0,
        cadence=fill,
        position=None,
        altitude=12.0,
        is_pause=True,
    )


#: A strap's reading of a steady effort: a few beats either side of the mean, on a 10 s cycle.
_HR_WAVE = (-5, -3, -1, 1, 3, 5, 3, 1, -1, -3)


def _wavy_hr(second: int, base: int) -> int:
    """HR wandering around ``base`` (its exact mean) as a strap reads a steady effort."""
    return base + _HR_WAVE[second % 10]


def _in_dropout(second: int) -> bool:
    return any(start <= second < start + length for start, length in STRAP_DROPOUTS)


def _fit(records: list[FitRecord], sport: str, *, laps: list[FitLap] | None = None) -> FitData:
    timer = sum(1 for r in records if not r.is_pause)
    distance = sum(r.speed or 0.0 for r in records)
    return FitData(
        records=records,
        laps=laps or [],
        session=FitSession(sport=sport, total_time_s=float(timer), total_distance_m=distance,
                           total_elapsed_s=float(len(records)), start_time=T0),
    )


def _listing(type_key: str, *, type_id: int, parent_type_id: int, duration_s: float, distance_m: float | None,
             average_hr: float | None, **extra) -> dict:
    """A listing row in the census's key names (a ride without a power meter carries no
    ``avgPower`` or ``normPower`` at all, as the census shows)."""
    row = {
        "activityId": 21_000_000_001,
        "activityName": "Morning session",
        "activityType": {"typeId": type_id, "typeKey": type_key, "parentTypeId": parent_type_id,
                         "isHidden": False, "restricted": False, "trimmable": True},
        "eventType": {"typeId": 9, "typeKey": "uncategorized", "sortOrder": 10},
        "startTimeGMT": T0.strftime("%Y-%m-%d %H:%M:%S"),
        "startTimeLocal": (T0 + timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
        "duration": duration_s,
        "elapsedDuration": duration_s,
        "movingDuration": duration_s,
        "distance": distance_m,
        "averageHR": average_hr,
        "maxHR": None if average_hr is None else average_hr + 12.0,
        "manualActivity": False,
        "parent": False,
        "lapCount": 1,
        "deviceId": 3_400_000_001,
        "manufacturer": "GARMIN",
        **extra,
    }
    return {key: value for key, value in row.items() if value is not None}


# --- BH-02: the HR load counts observed seconds --------------------------------


def _ride_without_power(*, dropouts: bool) -> FitData:
    records = [
        _record(s, hr=None if dropouts and _in_dropout(s) else _wavy_hr(s, 150), speed=8.0, cadence=88)
        for s in range(3600)
    ]
    return _fit(records, "cycling")


RIDE_LISTING = _listing("road_biking", type_id=10, parent_type_id=2, duration_s=3600.0, distance_m=28_800.0,
                        average_hr=150.0)
HR_RIDE_METRICS = {"lthr_bike": 160, "resting_hr": 50, "max_hr_bike": 186}


def test_a_strap_dropout_costs_an_hr_scored_ride_no_load():
    """A ride without a power meter and no FTP is scored on HR. Ten of its sixty minutes
    lost to the strap used to score as ten minutes at 0 bpm: a sixth of the load gone."""
    transformer = GarminTransformer()
    complete = transformer.transform(RIDE_LISTING, HR_RIDE_METRICS, _ride_without_power(dropouts=False))
    dropped = transformer.transform(RIDE_LISTING, HR_RIDE_METRICS, _ride_without_power(dropouts=True))
    summary = transformer.transform(RIDE_LISTING, HR_RIDE_METRICS, None)

    assert complete.load_basis == dropped.load_basis == summary.load_basis == LoadBasis.HR
    assert dropped.load_score == pytest.approx(complete.load_score, rel=0.01)
    assert dropped.load_score == pytest.approx(summary.load_score, rel=0.01)
    assert "hr_dropouts" in (dropped.anomalies or [])  # the dropout is still named


@pytest.mark.parametrize("reading", [None, 0], ids=["no_hr_field", "zwift_writes_zero"])
def test_a_ride_with_no_hr_reading_takes_the_duration_load(reading):
    """No second with a heart rate: no HR load at all, so the flat duration fallback runs.
    A strap-less Zwift ride writes ``heart_rate = 0`` on every record (the census shape),
    and 0 bpm is no reading either — it used to score load 0 on the HR basis, bin an hour
    of false Z1 and classify the ride from a stream of zeros."""
    records = [_record(s, hr=reading, power=180 + s % 40, speed=8.3, cadence=88) for s in range(3600)]
    listing = _listing("virtual_ride", type_id=152, parent_type_id=2, duration_s=3600.0, distance_m=29_880.0,
                       average_hr=None, avgPower=200.0, normPower=205.0, manufacturer="ZWIFT")

    result = GarminTransformer().transform(listing, {"lthr_bike": 165, "resting_hr": 50}, _fit(records, "cycling"))

    assert result.load_basis == LoadBasis.DURATION
    assert result.load_score == pytest.approx(DURATION_FALLBACK_TSS_PER_HOUR[SportType.BIKE], abs=0.1)
    assert result.zone_distribution is None
    assert result.splits and all(split.zone_hr is None and split.avg_hr is None for split in result.splits)
    assert result.session_intent["primary"] == "unclassified"  # nothing recorded to classify against an anchor
    assert "hr_dropouts" not in (result.anomalies or [])  # no strap read, so none dropped out


def test_a_strap_dropout_leaves_a_runs_hr_load_whole():
    """A run's HR load is kept beside its pace load (D3) and read against it as
    ``run_load_gap``; a dropout used to pull it down by the dropout share."""
    def run(dropouts: bool) -> FitData:
        return _fit(
            [_record(s, hr=None if dropouts and _in_dropout(s) else _wavy_hr(s, 152), speed=3.0, cadence=172)
             for s in range(3600)],
            "running",
        )

    listing = _listing("running", type_id=1, parent_type_id=17, duration_s=3600.0, distance_m=10_800.0,
                       average_hr=152.0)
    metrics = {"threshold_speed": 3.6, "lthr_run": 172, "resting_hr": 48}
    transformer = GarminTransformer()
    complete = transformer.transform(listing, metrics, run(dropouts=False))
    dropped = transformer.transform(listing, metrics, run(dropouts=True))

    assert complete.load_basis == dropped.load_basis == LoadBasis.PACE
    assert dropped.hr_load_score == pytest.approx(complete.hr_load_score, rel=0.01)


def test_a_power_dropout_is_no_zero_watt_second_in_the_histogram():
    """Coasting is a real 0 W and stays in the bike histogram; a second the meter did not
    report is no reading and must not be binned as easy riding."""
    records = []
    for s in range(3600):
        if 1200 <= s < 1800:
            power = None  # ten minutes the meter dropped out
        elif 3000 <= s < 3120:
            power = 0  # two minutes coasting downhill
        else:
            power = 190 + s % 20
        records.append(_record(s, hr=_wavy_hr(s, 140), power=power, speed=8.0, cadence=85 if power else 0))
    listing = _listing("road_biking", type_id=10, parent_type_id=2, duration_s=3600.0, distance_m=28_800.0,
                       average_hr=140.0, avgPower=175.0, normPower=182.0)

    result = GarminTransformer().transform(listing, {"ftp": 250, "lthr_bike": 165, "resting_hr": 50},
                                           _fit(records, "cycling"))

    bins = result.intensity_histogram["bins"]
    assert bins["<50"] == 120  # the coasting, and only the coasting
    assert sum(bins.values()) == 3000  # every second with a power reading, and no other


def _hole_ride(*, hole: bool) -> FitData:
    """75 min at about 205 W; with ``hole``, minutes 35 to 48 are a hole the app never
    recorded (WP1's missing sample: timer time, every reading None; the census's long
    Zwift holes have elapsed equal to timer)."""
    return _fit(
        [_missing_record(s) if hole and 2100 <= s < 2880
         else _record(s, hr=_wavy_hr(s, 148), power=205 + s % 11 - 5, speed=9.1, cadence=88)
         for s in range(4500)],
        "cycling",
    )


def test_a_hole_is_no_zero_watt_stretch_in_np_the_load_or_the_peaks():
    """A listing without ``normPower`` takes the stream NP. The hole's 13 minutes read as
    0 W pulled NP and the load down by its share, fired ``np_below_avg`` against Garmin's
    average, and stored a 60 min "best" a fifth of which was the hole. NP reads the
    readings alone; the peak windows never span the hole."""
    listing = _listing("virtual_ride", type_id=152, parent_type_id=2, duration_s=4500.0, distance_m=40_950.0,
                       average_hr=148.0, avgPower=205.0, manufacturer="ZWIFT")
    metrics = {"ftp": 260, "lthr_bike": 168, "resting_hr": 50}
    transformer = GarminTransformer()
    whole = transformer.transform(listing, metrics, _hole_ride(hole=False))
    holed = transformer.transform(listing, metrics, _hole_ride(hole=True))

    assert holed.weighted_power == whole.weighted_power == 205
    assert holed.load_basis == LoadBasis.POWER
    assert holed.load_score == pytest.approx(whole.load_score, rel=0.01)
    assert "np_below_avg" not in (holed.anomalies or [])
    assert holed.peak_power_20min == whole.peak_power_20min

    def hour_best(result) -> float | None:
        hour = [e["value"] for e in result.peak_efforts
                if e["effort_type"] == "power" and e["duration_seconds"] == 3600]
        return hour[0] if hour else None

    assert hour_best(whole) == 205
    assert hour_best(holed) is None  # no hour of readings without the hole in it


def test_a_short_power_gap_stays_in_place_and_a_long_one_breaks_the_peak_series():
    """A gap of up to a minute stays a positional 0 W, so no window joins the efforts on
    either side of it; a longer one breaks the series, and a window never spans it. The
    offsets stay in active-record seconds."""
    short = _peak_powers([300] * 120 + [None] * 30 + [300] * 150)
    assert short["peak_power_5min"] == PeakWindow(value=270, start_index=0)

    long = _peak_powers([300] * 120 + [None] * (PEAK_SERIES_BREAK_S + 30) + [100] * 600)
    assert long["peak_power_1min"] == PeakWindow(value=300, start_index=0)
    # Read as 0 W, the gap made a 150 W "5 min best" out of 300 W, 90 s of nothing and 100 W.
    assert long["peak_power_5min"] == PeakWindow(value=100, start_index=120 + PEAK_SERIES_BREAK_S + 30)


# --- BH-18: the intent metric follows the recorded channels ----------------------


def _threshold_ride_without_power() -> FitData:
    """15 min easy, 2 x 15 min at threshold HR with 5 min between, 10 min easy; HR and
    speed, no power meter (H2's probe shape)."""
    segments = [(900, 120, 7.0), (900, 164, 10.0), (300, 125, 7.0), (900, 165, 10.0), (600, 118, 7.0)]
    records, second = [], 0
    for seconds, hr, speed in segments:
        for _ in range(seconds):
            records.append(_record(second, hr=hr, speed=speed, cadence=85))
            second += 1
    return _fit(records, "cycling")


def test_a_ride_without_a_power_meter_is_classified_on_its_hr():
    """With an FTP on file the intent stream used to be the ride's power, which it never
    recorded: two threshold blocks read as an hour of recovery."""
    fit = _threshold_ride_without_power()
    listing = _listing("road_biking", type_id=10, parent_type_id=2, duration_s=3600.0, distance_m=30_900.0,
                       average_hr=145.0)
    lthr_only = {"lthr_bike": 165, "resting_hr": 50, "max_hr_bike": 185}
    transformer = GarminTransformer()

    with_ftp = transformer.transform(listing, {**lthr_only, "ftp": 250}, fit).session_intent
    without_ftp = transformer.transform(listing, lthr_only, fit).session_intent

    assert without_ftp["primary"] == "threshold"
    assert with_ftp["primary"] == without_ftp["primary"]
    assert with_ftp["work_intensity_basis"] == "avg_hr/lthr_bike"
    # No meter, so the whole-session ratio is HR / LTHR, and is stored as such (item 29d).
    assert with_ftp["intensity_ratio_basis"] == "avg_hr/lthr_bike"
    assert with_ftp["intensity_band_summary"] == without_ftp["intensity_band_summary"]


def test_a_run_without_a_speed_channel_is_classified_on_its_hr():
    """A treadmill run without a foot pod records HR and no speed; a threshold pace on
    file used to make its intent stream a speed it never recorded."""
    segments = [(600, 132), (1800, 168), (600, 130)]
    records, second = [], 0
    for seconds, hr in segments:
        for _ in range(seconds):
            records.append(_record(second, hr=_wavy_hr(second, hr), cadence=170))
            second += 1
    fit = _fit(records, "running")
    listing = _listing("treadmill_running", type_id=18, parent_type_id=1, duration_s=3000.0, distance_m=None,
                       average_hr=155.0)
    lthr_only = {"lthr_run": 172, "resting_hr": 48, "max_hr_run": 190}
    transformer = GarminTransformer()

    with_pace = transformer.transform(listing, {**lthr_only, "threshold_speed": 4.0}, fit).session_intent
    without_pace = transformer.transform(listing, lthr_only, fit).session_intent

    assert without_pace["primary"] not in ("recovery", "unclassified")
    assert with_pace["primary"] == without_pace["primary"]
    assert with_pace["work_intensity_basis"] == "avg_hr/lthr_run"
    assert with_pace["intensity_ratio_basis"] == "avg_hr/lthr_run"


# --- BH-19 and BH-46: a rep read off its lap, across an auto-pause ----------------


def _paused_rep_run(pause_fill: int | None) -> FitData:
    """10 min warm-up, 4 x 1000 m in 240 s of timer with 2 min jogs, 10 min cool-down,
    every block its own manual lap. The watch auto-paused for 60 s in the middle of rep 2:
    no records, which the parser pause-fills to keep the stream on the wall clock."""
    records: list[FitRecord] = []
    laps: list[FitLap] = []
    second = 0

    def block(seconds: int, speed: float, hr: int, *, distance: float, pause_at: int | None = None) -> None:
        nonlocal second
        start = second
        for i in range(seconds):
            if i == pause_at:
                for _ in range(60):
                    records.append(_pause_record(second, pause_fill))
                    second += 1
            records.append(_record(second, hr=hr, speed=speed, cadence=88))
            second += 1
        laps.append(FitLap(start=T0 + timedelta(seconds=start), duration_s=seconds, distance_m=distance,
                           avg_hr=hr, max_hr=hr + 5, avg_power=None, avg_cadence=88, trigger="manual"))

    block(600, 2.8, 130, distance=1680.0)
    for rep in range(4):
        block(240, 1000 / 240, 165, distance=1000.0, pause_at=120 if rep == 1 else None)
        if rep < 3:
            block(120, 2.5, 140, distance=300.0)
    block(600, 2.8, 135, distance=1680.0)
    return _fit(records, "running", laps=laps)


RUN_METRICS = {"threshold_speed": 4.0, "lthr_run": 175, "resting_hr": 50}


@pytest.mark.parametrize("pause_fill", [0, None], ids=["zero_filled_pause", "none_filled_pause"])
def test_a_rep_keeps_its_laps_timer_across_an_auto_pause(pause_fill):
    """The rep's lap says 1000 m in 240 s; its bout used to divide that distance by the
    wall-clock span, pause included, and report the rep 60 s long at 5:00/km."""
    fit = _paused_rep_run(pause_fill)
    listing = _listing("running", type_id=1, parent_type_id=17, duration_s=2760.0, distance_m=8260.0,
                       average_hr=150.0)

    # The zone sets the sync hands the transform: its metrics' own anchors (E-S169).
    zone_sets = transform_zone_sets({field: TransformAnchor(value=value, status="fresh")
                                     for field, value in RUN_METRICS.items()})
    result = GarminTransformer().transform(listing, RUN_METRICS, fit, zone_sets)

    bouts = [bout for interval_set in result.interval_analysis["sets"] for bout in interval_set["bouts"]]
    assert len(bouts) == 4
    for bout in bouts:
        assert bout["duration_sec"] == 240
        assert bout["avg_speed"] == pytest.approx(1000 / 240, abs=0.01)
        assert bout["distance_m"] == 1000.0


@pytest.mark.parametrize("pause_fill", [0, None], ids=["zero_filled_pause", "none_filled_pause"])
def test_a_pause_inside_a_rep_is_no_easy_minute(pause_fill):
    """BH-46, in part: the pause-filled seconds inside rep 2's lap window are no intensity
    samples, so they add no easy minute to the band summary, and the rep reads as its
    240 recorded seconds."""
    fit = _paused_rep_run(pause_fill)
    listing = _listing("running", type_id=1, parent_type_id=17, duration_s=2760.0, distance_m=8260.0,
                       average_hr=150.0)

    intent = GarminTransformer().transform(listing, RUN_METRICS, fit).session_intent

    bands = intent["intensity_band_summary"]
    assert bands.get("easy", 0.0) == 0.0
    assert sum(bands.values()) == pytest.approx(4 * 240 / 60, abs=0.01)


# --- A second without a reading is unknown, never 0 intensity ----------------------


def _missing_record(second: int) -> FitRecord:
    """WP1's missing sample: a timer second inside a hole over 60 s that the pause budget
    did not cover — on the timeline, every reading None, neither pause nor interpolated."""
    return FitRecord(timestamp=T0 + timedelta(seconds=second), hr=None, power=None, speed=None, cadence=None,
                     position=None, altitude=None)


def test_a_hole_the_watch_never_filled_is_no_rest():
    """75 min steady at 0.87 of FTP, 13 of them a hole the app never recorded (the census's
    long Zwift holes, elapsed equal to timer). Read as 0 W, the hole was a rest that cut
    the ride in two and handed its label to the band reader as a structured session."""
    def ride(hole: bool) -> FitData:
        return _fit(
            [_missing_record(s) if hole and 2100 <= s < 2880
             else _record(s, hr=_wavy_hr(s, 142), power=225 + s % 9 - 4, speed=9.0, cadence=86)
             for s in range(4500)],
            "cycling",
        )

    listing = _listing("virtual_ride", type_id=152, parent_type_id=2, duration_s=4500.0, distance_m=40_500.0,
                       average_hr=142.0, avgPower=225.0, manufacturer="ZWIFT")
    metrics = {"ftp": 260, "lthr_bike": 168, "resting_hr": 50}
    transformer = GarminTransformer()
    whole = transformer.transform(listing, metrics, ride(hole=False)).session_intent
    holed = transformer.transform(listing, metrics, ride(hole=True)).session_intent

    assert (holed["primary"], holed["label_source"]) == (whole["primary"], whole["label_source"])
    assert holed["intensity_band_summary"] == {"tempo": 62.0}  # the 75 minutes less the 13 unread


def test_a_speed_dropout_inside_a_rep_is_no_easy_second():
    """6 x 3 min with 2 min jogs under time-triggered laps (a structured workout: the
    stream is read). A 20 s GPS-speed dropout inside rep 3 used to be 20 easy seconds of
    the rep; it is unread time of a rep that still lasted its 180 timer seconds."""
    def run(dropout: bool) -> FitData:
        records: list[FitRecord] = []
        laps: list[FitLap] = []
        second = 0

        def block(seconds: int, speed: float, hr: int, *, lost: range = range(0)) -> None:
            nonlocal second
            start = second
            for i in range(seconds):
                records.append(_record(second, hr=hr, speed=None if i in lost else speed, cadence=180))
                second += 1
            laps.append(FitLap(start=T0 + timedelta(seconds=start), duration_s=seconds, distance_m=None,
                               avg_hr=hr, max_hr=hr + 5, avg_power=None, avg_cadence=180, trigger="time"))

        block(600, 2.9, 135)
        for rep in range(6):
            block(180, 4.62, 170, lost=range(80, 100) if dropout and rep == 2 else range(0))
            if rep < 5:
                block(120, 2.4, 140)
        block(600, 2.7, 140)
        return _fit(records, "running", laps=laps)

    listing = _listing("running", type_id=1, parent_type_id=17, duration_s=2880.0, distance_m=9_400.0,
                       average_hr=150.0)
    transformer = GarminTransformer()
    whole = transformer.transform(listing, RUN_METRICS, run(dropout=False))
    lost = transformer.transform(listing, RUN_METRICS, run(dropout=True))

    bands = lost.session_intent["intensity_band_summary"]
    assert "easy" not in bands
    whole_minutes = sum(whole.session_intent["intensity_band_summary"].values())
    assert sum(bands.values()) == pytest.approx(whole_minutes - 20 / 60, abs=0.05)
    reps = [bout for interval_set in lost.interval_analysis["sets"] for bout in interval_set["bouts"]]
    assert [bout["duration_sec"] for bout in reps] == [180] * 6


def test_a_standing_rest_with_the_timer_running_is_a_rest():
    """A recorded 0.0 m/s is a reading, so 90 s stood on the line between reps, the timer
    running, is a rest: the six reps of a structured session stay six. This holds on a FIT
    only once the parser keeps a recorded 0.0 instead of reading it as None (WP1, BH-01):
    a None is passed over as unknown, and the reps would merge."""
    records: list[FitRecord] = []
    laps: list[FitLap] = []
    second = 0

    def block(seconds: int, speed: float, hr: int) -> None:
        nonlocal second
        start = second
        for _ in range(seconds):
            records.append(_record(second, hr=hr, speed=speed, cadence=0 if speed == 0.0 else 180))
            second += 1
        laps.append(FitLap(start=T0 + timedelta(seconds=start), duration_s=seconds, distance_m=speed * seconds,
                           avg_hr=hr, max_hr=hr + 5, avg_power=None, avg_cadence=180, trigger="time"))

    block(600, 2.8, 132)
    for rep in range(6):
        block(180, 4.62, 168)
        if rep < 5:
            block(90, 0.0, 150)
    block(600, 2.7, 138)
    listing = _listing("track_running", type_id=8, parent_type_id=1, duration_s=float(second),
                       distance_m=8_289.6, average_hr=150.0)

    result = GarminTransformer().transform(listing, RUN_METRICS, _fit(records, "running", laps=laps))

    reps = [bout for interval_set in result.interval_analysis["sets"] for bout in interval_set["bouts"]]
    assert [bout["duration_sec"] for bout in reps] == [180] * 6


# --- BH-68: fallback splits read their own records --------------------------------


@pytest.mark.parametrize("pause_fill", [0, None], ids=["zero_filled_pause", "none_filled_pause"])
def test_fallback_splits_read_their_zones_from_their_own_records(pause_fill):
    """A FIT with no lap message is split every 5 min of riding. The splits used to walk
    the wall-clock stream by their riding time, so every split after a pause read the
    seconds of the split before it."""
    records = [_record(s, hr=135, power=150, speed=7.5, cadence=85) for s in range(600)]
    records += [_pause_record(600 + s, pause_fill) for s in range(300)]
    records += [_record(900 + s, hr=165, power=280, speed=9.5, cadence=92) for s in range(600)]
    listing = _listing("road_biking", type_id=10, parent_type_id=2, duration_s=1200.0, distance_m=10_200.0,
                       average_hr=150.0, avgPower=215.0, normPower=232.0)

    result = GarminTransformer().transform(listing, {"ftp": 250, "lthr_bike": 170, "resting_hr": 50},
                                           _fit(records, "cycling"))

    splits = result.splits
    assert [split.duration_seconds for split in splits] == [300, 300, 300, 300]
    assert [split.stream_offset_s for split in splits] == [0, 300, 900, 1200]
    assert [split.zone_power for split in splits] == [{"Z2": 300}, {"Z2": 300}, {"Z5": 300}, {"Z5": 300}]


# --- BH-07: a clock jump is named ----------------------------------------------------


def test_a_clock_jump_is_named_and_a_clean_run_is_not():
    """WP1's parser cuts a forward jump of the watch's clock out of the timeline and says by
    how much (``FitData.clock_jump_s``), so the load and the zones are the recorded run's
    (``test_fit_census_shapes``). The row still names the jump: every record, lap and length
    after it was moved back to close the gap. The run is the census's shape, in FIT bytes."""
    jumped, clean = ff.run_with_a_clock_jump(), ff.run_with_a_clock_jump(jump_s=0)
    jumped_fit, clean_fit = parse_fit(jumped.fit_bytes), parse_fit(clean.fit_bytes)
    assert jumped_fit.clock_jump_s > 0
    assert clean_fit.clock_jump_s == 0
    metrics = {"lthr_run": 172, "resting_hr": 50}

    jumped_result = GarminTransformer().transform(jumped.listing, metrics, jumped_fit)
    clean_result = GarminTransformer().transform(clean.listing, metrics, clean_fit)
    assert "clock_jump" in (jumped_result.anomalies or [])
    assert "clock_jump" not in (clean_result.anomalies or [])
