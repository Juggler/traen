"""Factory for creating FitData objects for testing — avoids needing real FIT files for unit tests.

Since the 2026-10 pipeline bug hunt it also builds real FIT BYTES in the shapes the read-only
production census recorded (the "census shapes" section below), encoded with the tests' FIT
encoder (``fit_encoder``) and decoded by the real ``fitparse`` inside ``parse_fit``. The
census found the suite passing on shapes production never sends (a "no HR" ride modelled as
``hr=None`` where Zwift writes ``heart_rate = 0``; no clock jump, duplicate stamp or long hole
anywhere), so these exist to make the parser meet what the devices actually write. Every value is
synthesized: no athlete's payload, key or date is copied here.

Not a test module: it defines no ``test_*`` function (the ``test-discovery`` harness check
reconciles that).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from tests.traen.transformers import fit_encoder as sim_fit
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession


def make_run_fit_data(
    duration_s: int = 3600,
    distance_m: float = 10000.0,
    avg_hr: int = 145,
    num_laps: int = 10,
    hr_variance: int = 5,
    speeds: list[float] | None = None,
) -> FitData:
    """Generate a synthetic running FitData with realistic second-by-second records."""
    start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(duration_s):
        # Simulate HR oscillation around avg (flat if variance=0)
        if hr_variance > 0:
            hr = avg_hr + (i % (hr_variance * 2)) - hr_variance
        else:
            hr = avg_hr
        if speeds is not None:
            speed = speeds[i % len(speeds)]
        else:
            speed = distance_m / duration_s  # constant pace
        records.append(
            FitRecord(
                timestamp=start + timedelta(seconds=i),
                hr=hr,
                power=None,
                speed=round(speed, 2),
                cadence=170,
                position=None,
                altitude=None,
            )
        )

    lap_duration = duration_s // num_laps
    lap_distance = distance_m / num_laps
    laps = []
    for j in range(num_laps):
        lap_start = start + timedelta(seconds=j * lap_duration)
        lap_records = records[j * lap_duration : (j + 1) * lap_duration]
        lap_hrs = [r.hr for r in lap_records if r.hr]
        laps.append(
            FitLap(
                start=lap_start,
                duration_s=lap_duration,
                distance_m=lap_distance,
                avg_hr=int(sum(lap_hrs) / len(lap_hrs)) if lap_hrs else None,
                max_hr=max(lap_hrs) if lap_hrs else None,
                avg_power=None,
                avg_cadence=170,
            )
        )

    session = FitSession(sport="running", total_time_s=duration_s, total_distance_m=distance_m)
    return FitData(records=records, laps=laps, session=session)


def make_bike_fit_data(
    duration_s: int = 3600,
    distance_m: float = 30000.0,
    avg_power: int = 200,
    avg_hr: int = 140,
    num_laps: int = 6,
    power_variance: int = 30,
) -> FitData:
    """Generate a synthetic cycling FitData with power data."""
    start = datetime(2026, 3, 19, 8, 0, 0, tzinfo=timezone.utc)
    records = []
    for i in range(duration_s):
        if power_variance > 0:
            power = avg_power + (i % (power_variance * 2)) - power_variance
        else:
            power = avg_power
        hr = avg_hr + (i % 10) - 5
        speed = distance_m / duration_s
        records.append(
            FitRecord(
                timestamp=start + timedelta(seconds=i),
                hr=hr,
                power=max(0, power),
                speed=round(speed, 2),
                cadence=85,
                position=None,
                altitude=None,
            )
        )

    lap_duration = duration_s // num_laps
    lap_distance = distance_m / num_laps
    laps = []
    for j in range(num_laps):
        lap_start = start + timedelta(seconds=j * lap_duration)
        lap_records = records[j * lap_duration : (j + 1) * lap_duration]
        lap_powers = [r.power for r in lap_records if r.power is not None]
        lap_hrs = [r.hr for r in lap_records if r.hr]
        laps.append(
            FitLap(
                start=lap_start,
                duration_s=lap_duration,
                distance_m=lap_distance,
                avg_hr=int(sum(lap_hrs) / len(lap_hrs)) if lap_hrs else None,
                max_hr=max(lap_hrs) if lap_hrs else None,
                avg_power=int(sum(lap_powers) / len(lap_powers)) if lap_powers else None,
                avg_cadence=85,
            )
        )

    session = FitSession(sport="cycling", total_time_s=duration_s, total_distance_m=distance_m)
    return FitData(records=records, laps=laps, session=session)


def make_paused_run_fit_data(
    reps: int = 5,
    rep_duration_s: int = 60,
    pause_duration_s: int = 45,
    work_hr: int = 175,
    work_speed: float = 5.0,
) -> FitData:
    """Generate a track-style workout with watch pauses between reps.

    Simulates an athlete pressing pause between reps — no records are emitted
    during pauses, creating timestamp gaps that _fill_timestamp_gaps should fill.
    """
    start = datetime(2026, 3, 19, 6, 0, 0, tzinfo=timezone.utc)
    records: list[FitRecord] = []
    wall_clock = 0

    for rep in range(reps):
        for sec in range(rep_duration_s):
            records.append(
                FitRecord(
                    timestamp=start + timedelta(seconds=wall_clock),
                    hr=work_hr,
                    power=None,
                    speed=work_speed,
                    cadence=185,
                    position=None,
                    altitude=100.0,
                )
            )
            wall_clock += 1

        # Pause: skip ahead in wall-clock time (no records emitted)
        if rep < reps - 1:
            wall_clock += pause_duration_s

    elapsed_s = reps * rep_duration_s
    session = FitSession(
        sport="running",
        total_time_s=elapsed_s,
        total_distance_m=work_speed * elapsed_s,
    )
    return FitData(records=records, laps=[], session=session)


# ---------------------------------------------------------------------------
# Census shapes: real FIT bytes in the layouts production sends (bug hunt, 2026-10)
# ---------------------------------------------------------------------------

#: Every census shape starts here: a Wednesday morning, 10:00 in Copenhagen.
FIT_T0 = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)

#: The FIT product number the shapes give a Garmin watch (any watch: nothing reads it).
WATCH_PRODUCT = 3121

#: The legacy record fields a minority of files still write beside the enhanced pair (the census:
#: legacy ``speed`` in a minority of sampled files, mostly app-authored). The simulator's encoder
#: writes only the enhanced pair (fields 73 and 78), as most device files do; these are the FIT
#: profile's own numbers, scales and offsets for the two legacy fields.
_LEGACY_RECORD_FIELDS = {
    "altitude": sim_fit.Field(2, sim_fit.UINT16, scale=5, offset=500),
    "speed": sim_fit.Field(6, sim_fit.UINT16, scale=1000),
}


class CensusFit(NamedTuple):
    """One census shape: the FIT bytes, the listing row Garmin serves beside them, and the
    session's own clocks and distance (the truth a test measures the transform against)."""

    fit_bytes: bytes
    listing: dict[str, Any]
    timer_s: float
    elapsed_s: float
    distance_m: float | None


Message = tuple[str, dict[str, Any]]


def fit_record(t_s: float, **values: Any) -> Message:
    """A ``record`` message ``t_s`` seconds after :data:`FIT_T0`."""
    return ("record", {"timestamp": FIT_T0 + timedelta(seconds=t_s), **values})


def fit_lap(start_s: float, timer_s: float, *, elapsed_s: float | None = None, **values: Any) -> Message:
    """A ``lap`` message starting ``start_s`` after :data:`FIT_T0`; its elapsed time defaults to its timer."""
    elapsed = timer_s if elapsed_s is None else elapsed_s
    return ("lap", {
        "timestamp": FIT_T0 + timedelta(seconds=start_s + elapsed),
        "start_time": FIT_T0 + timedelta(seconds=start_s),
        "total_timer_time": float(timer_s),
        "total_elapsed_time": float(elapsed),
        **values,
    })


def fit_session(
    sport: str, *, timer_s: float, elapsed_s: float, distance_m: float | None = None,
    sub_sport: str | None = None, **values: Any,
) -> Message:
    """The ``session`` message, starting at :data:`FIT_T0`."""
    return ("session", {
        "timestamp": FIT_T0 + timedelta(seconds=elapsed_s),
        "start_time": FIT_T0,
        "sport": sim_fit.SPORT[sport],
        "sub_sport": sim_fit.SUB_SPORT[sub_sport] if sub_sport is not None else None,
        "total_timer_time": float(timer_s),
        "total_elapsed_time": float(elapsed_s),
        "total_distance": distance_m,
        **values,
    })


def garmin_watch_header(*, power_meter: bool = False) -> list[Message]:
    """A Garmin watch's file: its own creator record (``source_type`` local), plus an ANT+ power
    meter when the ride had one."""
    messages: list[Message] = [
        ("file_id", {"type": sim_fit.FILE_ACTIVITY, "manufacturer": sim_fit.MANUFACTURER["garmin"],
                     "product": WATCH_PRODUCT, "time_created": FIT_T0}),
        ("device_info", {"timestamp": FIT_T0, "device_index": sim_fit.DEVICE_INDEX_CREATOR,
                         "manufacturer": sim_fit.MANUFACTURER["garmin"], "product": WATCH_PRODUCT,
                         "source_type": sim_fit.SOURCE_TYPE["local"]}),
    ]
    if power_meter:
        messages.append(("device_info", {
            "timestamp": FIT_T0, "device_index": 1, "device_type": sim_fit.ANTPLUS_DEVICE_TYPE["bike_power"],
            "manufacturer": sim_fit.MANUFACTURER["garmin"], "product": 1, "source_type": sim_fit.SOURCE_TYPE["antplus"],
        }))
    return messages


def zwift_header() -> list[Message]:
    """Zwift's file: its own creator record and nothing else (the census: manufacturer zwift,
    source type ANT, device type 0 — never the sensors it paired)."""
    return [
        ("file_id", {"type": sim_fit.FILE_ACTIVITY, "manufacturer": sim_fit.MANUFACTURER["zwift"],
                     "product": 0, "time_created": FIT_T0}),
        ("device_info", {"timestamp": FIT_T0, "device_index": sim_fit.DEVICE_INDEX_CREATOR, "device_type": 0,
                         "manufacturer": sim_fit.MANUFACTURER["zwift"], "product": 0,
                         "source_type": sim_fit.SOURCE_TYPE["ant"]}),
    ]


@contextmanager
def _legacy_record_fields() -> Iterator[None]:
    """Teach the encoder the two legacy record fields for one encode, then forget them."""
    original = sim_fit.PROFILE
    record = original["record"]
    sim_fit.PROFILE = {
        **original, "record": sim_fit.MessageType(record.number, {**record.fields, **_LEGACY_RECORD_FIELDS}),
    }
    try:
        yield
    finally:
        sim_fit.PROFILE = original


def encode_census_fit(messages: Sequence[Message], *, legacy_record_fields: bool = False) -> bytes:
    """FIT bytes for ``messages``; ``legacy_record_fields`` lets a record carry ``speed`` and
    ``altitude`` beside the enhanced pair."""
    if not legacy_record_fields:
        return sim_fit.encode_fit(messages)
    with _legacy_record_fields():
        return sim_fit.encode_fit(messages)


def garmin_listing(
    type_key: str, *, duration_s: float, distance_m: float | None = None, **extra: Any
) -> dict[str, Any]:
    """The activity-list row the transformer normalizes, under the key names production sends."""
    return {
        "activityId": 1,
        "activityType": {"typeKey": type_key},
        "startTimeGMT": FIT_T0.strftime("%Y-%m-%d %H:%M:%S"),
        "duration": float(duration_s),
        "distance": distance_m,
        **extra,
    }


#: The track session's shape: a 10 min jog, 10 x 400 m at 4.0 m/s with 90 s standing rests, a 10 min jog.
TRACK_JOG_S = 600
TRACK_JOG_SPEED = 2.8
TRACK_REPS = 10
TRACK_REP_S = 100
TRACK_REP_SPEED = 4.0
TRACK_REST_S = 90


def track_session_with_standing_rests(*, legacy_record_fields: bool = False) -> CensusFit:
    """A watch's track session at 1 Hz (the census: track sessions record every second, outdoor
    runs use smart recording). The athlete stands on the line through every rest with the timer
    running, so ``enhanced_speed`` is a RECORDED 0.0 for 810 s, and the first minute sits at a
    recorded altitude of 0.0 m (coastal). The records carry only the enhanced pair (fields 73 and
    78), as most device files in the census do, unless ``legacy_record_fields`` writes the legacy
    ``speed`` and ``altitude`` beside them — the layout must not change the load."""
    messages = garmin_watch_header()
    t, distance = 0, 0.0
    laps: list[Message] = []

    def second(speed: float, hr: int, strides: int) -> None:
        nonlocal t, distance
        distance += speed
        values = {"heart_rate": hr, "cadence": strides, "enhanced_speed": speed,
                  "enhanced_altitude": 0.0 if t < 60 else 2.4, "distance": round(distance, 2)}
        if legacy_record_fields:
            values |= {"speed": values["enhanced_speed"], "altitude": values["enhanced_altitude"]}
        messages.append(fit_record(t, **values))
        t += 1

    def lap(start: int, start_distance: float, intensity: str) -> None:
        laps.append(fit_lap(start, t - start, total_distance=round(distance - start_distance, 2),
                            lap_trigger=sim_fit.LAP_TRIGGER["manual"], intensity=sim_fit.INTENSITY[intensity]))

    start, start_distance = t, distance
    for i in range(TRACK_JOG_S):
        second(TRACK_JOG_SPEED, 128 + i // 60, 82)
    lap(start, start_distance, "warmup")
    for rep in range(TRACK_REPS):
        start, start_distance = t, distance
        for i in range(TRACK_REP_S):
            second(TRACK_REP_SPEED, 160 + min(12, i // 8), 92)
        lap(start, start_distance, "active")
        if rep < TRACK_REPS - 1:
            start, start_distance = t, distance
            for i in range(TRACK_REST_S):
                second(0.0, 168 - i // 3, 0)
            lap(start, start_distance, "rest")
    start, start_distance = t, distance
    for i in range(TRACK_JOG_S):
        second(TRACK_JOG_SPEED, 140 - i // 60, 82)
    lap(start, start_distance, "cooldown")
    messages += laps
    messages.append(fit_session("running", timer_s=t, elapsed_s=t, distance_m=round(distance, 2), sub_sport="track"))
    listing = garmin_listing("track_running", duration_s=t, distance_m=round(distance, 2), averageHR=148.0,
                             maxHR=172.0, averageSpeed=round(distance / t, 3))
    return CensusFit(encode_census_fit(messages, legacy_record_fields=legacy_record_fields), listing,
                     float(t), float(t), round(distance, 2))


#: The no-strap Zwift ride: 60 min at about 200 W, six 10 min laps.
ZWIFT_RIDE_S = 3600
ZWIFT_LAP_S = 600
ZWIFT_SPEED = 9.0


def zwift_ride_without_hr_strap() -> CensusFit:
    """A Zwift ride with no HR monitor paired. The census, on every such ride: ``heart_rate = 0``
    on every record beside real power, ``avg_heart_rate`` and ``max_heart_rate`` 0 on every lap, the
    creator zwift with its one device_info, and a listing with ``typeKey: virtual_ride``,
    ``averageHR: 0.0``, ``maxHR: 0.0`` and the power keys. Zwift writes the legacy ``speed`` beside
    the enhanced field, and states an elapsed time a fraction of a second under its timer."""
    messages = zwift_header()
    for i in range(ZWIFT_RIDE_S):
        messages.append(fit_record(
            i, heart_rate=0, power=195 + (i % 11), cadence=88, enhanced_speed=ZWIFT_SPEED, speed=ZWIFT_SPEED,
            distance=round(ZWIFT_SPEED * (i + 1), 2),
        ))
    lap_m = ZWIFT_SPEED * ZWIFT_LAP_S
    for j in range(ZWIFT_RIDE_S // ZWIFT_LAP_S):
        messages.append(fit_lap(j * ZWIFT_LAP_S, ZWIFT_LAP_S, avg_heart_rate=0, max_heart_rate=0, avg_power=200,
                                max_power=205, avg_cadence=88, total_distance=lap_m,
                                lap_trigger=sim_fit.LAP_TRIGGER["time"], intensity=sim_fit.INTENSITY["active"]))
    distance = ZWIFT_SPEED * ZWIFT_RIDE_S
    timer = ZWIFT_RIDE_S + 0.6
    messages.append(fit_session("cycling", timer_s=timer, elapsed_s=ZWIFT_RIDE_S, distance_m=distance,
                                sub_sport="virtual_activity", avg_heart_rate=0, max_heart_rate=0, avg_power=200))
    listing = garmin_listing(
        "virtual_ride", duration_s=timer, distance_m=distance, averageHR=0.0, maxHR=0.0, avgPower=200.0,
        normPower=201.0, maxPower=205.0, maxAvgPower_1200=201.0, averageBikingCadenceInRevPerMinute=88.0,
    )
    return CensusFit(encode_census_fit(messages, legacy_record_fields=True), listing, timer, float(ZWIFT_RIDE_S),
                     distance)


#: The duplicate-stamp ride: 40 min, every 10th second's sample stamped one second early.
DUPLICATE_RIDE_S = 2400
DUPLICATE_EVERY_S = 10
#: Its true power: a hard 1 100 s block inside an easy ride, so the best 20 min straddles an edge.
DUPLICATE_HARD = (650, 1750)
DUPLICATE_HARD_W = 300
DUPLICATE_EASY_W = 180


def zwift_ride_with_duplicate_stamps() -> tuple[CensusFit, list[int]]:
    """Zwift stamping two samples with one second, each duplicate followed by a 2-s step (the
    census: hundreds of duplicates on one ride, every one followed by a 2-s step, and a stored
    20-min power well above the figure from its real samples). Here every 10th second's
    sample arrives stamped one second early: the file holds that stamp twice and then skips a
    second. Returns the bytes and the TRUE power series, one sample per second."""
    truth = [
        DUPLICATE_HARD_W if DUPLICATE_HARD[0] <= t < DUPLICATE_HARD[1] else DUPLICATE_EASY_W
        for t in range(DUPLICATE_RIDE_S)
    ]
    messages = zwift_header()
    for t, power in enumerate(truth):
        stamp = t - 1 if t % DUPLICATE_EVERY_S == 5 else t
        messages.append(fit_record(stamp, heart_rate=140, power=power, cadence=88, enhanced_speed=ZWIFT_SPEED))
    distance = ZWIFT_SPEED * DUPLICATE_RIDE_S
    messages.append(fit_session("cycling", timer_s=DUPLICATE_RIDE_S + 0.9, elapsed_s=DUPLICATE_RIDE_S,
                                distance_m=distance, sub_sport="virtual_activity"))
    listing = garmin_listing("virtual_ride", duration_s=DUPLICATE_RIDE_S + 0.9, distance_m=distance,
                             averageHR=140.0, maxHR=140.0, avgPower=round(sum(truth) / len(truth), 1))
    fit = CensusFit(encode_census_fit(messages), listing, DUPLICATE_RIDE_S + 0.9, float(DUPLICATE_RIDE_S), distance)
    return fit, truth


#: The long-hole ride: 60 min with two holes of 13 and 12 min, the timer running through both.
LONG_HOLE_RIDE_S = 3600
LONG_HOLES = ((900, 1680), (2400, 3120))  # [first missing second, first second recorded again)
LONG_HOLE_EDGE_W = 320  # the samples either side of each hole: a line across would hold this for minutes
LONG_HOLE_W = 200


def zwift_ride_with_long_holes() -> CensusFit:
    """Zwift recording nothing for minutes while its timer runs (the census: two holes of over
    ten minutes on one ride, elapsed equal to timer, and a stored 20-min power well above the
    figure from its real samples). The sample either side of each
    hole is a 320 W surge, so a line across the hole invents 13 minutes at 320 W."""
    messages = zwift_header()
    edges = {start - 1 for start, _ in LONG_HOLES} | {end for _, end in LONG_HOLES}
    for t in range(LONG_HOLE_RIDE_S):
        if any(start <= t < end for start, end in LONG_HOLES):
            continue
        power = LONG_HOLE_EDGE_W if t in edges else LONG_HOLE_W
        messages.append(fit_record(t, heart_rate=142, power=power, cadence=88, enhanced_speed=ZWIFT_SPEED))
    distance = ZWIFT_SPEED * LONG_HOLE_RIDE_S
    messages.append(fit_session("cycling", timer_s=LONG_HOLE_RIDE_S + 0.7, elapsed_s=LONG_HOLE_RIDE_S,
                                distance_m=distance, sub_sport="virtual_activity"))
    listing = garmin_listing("virtual_ride", duration_s=LONG_HOLE_RIDE_S + 0.7, distance_m=distance,
                             averageHR=142.0, maxHR=142.0, avgPower=float(LONG_HOLE_W))
    return CensusFit(encode_census_fit(messages), listing, LONG_HOLE_RIDE_S + 0.7, float(LONG_HOLE_RIDE_S), distance)


#: The clock-jump run: two 10 min halves of records at 150 bpm and 3 m/s.
JUMP_HALF_S = 600
JUMP_HR = 150
JUMP_SPEED = 3.0


def run_with_a_clock_jump(*, jump_s: int = 6 * 3600, every_s: int = 1) -> CensusFit:
    """A watch run whose clock jumped forward between two records (the census: a forward step of
    hours between consecutive records, the elapsed time equal to the timer, and the later laps
    starting after the jump; the worst such run stored at several times its real load, with zone
    minutes far beyond its duration). Two 10 min halves recorded every
    ``every_s`` seconds (1 Hz, or smart recording), the jump between them, and one lap per half —
    the second lap starting on the jumped clock. ``jump_s=0`` is the same run without the jump."""
    messages = garmin_watch_header()
    first = list(range(0, JUMP_HALF_S, every_s))
    second = [t + JUMP_HALF_S + jump_s for t in range(0, JUMP_HALF_S, every_s)]
    for k, t in enumerate(first + second):
        messages.append(fit_record(t, heart_rate=JUMP_HR, enhanced_speed=JUMP_SPEED, cadence=85,
                                   distance=round(JUMP_SPEED * every_s * (k + 1), 2)))
    half_m = JUMP_SPEED * JUMP_HALF_S
    messages.append(fit_lap(0, JUMP_HALF_S, total_distance=half_m, avg_heart_rate=JUMP_HR, max_heart_rate=JUMP_HR,
                            lap_trigger=sim_fit.LAP_TRIGGER["distance"]))
    messages.append(fit_lap(JUMP_HALF_S + jump_s, JUMP_HALF_S, total_distance=half_m, avg_heart_rate=JUMP_HR,
                            max_heart_rate=JUMP_HR, lap_trigger=sim_fit.LAP_TRIGGER["distance"]))
    total = 2 * JUMP_HALF_S
    messages.append(fit_session("running", timer_s=total, elapsed_s=total, distance_m=2 * half_m, sub_sport="street"))
    listing = garmin_listing("running", duration_s=total, distance_m=2 * half_m, averageHR=float(JUMP_HR),
                             maxHR=float(JUMP_HR), averageSpeed=JUMP_SPEED)
    return CensusFit(encode_census_fit(messages), listing, float(total), float(total), 2 * half_m)


def connect_manual_activity() -> CensusFit:
    """A Garmin Connect manual entry (the census: ``manualActivity: true`` and a FIT of a few
    hundred bytes with no records — most of the archive's swims): Connect's own creator record,
    one lap and the session, and no ``record`` message at all."""
    messages: list[Message] = [
        ("file_id", {"type": sim_fit.FILE_ACTIVITY, "manufacturer": sim_fit.MANUFACTURER["garmin"],
                     "product": sim_fit.GARMIN_PRODUCT_CONNECT, "time_created": FIT_T0}),
        ("device_info", {"timestamp": FIT_T0, "device_index": sim_fit.DEVICE_INDEX_CREATOR,
                         "manufacturer": sim_fit.MANUFACTURER["garmin"], "product": sim_fit.GARMIN_PRODUCT_CONNECT}),
        fit_lap(0, 1800, total_distance=1500.0),
        fit_session("swimming", timer_s=1800, elapsed_s=1800, distance_m=1500.0, sub_sport="lap_swimming"),
    ]
    listing = garmin_listing("lap_swimming", duration_s=1800, distance_m=1500.0, manualActivity=True)
    return CensusFit(encode_census_fit(messages), listing, 1800.0, 1800.0, 1500.0)


#: The HR-coverage shapes (BH-126): a strap that read only part of the timer.
PARTIAL_HR_RUN_SPEED = 3.0
PARTIAL_HR_RUN_HR = 150
PARTIAL_HR_RIDE_SPEED = 8.0
PARTIAL_HR_RIDE_HR = 145


def partial_hr_hr(t_s: int, base: int) -> int:
    """A strap's reading of a steady effort: a few beats either side of ``base``, its exact mean
    over every whole 10 s."""
    return base + (-5, -3, -1, 1, 3, 5, 3, 1, -1, -3)[t_s % 10]


def run_with_partial_hr(*, timer_s: int, hr_s: int, every_s: int = 1) -> CensusFit:
    """A watch run whose chest strap stopped reading ``hr_s`` seconds in and never came back (a
    flat battery or a strap that lost contact for good: the census's long run with HR on about an
    eighth of its seconds, carrying ``hr_dropouts``). The watch kept recording pace and cadence, so
    every later record has no heart rate (the invalid value, which the parser reads as None).
    Recorded every ``every_s`` seconds: 1 Hz, or smart recording, whose seconds between records
    the parser interpolates."""
    messages = garmin_watch_header()
    stamps = list(range(0, timer_s, every_s))
    if stamps[-1] != timer_s - 1:
        stamps.append(timer_s - 1)
    for t in stamps:
        hr = partial_hr_hr(t, PARTIAL_HR_RUN_HR) if t < hr_s else None
        messages.append(fit_record(t, heart_rate=hr, enhanced_speed=PARTIAL_HR_RUN_SPEED, cadence=86,
                                   distance=round(PARTIAL_HR_RUN_SPEED * (t + 1), 2)))
    distance = PARTIAL_HR_RUN_SPEED * timer_s
    messages.append(fit_lap(0, timer_s, total_distance=distance, lap_trigger=sim_fit.LAP_TRIGGER["session_end"]))
    messages.append(fit_session("running", timer_s=timer_s, elapsed_s=timer_s, distance_m=distance,
                                sub_sport="street"))
    listing = garmin_listing("running", duration_s=timer_s, distance_m=distance,
                             averageHR=float(PARTIAL_HR_RUN_HR), maxHR=float(PARTIAL_HR_RUN_HR + 5),
                             averageSpeed=PARTIAL_HR_RUN_SPEED)
    return CensusFit(encode_census_fit(messages), listing, float(timer_s), float(timer_s), distance)


def ride_with_strap_dropouts(*, timer_s: int, dropouts: Sequence[tuple[int, int]]) -> CensusFit:
    """A watch ride with no power meter whose chest strap dropped out for each ``(first second,
    length)`` in ``dropouts`` and came back each time (the census: dropouts of tens of seconds to
    minutes). Recorded at 1 Hz; a dropout's records carry no heart rate."""
    messages = garmin_watch_header()
    for t in range(timer_s):
        missing = any(start <= t < start + length for start, length in dropouts)
        hr = None if missing else partial_hr_hr(t, PARTIAL_HR_RIDE_HR)
        messages.append(fit_record(t, heart_rate=hr, enhanced_speed=PARTIAL_HR_RIDE_SPEED, cadence=88,
                                   distance=round(PARTIAL_HR_RIDE_SPEED * (t + 1), 2)))
    distance = PARTIAL_HR_RIDE_SPEED * timer_s
    messages.append(fit_lap(0, timer_s, total_distance=distance, lap_trigger=sim_fit.LAP_TRIGGER["session_end"]))
    messages.append(fit_session("cycling", timer_s=timer_s, elapsed_s=timer_s, distance_m=distance, sub_sport="road"))
    listing = garmin_listing("road_biking", duration_s=timer_s, distance_m=distance,
                             averageHR=float(PARTIAL_HR_RIDE_HR), maxHR=float(PARTIAL_HR_RIDE_HR + 5))
    return CensusFit(encode_census_fit(messages), listing, float(timer_s), float(timer_s), distance)


def zwift_ride_with_a_late_strap(*, hr_s: int) -> CensusFit:
    """A Zwift ride whose HR strap paired only for the last ``hr_s`` seconds (the census: Zwift
    rides with real HR on about a quarter of the seconds and ``heart_rate = 0`` on the rest, which
    is no reading, BH-05). Real power throughout; the listing's average counts the zeros, as the
    census's stored averages did."""
    messages = zwift_header()
    for t in range(ZWIFT_RIDE_S):
        hr = partial_hr_hr(t, 128) if t >= ZWIFT_RIDE_S - hr_s else 0
        messages.append(fit_record(t, heart_rate=hr, power=195 + (t % 11), cadence=88, enhanced_speed=ZWIFT_SPEED,
                                   distance=round(ZWIFT_SPEED * (t + 1), 2)))
    distance = ZWIFT_SPEED * ZWIFT_RIDE_S
    timer = ZWIFT_RIDE_S + 0.6
    messages.append(fit_session("cycling", timer_s=timer, elapsed_s=ZWIFT_RIDE_S, distance_m=distance,
                                sub_sport="virtual_activity", avg_power=200))
    listing = garmin_listing(
        "virtual_ride", duration_s=timer, distance_m=distance, averageHR=round(128 * hr_s / ZWIFT_RIDE_S, 1),
        maxHR=133.0, avgPower=200.0, normPower=201.0, maxPower=205.0,
    )
    return CensusFit(encode_census_fit(messages), listing, timer, float(ZWIFT_RIDE_S), distance)


def fit_split(split_type: str, start_s: float, timer_s: float, *, elapsed_s: float | None = None,
              distance_m: float | None = None, index: int = 0) -> Message:
    """A ``split`` message (global 312) starting ``start_s`` after :data:`FIT_T0`. Its
    ``end_time`` is its last whole second, as the watch writes it: the next split starts one
    second after."""
    elapsed = timer_s if elapsed_s is None else elapsed_s
    return ("split", {
        "message_index": index,
        "split_type": sim_fit.SPLIT_TYPE[split_type],
        "start_time": FIT_T0 + timedelta(seconds=start_s),
        "end_time": FIT_T0 + timedelta(seconds=start_s + elapsed - 1),
        "total_timer_time": float(timer_s),
        "total_elapsed_time": float(elapsed),
        "total_distance": distance_m,
    })


class WatchStepsFit(NamedTuple):
    """A session run on the watch's interval feature: the FIT bytes, the listing, and each
    step's ``(kind, start_s, timer_s, distance_m)`` as the session's truth."""

    fit_bytes: bytes
    listing: dict[str, Any]
    steps: list[tuple[str, int, int, float]]


#: The easy run with strides (the shape of the matching review's run, synthetic values): a
#: 20 min easy block the watch records as its warm-up, four 20 s strides, three 60 s jogs
#: (the watch skips the rest after the last stride) and a 5 min cool-down.
STRIDES_WARMUP_S = 1200
STRIDES_WARMUP_SPEED = 2.9
STRIDES_REPS = 4
STRIDES_REP_S = 20
STRIDES_REP_SPEED = 4.6
STRIDES_JOG_S = 60
STRIDES_JOG_SPEED = 2.5
STRIDES_COOLDOWN_S = 300
STRIDES_COOLDOWN_SPEED = 2.7
STRIDES_AUTO_LAP_M = 1000.0


def run_with_watch_steps(*, steps: bool = True, free_run_split: bool = False, pause_s: int = 0) -> WatchStepsFit:
    """The easy run with strides done on the watch's interval feature, at 1 Hz. The laps are
    what this watch writes: 1 km auto-laps (``distance``) inside the warm-up step, a manual lap
    at each step change, and the closing ``session_end`` lap; every lap carries intensity
    ``interval`` (5) and no step index. ``steps`` writes the watch's step splits (with
    run/walk detection's ``rwd_run`` beside them, which is no step); ``free_run_split`` writes
    instead the one whole-run ``interval_active`` split a free run carries; neither, a file
    with no split message. ``pause_s`` stops the timer that long, 100 s before the warm-up
    ends: the warm-up's elapsed time then exceeds its timer."""
    messages = garmin_watch_header()
    laps: list[Message] = []
    truth: list[tuple[str, int, int, float]] = []
    t = 0  # wall clock
    timer = 0
    distance = 0.0

    def second(speed: float, hr: int, cadence: int) -> None:
        nonlocal t, timer, distance
        distance += speed
        messages.append(fit_record(t, heart_rate=hr, enhanced_speed=speed, cadence=cadence,
                                   distance=round(distance, 2)))
        t += 1
        timer += 1

    def lap(start_t: int, start_timer: int, start_distance: float, trigger: str) -> None:
        laps.append(fit_lap(start_t, timer - start_timer, elapsed_s=t - start_t,
                            total_distance=round(distance - start_distance, 2),
                            lap_trigger=sim_fit.LAP_TRIGGER[trigger], intensity=sim_fit.INTENSITY["interval"]))

    def step(kind: str, seconds: int, speed: float, hr: int, cadence: int, *, auto_laps: bool = False,
             trigger: str = "manual", pause_at: int | None = None) -> None:
        nonlocal t
        start_t, start_timer, start_distance = t, timer, distance
        lap_t, lap_timer, lap_distance = t, timer, distance
        for i in range(seconds):
            if pause_at is not None and i == pause_at:
                t += pause_s  # the timer stopped: no records, wall clock runs on
            second(speed, hr, cadence)
            if auto_laps and distance - lap_distance >= STRIDES_AUTO_LAP_M and i < seconds - 1:
                lap(lap_t, lap_timer, lap_distance, "distance")
                lap_t, lap_timer, lap_distance = t, timer, distance
        lap(lap_t, lap_timer, lap_distance, trigger)
        truth.append((kind, start_t, timer - start_timer, round(distance - start_distance, 2)))

    step("interval_warmup", STRIDES_WARMUP_S, STRIDES_WARMUP_SPEED, 138, 82, auto_laps=True,
         pause_at=STRIDES_WARMUP_S - 100 if pause_s else None)
    for rep in range(STRIDES_REPS):
        step("interval_active", STRIDES_REP_S, STRIDES_REP_SPEED, 156, 92)
        if rep < STRIDES_REPS - 1:
            step("interval_recovery", STRIDES_JOG_S, STRIDES_JOG_SPEED, 150, 80)
    step("interval_cooldown", STRIDES_COOLDOWN_S, STRIDES_COOLDOWN_SPEED, 142, 81, trigger="session_end")

    messages += laps
    if steps:
        for index, (kind, start_t, timer_s, metres) in enumerate(truth):
            elapsed = timer_s + (pause_s if kind == "interval_warmup" else 0)
            messages.append(fit_split(kind, start_t, timer_s, elapsed_s=elapsed, distance_m=metres, index=index))
        messages.append(fit_split("rwd_run", 0, timer, elapsed_s=t, distance_m=round(distance, 2),
                                  index=len(truth)))
    elif free_run_split:
        messages.append(fit_split("interval_active", 0, timer, elapsed_s=t, distance_m=round(distance, 2)))
    messages.append(fit_session("running", timer_s=timer, elapsed_s=t, distance_m=round(distance, 2),
                                sub_sport="street"))
    listing = garmin_listing("running", duration_s=timer, distance_m=round(distance, 2), averageHR=141.0,
                             maxHR=158.0, averageSpeed=round(distance / timer, 3))
    return WatchStepsFit(encode_census_fit(messages), listing, [(k.removeprefix("interval_"), s, d, m)
                                                                for k, s, d, m in truth])


#: The ride with steps: a 10 min warm-up (two 5 min auto-laps), three 6 min efforts with two
#: 3 min recoveries between them, and a 10 min cool-down; 1 Hz, a power meter, a strap.
RIDE_STEPS = (
    ("interval_warmup", 600, 150), ("interval_active", 360, 265), ("interval_recovery", 180, 120),
    ("interval_active", 360, 265), ("interval_recovery", 180, 120), ("interval_active", 360, 265),
    ("interval_cooldown", 600, 140),
)
RIDE_SPEED = 8.0
RIDE_AUTO_LAP_S = 300


def ride_with_watch_steps() -> WatchStepsFit:
    """A ride on the watch's interval feature (:data:`RIDE_STEPS`): one lap per step, the
    warm-up cut into two time-triggered auto-laps, and one ``split`` per step."""
    messages = garmin_watch_header(power_meter=True)
    laps: list[Message] = []
    splits: list[Message] = []
    truth: list[tuple[str, int, int, float]] = []
    t = 0
    for index, (kind, seconds, watts) in enumerate(RIDE_STEPS):
        start = t
        for i in range(seconds):
            messages.append(fit_record(t, heart_rate=110 + watts // 5 + (i % 3), power=watts + (i % 5) - 2,
                                       cadence=88, enhanced_speed=RIDE_SPEED, distance=round(RIDE_SPEED * (t + 1), 2)))
            t += 1
        cuts = list(range(start, t, RIDE_AUTO_LAP_S)) if kind == "interval_warmup" else [start]
        for k, lap_start in enumerate(cuts):
            lap_end = cuts[k + 1] if k + 1 < len(cuts) else t
            trigger = "time" if k + 1 < len(cuts) else ("session_end" if index == len(RIDE_STEPS) - 1 else "manual")
            laps.append(fit_lap(lap_start, lap_end - lap_start, total_distance=RIDE_SPEED * (lap_end - lap_start),
                                avg_power=watts, lap_trigger=sim_fit.LAP_TRIGGER[trigger],
                                intensity=sim_fit.INTENSITY["interval"]))
        metres = RIDE_SPEED * seconds
        splits.append(fit_split(kind, start, seconds, distance_m=metres, index=index))
        truth.append((kind.removeprefix("interval_"), start, seconds, metres))
    messages += laps + splits
    messages.append(fit_session("cycling", timer_s=t, elapsed_s=t, distance_m=RIDE_SPEED * t, sub_sport="road"))
    listing = garmin_listing("road_biking", duration_s=t, distance_m=RIDE_SPEED * t, averageHR=152.0, maxHR=166.0,
                             avgPower=205.0, normPower=222.0)
    return WatchStepsFit(encode_census_fit(messages), listing, truth)


#: The paused ride: 603 s, a 120 s auto-pause starting three seconds into a 5 s bin, 600 s more.
PAUSE_BEFORE_S = 603
PAUSE_S = 120
PAUSE_AFTER_S = 600
PAUSE_SPEED = 8.0


def paused_ride_hr(t_s: int) -> int:
    """The paused ride's HR on a recorded second: it varies, so a mean is a real check."""
    return 140 + (t_s % 20)


def ride_with_an_auto_pause() -> CensusFit:
    """A watch ride with a power meter that auto-paused at a junction: 603 s, a 120 s pause (no
    records; the timer stopped, so elapsed exceeds timer by exactly the pause), 600 s. The pause
    starts three seconds into a 5 s bin, so the bin that straddles it holds three recorded seconds
    and two pause seconds."""
    messages = garmin_watch_header(power_meter=True)
    recorded = list(range(PAUSE_BEFORE_S)) + [t + PAUSE_BEFORE_S + PAUSE_S for t in range(PAUSE_AFTER_S)]
    for k, t in enumerate(recorded):
        messages.append(fit_record(t, heart_rate=paused_ride_hr(t), power=200 + (t % 7), cadence=90,
                                   enhanced_speed=PAUSE_SPEED, distance=round(PAUSE_SPEED * (k + 1), 2)))
    timer = PAUSE_BEFORE_S + PAUSE_AFTER_S
    elapsed = timer + PAUSE_S
    distance = PAUSE_SPEED * timer
    messages.append(fit_lap(0, timer, elapsed_s=elapsed, total_distance=distance,
                            lap_trigger=sim_fit.LAP_TRIGGER["session_end"]))
    messages.append(fit_session("cycling", timer_s=timer, elapsed_s=elapsed, distance_m=distance, sub_sport="road"))
    listing = garmin_listing("road_biking", duration_s=timer, distance_m=distance, averageHR=149.0, maxHR=159.0,
                             avgPower=203.0, normPower=204.0)
    return CensusFit(encode_census_fit(messages), listing, float(timer), float(elapsed), distance)


# ── a run whose watch says what its chest strap measured (``traen.transformers.strap_hr``) ───────────────────

STRAP_RUN_SPEED = 3.0


def stored_beats(beats: Sequence[tuple[float, float]]) -> list[Message]:
    """The ``hr`` messages of ``beats``, ``(seconds after FIT_T0, the rate the strap states)`` each: the first with
    the watch's time for it, then eight a message (a last group short of eight is left out, as a strap keeps it
    until it is full). A hole of 4 s or more, which the packed times cannot count, starts the same again."""
    for i in range(1, len(beats)):
        if beats[i][0] - beats[i - 1][0] >= 4:
            return stored_beats(beats[:i]) + stored_beats(beats[i:])
    ticks = [round((t + 5000) * 1024) for t, _ in beats]  # the strap's clock runs on its own start
    first = beats[0][0]
    messages: list[Message] = [("hr_anchor", {
        "timestamp": FIT_T0 + timedelta(seconds=int(first // 1)), "fractional_timestamp": first % 1,
        "filtered_bpm": beats[0][1], "event_timestamp": ticks[0] / 1024,
    })]
    for i in range(1, len(beats) - 7, 8):
        packed: list[int] = []
        for low, high in zip(ticks[i:i + 8:2], ticks[i + 1:i + 8:2], strict=True):
            low, high = low & 0xFFF, high & 0xFFF
            packed += [low & 0xFF, low >> 8 | (high & 0xF) << 4, high >> 4]
        messages.append(("hr", {"filtered_bpm": [round(b) for _, b in beats[i:i + 8]], "event_timestamp_12": packed}))
    return messages


def run_with_strap_record(
    *, timer_s: int, hr: Callable[[int], int | None], contact: Callable[[int], int | None],
    strap: Callable[[int], int | None], beats: Sequence[tuple[float, float]] = (), sport: str = "running",
    lap_s: int | None = None, skip: Collection[int] = (), speed: Callable[[int], float] = lambda t: STRAP_RUN_SPEED,
    laps: bool = True, then: str | None = None,
) -> CensusFit:
    """A watch run with a chest strap, one value of each a second: the recorded heart rate, the strap's contact and
    the strap's own rate (None before it linked). ``skip`` are the seconds smart recording left out; ``lap_s`` cuts
    the run into laps whose averages are the watch's own, over every second it recorded, and ``laps=False`` writes
    none. ``then`` is the sport of a second session in the file, over the run's last half."""
    messages = garmin_watch_header()
    messages.insert(1, ("device_info", {
        "timestamp": FIT_T0, "device_index": 1, "device_type": sim_fit.ANTPLUS_DEVICE_TYPE["heart_rate"],
        "manufacturer": sim_fit.MANUFACTURER["garmin"], "product": 1, "source_type": sim_fit.SOURCE_TYPE["antplus"],
    }))
    for t in range(timer_s):
        if t not in skip:
            messages.append(fit_record(t, heart_rate=hr(t), enhanced_speed=speed(t), cadence=86,
                                       strap_contact=contact(t), strap_heart_rate=strap(t)))
    if beats:
        messages += stored_beats(beats)
    recorded = [value for t in range(timer_s) if (value := hr(t)) is not None]
    distance = sum(speed(t) for t in range(timer_s))
    for start in range(0, timer_s if laps else 0, lap_s or timer_s):
        seconds = range(start, min(start + (lap_s or timer_s), timer_s))
        lap = [value for t in seconds if (value := hr(t)) is not None]
        messages.append(fit_lap(
            start, len(seconds), total_distance=sum(speed(t) for t in seconds),
            lap_trigger=sim_fit.LAP_TRIGGER["manual"],
            avg_heart_rate=round(sum(lap) / len(lap)) if lap else None, max_heart_rate=max(lap, default=None),
        ))
    messages.append(fit_session(sport, timer_s=timer_s, elapsed_s=timer_s, distance_m=distance, sub_sport="street"))
    if then:
        messages.append(fit_session(then, timer_s=timer_s // 2, elapsed_s=timer_s))
    listing = garmin_listing(
        {"cycling": "road_biking"}.get(sport, sport), duration_s=timer_s, distance_m=distance,
        averageHR=sum(recorded) / len(recorded), maxHR=float(max(recorded)), averageSpeed=distance / timer_s,
    )
    return CensusFit(encode_census_fit(messages), listing, float(timer_s), float(timer_s), distance)
