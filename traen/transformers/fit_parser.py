"""Parse Garmin FIT files into structured dataclasses for the transformer pipeline.

Uses the `fitparse` library to extract second-by-second records, lap summaries,
session data and the watch's own ``split`` messages from binary FIT file bytes.

**The watch's own steps** (WP15). A watch that runs a structured session (its interval feature,
or a workout sent to it) writes one FIT ``split`` message per step: warm-up, each interval, each
rest or recovery between them, cool-down (:data:`STEP_SPLIT_TYPES`). The laps beside them say
nothing of the kind: on this watch every lap of such a run carries one ``intensity`` and no step
index, and a long step is cut into its auto-laps. :func:`watch_steps` returns those steps, and
only when the file holds at least two of them: a free run writes one ``interval_active`` split
for the whole run, which is no structure at all, so a recording with fewer than two step splits
reads as having no step data and keeps today's rules (the matching review: 53 such runs, 2
with steps).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

import fitparse
import structlog
from fitparse.records import DataMessage, DevFieldDefinition

from traen.db.errors import safe_text
from traen.enums import HrSource
from traen.transformers.strap_hr import StoredBeats, StrapSecond, keep_strap_hr, strap_second

logger = structlog.get_logger(__name__)

#: FIT ``date_time`` counts seconds from 1989-12-31T00:00:00 UTC. fitparse decodes a known
#: ``date_time`` field to a naive UTC datetime; a field it does not know arrives as the raw
#: count, and this epoch puts it on the same naive UTC clock.
_FIT_EPOCH = datetime(1989, 12, 31)
#: Below this a FIT ``date_time`` is "system time" (seconds since device boot), not a wall clock.
_FIT_MIN_WALL_CLOCK = 0x10000000

#: FIT global message number of ``split`` (FIT SDK 21.x profile). fitparse 1.2.0's profile
#: predates it and hands it over as ``unknown_312`` with numbered fields, so the parser reads
#: it by field number under either name, which holds whether or not the decoder knows it.
SPLIT_MESG_NUM = 312
_SPLIT_MESSAGE_NAMES = frozenset({"split", f"unknown_{SPLIT_MESG_NUM}"})
#: The ``split`` fields read, by the profile's field number: ``split_type`` (enum),
#: ``total_elapsed_time`` and ``total_timer_time`` (s, scale 1000), ``total_distance`` (m,
#: scale 100), ``start_time`` and ``end_time`` (date_time).
_SPLIT_TYPE, _SPLIT_ELAPSED, _SPLIT_TIMER, _SPLIT_DISTANCE, _SPLIT_START, _SPLIT_END = 0, 1, 2, 3, 9, 27

#: The FIT ``split_type`` values that are a structured session's steps, by the profile's names.
#: Every other kind is not a step: run/walk/stand detection (17, 18, 22), ascent and climb
#: splits, and the numbers the public profile does not list.
STEP_SPLIT_TYPES: dict[int, str] = {
    3: "interval_active",
    4: "interval_rest",
    5: "interval_warmup",
    6: "interval_cooldown",
    7: "interval_recovery",
    8: "interval_other",
}

#: The FIT ``lap_trigger`` enum, by the names fitparse decodes it to. A lap keeps its own
#: trigger; only a value outside the profile reads ``unknown``. The map once held names FIT
#: never writes (``auto_distance``, ``auto_time``, ``auto_pause``), so every auto-lap and the
#: closing lap read ``unknown``; the one reader that decides on a trigger asks only for
#: ``manual`` (``session_parts``), so naming the others changes no bout.
LAP_TRIGGERS = frozenset({
    "manual", "time", "distance", "position_start", "position_lap", "position_waypoint",
    "position_marked", "session_end", "fitness_equipment",
})

#: How far the record span may run past the elapsed time the file states before
#: the excess is a clock discontinuity rather than rounding (BH-07). A healthy
#: file's span sits within a second or two of ``total_elapsed_time``; a watch
#: whose clock jumped forward writes a span hours longer than the elapsed time it
#: states (the census: a forward step of hours between two consecutive records,
#: elapsed equal to timer). An engineering tolerance, not a measured constant.
CLOCK_SLACK_S = 60

#: The longest hole the gap-fill interpolates when no pause budget covers it
#: (BH-67). Smart recording leaves holes of a few seconds that a straight line
#: describes; a hole of minutes with the timer running (the census: two of over
#: ten minutes on one Zwift ride, elapsed equal to timer) is a recording
#: failure, and a line across it invents minutes of movement that inflate the
#: stream's peaks. A longer hole is filled with MISSING samples instead: seconds
#: on the timeline that carry no reading. An engineering bound, not a measured
#: constant.
MAX_INTERPOLATED_GAP_S = 60


@dataclass
class FitRecord:
    """One second-by-second sample from the FIT file."""

    timestamp: datetime | None
    hr: int | None
    power: int | None
    speed: float | None  # m/s
    cadence: int | None
    position: tuple[float, float] | None  # (lat, lon) in semicircles converted to degrees
    altitude: float | None  # meters
    # Running dynamics (HRM strap / capable watch) — FIT-native units.
    stance_time: float | None = None  # ms
    stance_time_balance: float | None = None  # % left
    vertical_oscillation: float | None = None  # mm
    vertical_ratio: float | None = None  # %
    step_length: float | None = None  # mm
    # True only for a synthetic sample inserted across a device pause.  Smart-
    # recording interpolation samples remain False so timer-based load/peaks
    # include them while actual pauses do not.
    is_pause: bool = False
    # True only for a synthetic sample the gap-fill INTERPOLATED across a smart-
    # recording gap (a pause-filled sample is `is_pause` instead). Summed into
    # `FitData.interpolated_seconds`, which the transformer reads to decide
    # whether the stream's short-window peaks are lower bounds. A sample filling
    # a hole longer than `MAX_INTERPOLATED_GAP_S` is neither: a timer second
    # whose every reading is None.
    is_interpolated: bool = False
    # FIT ``fractional_cadence`` (0.5 resolution) — folded into ``cadence`` by
    # the step-sport normalisation and otherwise unused.
    fractional_cadence: float | None = None
    # True for a second whose recorded heart rate the strap rule took away (``strap_hr``):
    # ``hr`` is None, and the device did read something, so it is no dropout of the sensor's.
    hr_discarded: bool = False


@dataclass
class FitLap:
    """One lap/interval summary from the FIT file."""

    start: datetime | None
    duration_s: int
    distance_m: float | None
    avg_hr: int | None
    max_hr: int | None
    avg_power: int | None
    avg_cadence: int | None
    trigger: str = "unknown"
    max_power: int | None = None
    total_ascent: float | None = None
    total_descent: float | None = None
    avg_stance_time: float | None = None  # ms
    avg_vertical_oscillation: float | None = None  # mm
    avg_step_length: float | None = None  # mm
    max_cadence: int | None = None
    normalized_power: int | None = None
    # FIT ``avg_fractional_cadence`` (0.5 resolution) — folded into ``avg_cadence``
    # by the step-sport normalisation and otherwise unused.
    avg_fractional_cadence: float | None = None


# FIT `length_type`: 0 idle (rest, no strokes), 1 active. fitparse resolves the
# known enum to its name; the raw int survives only when it did not, and both
# forms compare through `_as_text`.
_IDLE_LENGTH_TYPES = frozenset({"idle", "0"})


@dataclass
class FitLength:
    """One ``length`` message — a pool swim's atom (#319).

    A Garmin pool swim carries one ``length`` per traversal of the pool plus one
    per rest at the wall (``length_type`` ``active`` / ``idle``); the ``lap``
    messages above them are intervals and, on 398 of one athlete's 409 swims,
    there is exactly one. So a rep is only addressable through these. Kept as
    decoded FIT vocabulary: ``swim_stroke`` is fitparse's enum name
    (``freestyle`` … ``drill`` / ``mixed`` / ``im``) or the raw number as text
    when the profile did not know it; ``length_type`` likewise. Distance is NOT
    on the message — it is the session's ``pool_length``. Only what a split row
    consumes is carried: the message's ``avg_speed`` is pool length over timer
    time (derivable), and its ``total_elapsed_time`` equals the timer time on
    every length Garmin writes.
    """

    start: datetime | None
    duration_s: float  # total_timer_time
    length_type: str | None  # "active" | "idle"
    swim_stroke: str | None
    stroke_count: int | None  # total_strokes

    @property
    def is_active(self) -> bool:
        """A length with strokes. ``None`` (the file never said) reads as active:
        Garmin writes ``length_type`` on every pool length it emits, so an
        absent value comes from a hand-built message, and calling it rest
        would silently delete a rep. The raw ``0`` is kept beside the profile
        name for the same reason the HR-sensor tables keep ``"120"``."""
        return self.length_type not in _IDLE_LENGTH_TYPES


@dataclass
class FitSplit:
    """One FIT ``split`` message (global 312): a stretch of the session the watch summarised.

    Kept as decoded FIT vocabulary, like :class:`FitLength`: ``split_type`` is the profile's
    name for a step kind (:data:`STEP_SPLIT_TYPES`, ``interval_warmup`` …) or the raw number as
    text for any other kind. ``start`` and ``end`` are the message's ``start_time`` and
    ``end_time`` (``end`` is the step's last whole second: the next step starts one second
    later); ``timer_s`` excludes a pause inside the split, ``elapsed_s`` does not.
    """

    split_type: str | None
    start: datetime | None
    end: datetime | None
    timer_s: float
    elapsed_s: float | None
    distance_m: float | None


@dataclass
class TimerEvent:
    """One timer ``event`` message (``event`` timer): when the watch's timer started or stopped.
    ``kind`` is the decoded ``event_type`` (``start``, ``stop``, ``stop_all``, ...). Mutable, as the
    other timeline types are, so the clock cut can move it."""

    when: datetime
    kind: str


@dataclass
class FitSession:
    """Overall session summary from the FIT file."""

    sport: str | None
    total_time_s: float
    total_distance_m: float | None
    total_elapsed_s: float | None = None
    # With `total_elapsed_s` this bounds the records the session owns, which is
    # how a multi-sport file's legs are told apart. None when the file did not say.
    start_time: datetime | None = None
    # ``session.pool_length`` in metres (fitparse applies the scale). The one
    # place a pool length's distance lives; None off a non-pool file.
    pool_length_m: float | None = None


@dataclass
class FitDeviceInfo:
    """One ``device_info`` message — the watch itself, or a paired sensor.

    Kept as decoded FIT vocabulary rather than an interpretation: the same
    message set answers "was HR from a strap" today and "which power meter"
    or "was the battery dying" later. ``antplus_device_type`` and
    ``ant_device_type`` are the two names fitparse gives the resolved
    ``device_type`` subfield, chosen by the message's own ``source_type``.
    """

    device_type: str | None
    antplus_device_type: str | None
    ant_device_type: str | None
    source_type: str | None
    manufacturer: str | None
    product: str | None


@dataclass
class FitData:
    """Structured output of parsing a FIT file.

    ``creator_manufacturer`` is ``file_id.manufacturer`` — who authored the
    file (a Garmin watch, Zwift, …). None means the FIT never said, which a
    hand-built FitData shares with a malformed file; both must read as "no
    premise about the recording device holds".

    ``session`` is the MAIN leg of a multi-sport file — the session of the
    sport that owns most of the recorded seconds — and ``session_count`` says
    how many ``session`` messages the file carried (one per leg plus
    transitions in a triathlon file), so a reader can tell a leg's totals from
    the whole file's. ``interpolated_seconds`` is how much of the 1 Hz stream
    the gap-fill interpolated across smart-recording gaps (as opposed to
    pause-filled); interpolation flattens short-window peaks. ``lengths`` are
    the pool-swim ``length`` messages in file order (#319); empty off any
    other file.

    ``clock_jump_s`` is how many seconds the parser cut out of the timeline
    because the device clock jumped forward (BH-07): the record span ran more
    than :data:`CLOCK_SLACK_S` past the elapsed time the file states, so the
    excess was removed from the record step that holds it, and every later
    record, lap, length, split and session start moved back by it. 0 when the span
    fits, and when the file states no elapsed time to check it against (a
    hand-built FitData among them). The transformer flags a jump.

    ``splits`` are the file's ``split`` messages in file order, every kind of them;
    :func:`watch_steps` says which are the watch's steps. Empty when the file has none.

    ``strap_hr_only``: the records' heart rate is what the chest strap measured well and nothing
    else (``strap_hr``), so the watch's own averages and maxima, over every second, no longer
    describe it.
    """

    records: list[FitRecord]
    laps: list[FitLap]
    session: FitSession
    device_infos: list[FitDeviceInfo] = field(default_factory=list)
    creator_manufacturer: str | None = None
    session_count: int = 1
    interpolated_seconds: int = 0
    lengths: list[FitLength] = field(default_factory=list)
    clock_jump_s: int = 0
    splits: list[FitSplit] = field(default_factory=list)
    strap_hr_only: bool = False


def watch_steps(fit: FitData) -> list[FitSplit]:
    """The watch's own steps in this file, in order, or ``[]`` when it has no step data.

    The splits of a step kind (:data:`STEP_SPLIT_TYPES`), when there are at least two of them
    (the module docstring says why one is not a structure). Ordered by start when every step
    states one, else in file order.
    """
    names = set(STEP_SPLIT_TYPES.values())
    steps = [split for split in fit.splits if split.split_type in names]
    if len(steps) < 2:
        return []
    if all(step.start is not None for step in steps):
        steps.sort(key=lambda step: step.start or datetime.min)
    return steps


def _chain_starts(summaries: list, elapsed: list[object], first_start: datetime | None) -> None:
    """Give each lap (or length) without a ``start_time`` the start the file implies (D-7, E-S157).

    A FIT summary message spans ``start_time`` to ``start_time + total_elapsed_time``, and its
    ``timestamp`` is when the message was written, which bounds nothing: as a start it placed a
    lap one lap late. Laps (and lengths) are sequential and non-overlapping, so one without a
    start begins where the one before it ended, its stated start plus its elapsed time (pauses
    included); the first begins at ``first_start``, the session's ``start_time`` (a multisport
    file's earliest leg's for a lap, its swim leg's for a length). With no such chain the start
    stays None, and so does the stream offset read from it. ``elapsed`` holds each summary's
    ``total_elapsed_time``, in order.
    """
    for i, summary in enumerate(summaries):
        if summary.start is not None:
            continue
        if i == 0:
            summary.start = first_start
            continue
        before, before_elapsed = summaries[i - 1].start, elapsed[i - 1]
        if before is not None and isinstance(before_elapsed, (int, float)):
            summary.start = before + timedelta(seconds=before_elapsed)


def _as_datetime(value: object) -> datetime | None:
    """Coerce a raw FIT date_time field value to a datetime, or None.

    fitparse decodes FIT ``date_time`` fields (seconds since the FIT epoch) to
    ``datetime``, but leaves "system time" values -- raw seconds since device boot,
    < 0x10000000 -- as plain ints. Those are not wall-clock times and have no place
    on the activity timeline, so any non-datetime normalizes to None. Keeps
    ``FitLap.start`` honest about its ``datetime | None`` type and prevents
    ``int - datetime`` errors where stream offsets are derived from it.
    """
    return value if isinstance(value, datetime) else None


def _as_text(value: object) -> str | None:
    """Lowercase text for a FIT enum field, whichever way fitparse decoded it.

    fitparse resolves a known enum to its profile name ("heart_rate") but leaves
    an unknown or unprofiled value as the raw int, so both forms have to compare.
    """
    if value is None:
        return None
    return str(value).strip().lower()


# `device_info.device_type` is a SUBFIELD in the FIT profile: what its number
# means depends on the message's own `source_type`. fitparse renames the field
# when it resolves that reference — `antplus_device_type` for source antplus,
# `ant_device_type` for legacy ANT — and has no `ble_device_type` at all, so a
# Bluetooth-paired sensor arrives as a bare int that must be read against the
# BLE enum: 1 there is heart_rate, while 1 in the ANT+ enum is `antfs`. Reading
# a BLE strap against the ANT+ table is what made every Bluetooth-paired strap
# classify as WRIST_OPTICAL. Legacy ANT shares the ANT+ device-type numbering
# (heart rate is 120 in both); classic Bluetooth (source_type `bluetooth`)
# shares the BLE numbering, having no device-type enum of its own.
_ANTPLUS_HR_TYPES = {"heart_rate", "120"}
_BLE_HR_TYPES = {"heart_rate", "1"}
_ANTPLUS_SOURCES = {"antplus", "ant"}
_BLUETOOTH_SOURCES = {"bluetooth_low_energy", "ble", "bluetooth"}


def _announces_hr_sensor(info: FitDeviceInfo) -> bool:
    """Is this `device_info` message an external heart-rate sensor?

    Each branch reads `device_type` against the enum its own `source_type`
    selects. `local` is the watch's own hardware and is never external, so it
    is not a branch here: matching it would classify the watch's internal
    optical sensor as a paired one.
    """
    source = _as_text(info.source_type)
    device = _as_text(info.device_type)
    # fitparse names these two fields only when it resolved the matching
    # source's enum, so each is positive evidence on its own wherever it
    # appears. (Zwift's creator record carries ant_device_type=0, which is
    # not an HR type and must not match.)
    if _as_text(info.antplus_device_type) in _ANTPLUS_HR_TYPES:
        return True
    if _as_text(info.ant_device_type) in _ANTPLUS_HR_TYPES:
        return True
    if source in _ANTPLUS_SOURCES and device in _ANTPLUS_HR_TYPES:
        return True
    # 120 exists in no other device-type namespace (the BLE enum tops out at 8,
    # the local one at 12), so an announcement that omits source_type entirely
    # is still unambiguously an ANT+ HR sensor. The bare int 1 stays out: with
    # no source stated it could as well be ANT+ `antfs` as BLE heart_rate.
    if source is None and device in _ANTPLUS_HR_TYPES:
        return True
    if source in _BLUETOOTH_SOURCES and device in _BLE_HR_TYPES:
        return True
    return False


# fitparse decodes `manufacturer` 1 to "garmin"; the raw form is kept for the
# same reason the tables above keep raw numbers.
_GARMIN_CREATORS = {"garmin", "1"}


def classify_hr_source(fit: FitData) -> HrSource:
    """Decide where this activity's HR came from.

    PAIRED_SENSOR requires positive evidence of an external HR device, and two
    forms qualify: a ``device_info`` announcing an HR sensor, or an app-authored
    file that carries HR at all (the creator cannot be the source — see below).
    Anything ambiguous stays UNKNOWN rather than being assumed one way: callers
    gate on PAIRED_SENSOR, so a wrong guess here would either fabricate
    evidence for a threshold or silently discard a valid test.

    "Carries HR" means a positive beat rate. The parser already reads a
    written 0 as no reading (``_beat_rate``: a Zwift ride with no strap writes
    0 on every record, BH-05), but the gap-fill's pause samples carry HR 0 by
    design, so a file with no reading must not ride one pause to a label.
    """
    if any(_announces_hr_sensor(info) for info in fit.device_infos):
        return HrSource.PAIRED_SENSOR
    if any(r.hr is not None and r.hr > 0 for r in fit.records):
        # HR was recorded and nothing external announced itself. What that
        # means depends on who authored the file:
        creator = _as_text(fit.creator_manufacturer)
        if fit.device_infos and creator is not None:
            if creator in _GARMIN_CREATORS:
                # Garmin-authored: the built-in optical sensor. Garmin devices
                # announce every paired sensor in device_info, and the ones
                # without a wrist sensor (Edge units) have no internal HR
                # source at all, so an unannounced stream can only be the
                # wrist.
                return HrSource.WRIST_OPTICAL
            # App-authored (owner ruling 2026-08-20, upgrading the cautious
            # UNKNOWN this branch returned at first): the creator is a
            # computer/tablet with no onboard HR sensor, so any HR stream in
            # its file necessarily came from an externally paired HR device —
            # PAIRED_SENSOR's literal definition — even though the app (Zwift
            # writes only its own creator record) never announces which one.
            # Accepted boundary: a watch BROADCASTING its wrist-optical
            # reading into the app arrives exactly this way and masquerades
            # as paired; the enum's standing line — PAIRED_SENSOR does not
            # say "chest strap" — is what keeps that residual honest. A
            # non-Garmin WATCH creator (Polar/Suunto/Coros, which do have
            # wrist sensors) would break the premise too; none has ever
            # appeared in this archive, and Garmin-mirror ingest makes one
            # unlikely.
            return HrSource.PAIRED_SENSOR
        # No device_infos at all, or a file that never said who authored it:
        # no premise about the recording device holds in either direction.
        return HrSource.UNKNOWN
    return HrSource.UNKNOWN


def _semicircles_to_degrees(semicircles: int | None) -> float | None:
    """Convert FIT semicircle position to decimal degrees."""
    if semicircles is None:
        return None
    return semicircles * (180.0 / 2**31)


def _first_present(values: dict, *names: str):
    """The first of ``names`` the message carries, tested for None and never for truth.

    A device writes speed and altitude in the enhanced fields (73 and 78), and most
    files in the census carry no legacy field beside them. A recorded 0.0 — a standing
    second, sea level — is a reading; ``enhanced or legacy`` made it fall through to
    the absent legacy field and become None (BH-01), and a run's pace load then
    averaged its moving seconds only while multiplying by the whole timer.
    """
    for name in names:
        value = values.get(name)
        if value is not None:
            return value
    return None


def _beat_rate(value: int | float | None) -> int | float | None:
    """A heart rate, or None when the FIT holds no reading.

    0 bpm is not a reading. Zwift with no HR monitor paired writes ``heart_rate = 0``
    on every record and ``avg_heart_rate`` / ``max_heart_rate`` 0 on every lap (the
    census: every record of every no-strap ride), and kept as a value it scored load 0
    on the HR basis, filed false Z1 minutes and stored lap HR 0 (BH-05). Garmin's own
    summary already reads ``averageHR: 0.0`` as absent. Power is different: 0 W is
    real coasting, and stays.
    """
    if value is None or value <= 0:
        return None
    return value


# FIT sports whose cadence field counts ONE foot. The FIT profile's record/lap
# cadence is "rpm" — for these sports Garmin writes strides per minute (one leg),
# exactly half the steps-per-minute figure the athlete sees and the summary
# payload's ``averageRunningCadenceInStepsPerMinute`` carries. Measured on the
# archive (2026-09): activity-level run cadence 160-165 spm against lap cadence
# 79-82 on the same sessions, both athletes, every run. Left un-normalised, the
# splits table, the 5 s stream chart (labelled spm) and the interval analytics'
# step-length proxy all spoke a different unit from the activity header.
_STEP_CADENCE_SPORTS = frozenset({"running", "walking", "hiking"})


def _normalise_step_cadence(records: list[FitRecord], laps: list[FitLap], sport: str | None) -> None:
    """Rewrite one-foot cadence as steps per minute, in place, for step sports.

    spm = (cadence + fractional_cadence) × 2 — the FIT profile carries the half
    stride in a separate 0.5-resolution field, and dropping it before doubling
    costs one step per minute.
    """
    if _as_text(sport) not in _STEP_CADENCE_SPORTS:
        return
    for rec in records:
        if rec.cadence is not None:
            rec.cadence = round((rec.cadence + (rec.fractional_cadence or 0.0)) * 2)
    for lap in laps:
        if lap.avg_cadence is not None:
            lap.avg_cadence = round((lap.avg_cadence + (lap.avg_fractional_cadence or 0.0)) * 2)
        if lap.max_cadence is not None:
            lap.max_cadence = lap.max_cadence * 2


def _session_window(session: FitSession) -> tuple[datetime, datetime] | None:
    """The wall-clock span a session owns, or None when the file did not say."""
    if session.start_time is None:
        return None
    length = session.total_elapsed_s if session.total_elapsed_s is not None else session.total_time_s
    return session.start_time, session.start_time + timedelta(seconds=length)


def _owner_of(when: datetime | None, sessions: list[FitSession]) -> int:
    """Index of the session whose window holds ``when``, or -1 for none.

    Windows are half-open: Garmin writes ``total_elapsed_time`` as the last
    timestamp minus ``start_time``, so one leg's closing second is the next
    leg's opening second, and the leg that STARTS there owns it. A record on a
    closing second that no later leg starts on still belongs to its leg.

    ``when`` goes through ``_as_datetime`` like every other FIT ``date_time``
    read here: a "system time" left as a raw int is not a wall-clock time and
    belongs to no leg, rather than a ``TypeError`` against a window.
    """
    when = _as_datetime(when)
    if when is None:
        return -1
    windows = [(idx, _session_window(session)) for idx, session in enumerate(sessions)]
    for idx, window in windows:
        if window is not None and window[0] <= when < window[1]:
            return idx
    for idx, window in windows:
        if window is not None and when == window[1]:
            return idx
    return -1


def _main_session(sessions: list[FitSession], owners: list[int]) -> FitSession | None:
    """The leg a multi-sport file is ABOUT.

    The session of the sport that owns most of the recorded seconds, and among
    that sport's sessions the longest timer time; when no record could be
    attributed (no timestamps, no ``start_time``) the longest timer time in the
    file. The last ``session`` message used to win, which for a triathlon file
    was the run leg — or the final transition (audit 2.15).
    """
    if not sessions:
        return None
    if len(sessions) == 1:
        return sessions[0]
    seconds_by_sport: dict[str | None, int] = {}
    for owner in owners:
        if owner >= 0:
            sport = sessions[owner].sport
            seconds_by_sport[sport] = seconds_by_sport.get(sport, 0) + 1
    if seconds_by_sport:
        main_sport = max(seconds_by_sport, key=lambda sport: seconds_by_sport[sport])
        candidates = [s for s in sessions if s.sport == main_sport]
    else:
        candidates = list(sessions)
    return max(candidates, key=lambda s: s.total_time_s)


def _extract_fit_from_zip(data: bytes) -> bytes:
    """If data is a ZIP archive, extract the .fit file from it."""
    import io
    import zipfile

    if not data[:4] == b"PK\x03\x04":
        return data
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        fit_names = [n for n in zf.namelist() if n.lower().endswith(".fit")]
        if not fit_names:
            raise ValueError("No .fit file found in ZIP archive")
        return zf.read(fit_names[0])


def parse_fit(fit_bytes: bytes) -> FitData:
    """Parse raw FIT file bytes into a FitData structure.

    Handles ZIP-wrapped FIT files (Garmin's ORIGINAL download format).

    Raises:
        ValueError: If the FIT file cannot be parsed.
    """
    try:
        fit_bytes = _extract_fit_from_zip(fit_bytes)
        fit_file = fitparse.FitFile(fit_bytes)
        fit_file.parse()
    except Exception as exc:
        raise ValueError(f"Failed to parse FIT file: {safe_text(exc)}") from exc

    records: list[FitRecord] = []
    laps: list[FitLap] = []
    lengths: list[FitLength] = []
    # Each lap's and length's `total_elapsed_time`, in order, for `_chain_starts`.
    lap_elapsed: list[object] = []
    length_elapsed: list[object] = []
    sessions: list[FitSession] = []
    device_infos: list[FitDeviceInfo] = []
    splits: list[FitSplit] = []
    timer_events: list[TimerEvent] = []
    # What each record says of the chest strap, beside `records`, and the beats the strap stored.
    strap: list[StrapSecond] = []
    stored_beats = StoredBeats()
    creator_manufacturer = None

    for message in fit_file.get_messages():
        msg_type = message.name

        if msg_type in _SPLIT_MESSAGE_NAMES:
            splits.append(_split_from(message))

        elif msg_type == "record":
            values = {f.name: f.value for f in message.fields}
            lat = values.get("position_lat")
            lon = values.get("position_long")
            position = None
            if lat is not None and lon is not None:
                position = (_semicircles_to_degrees(lat), _semicircles_to_degrees(lon))

            records.append(
                FitRecord(
                    # A raw-int "system time" is not a wall-clock time (see
                    # `_as_datetime`); as None the gap-fill skips the sample
                    # instead of subtracting an int from a datetime.
                    timestamp=_as_datetime(values.get("timestamp")),
                    hr=_beat_rate(values.get("heart_rate")),
                    power=values.get("power"),
                    speed=_first_present(values, "enhanced_speed", "speed"),
                    cadence=values.get("cadence"),
                    position=position,
                    altitude=_first_present(values, "enhanced_altitude", "altitude"),
                    stance_time=values.get("stance_time"),
                    stance_time_balance=values.get("stance_time_balance"),
                    vertical_oscillation=values.get("vertical_oscillation"),
                    vertical_ratio=values.get("vertical_ratio"),
                    step_length=values.get("step_length"),
                    fractional_cadence=values.get("fractional_cadence"),
                )
            )
            strap.append(strap_second(values))

        elif msg_type == "hr":
            stored_beats.add(message)

        elif msg_type == "lap":
            values = {f.name: f.value for f in message.fields}
            duration = values.get("total_timer_time")

            # The FIT trigger's own name (`LAP_TRIGGERS`); a value outside the profile is unknown.
            raw_trigger = _as_text(values.get("lap_trigger"))
            trigger = raw_trigger if raw_trigger in LAP_TRIGGERS else "unknown"

            raw_max_power = values.get("max_power")
            max_power = int(raw_max_power) if raw_max_power is not None else None

            lap_elapsed.append(values.get("total_elapsed_time"))
            laps.append(
                FitLap(
                    # The stated start only; a lap without one is placed by `_chain_starts`.
                    start=_as_datetime(values.get("start_time")),
                    # Rounded, as the pool lengths beside it are: truncating biased
                    # short reps fast (a 200 m in 40.9 s stored 40 s) and moved a CSS
                    # computed from two laps by up to about 0.5 % (BH-66).
                    duration_s=round(duration) if duration else 0,
                    distance_m=values.get("total_distance"),
                    avg_hr=_beat_rate(values.get("avg_heart_rate")),
                    max_hr=_beat_rate(values.get("max_heart_rate")),
                    avg_power=values.get("avg_power"),
                    avg_cadence=values.get("avg_cadence") or values.get("avg_running_cadence"),
                    trigger=trigger,
                    max_power=max_power,
                    total_ascent=values.get("total_ascent"),
                    total_descent=values.get("total_descent"),
                    avg_stance_time=values.get("avg_stance_time"),
                    avg_vertical_oscillation=values.get("avg_vertical_oscillation"),
                    avg_step_length=values.get("avg_step_length"),
                    max_cadence=values.get("max_running_cadence") or values.get("max_cadence"),
                    normalized_power=(
                        int(values["normalized_power"])
                        if values.get("normalized_power") is not None
                        else None
                    ),
                    avg_fractional_cadence=values.get("avg_fractional_cadence"),
                )
            )

        elif msg_type == "length":
            # Field names are fitparse's profile vocabulary for mesg 101
            # (`total_timer_time`, `total_strokes`, `swim_stroke`, `length_type`);
            # the enums arrive as profile names when known and raw ints when not,
            # and `_as_text` makes both comparable.
            values = {f.name: f.value for f in message.fields}
            strokes = values.get("total_strokes")
            length_elapsed.append(values.get("total_elapsed_time"))
            lengths.append(
                FitLength(
                    start=_as_datetime(values.get("start_time")),
                    duration_s=float(values.get("total_timer_time") or 0.0),
                    length_type=_as_text(values.get("length_type")),
                    swim_stroke=_as_text(values.get("swim_stroke")),
                    stroke_count=int(strokes) if strokes is not None else None,
                )
            )

        elif msg_type == "event":
            values = {f.name: f.value for f in message.fields}
            when = _as_datetime(values.get("timestamp"))
            if _as_text(values.get("event")) == "timer" and when is not None:
                timer_events.append(TimerEvent(when=when, kind=_as_text(values.get("event_type")) or ""))

        elif msg_type == "file_id":
            values = {f.name: f.value for f in message.fields}
            if creator_manufacturer is None:
                creator_manufacturer = values.get("manufacturer")

        elif msg_type == "device_info":
            values = {f.name: f.value for f in message.fields}
            device_infos.append(
                FitDeviceInfo(
                    device_type=values.get("device_type"),
                    antplus_device_type=values.get("antplus_device_type"),
                    ant_device_type=values.get("ant_device_type"),
                    source_type=values.get("source_type"),
                    manufacturer=values.get("manufacturer"),
                    product=values.get("garmin_product") or values.get("product"),
                )
            )

        elif msg_type == "session":
            values = {f.name: f.value for f in message.fields}
            sport_val = values.get("sport")
            sport_str = sport_val.name if hasattr(sport_val, "name") else str(sport_val) if sport_val else None
            pool_length = values.get("pool_length")
            sessions.append(
                FitSession(
                    sport=sport_str,
                    total_time_s=values.get("total_timer_time") or 0,
                    total_distance_m=values.get("total_distance"),
                    total_elapsed_s=values.get("total_elapsed_time"),
                    start_time=_as_datetime(values.get("start_time")),
                    pool_length_m=float(pool_length) if pool_length else None,
                )
            )

    # On the watch's own clock, which the stored beats are timed on, and before any second is filled in.
    strap_hr_only = (
        len(sessions) == 1 and sessions[0].sport == "running" and keep_strap_hr(records, strap, stored_beats)
    )

    # The pause budget is the whole file's: every leg's elapsed minus timer.
    # The main leg's alone would leave the other legs' pauses to be
    # interpolated as if the athlete had kept moving. Only the share inside the
    # records' span is placed (`_pause_budget_within_records`).
    with_elapsed = [s for s in sessions if s.total_elapsed_s is not None]
    pause_seconds = None
    if with_elapsed:
        pause_seconds = sum(max(0, round(s.total_elapsed_s - s.total_time_s)) for s in with_elapsed)
    # The clock check reads the whole file's wall clock too, and only when every
    # leg stated one: a leg without an elapsed time would read as no time at all.
    # A leg's wall clock is never shorter than its timer (Zwift states an elapsed
    # time a fraction of a second under it). The cut comes first, so the records
    # are attributed to legs on the timeline every later step reads: on the jumped
    # clock, a leg's records after the jump fell outside its window, and a run leg's
    # cadence stayed one-foot there.
    elapsed_seconds = None
    if sessions and len(with_elapsed) == len(sessions):
        elapsed_seconds = sum(max(s.total_elapsed_s, s.total_time_s) for s in sessions)
    clock_jump_s = _rebase_clock_jumps(
        records, laps, lengths, sessions, splits, elapsed_seconds=elapsed_seconds, timer_events=timer_events
    )

    # Placed after the loop, so a summary-last file (the session message at the end) and a
    # summary-first one place their laps alike, and after the cut: a chained start adds real
    # elapsed time to a stated one, so it is a time on the repaired clock, and a stated start
    # on the jumped clock would carry the jump into every lap chained from it.
    first_start = min((leg.start_time for leg in sessions if leg.start_time is not None), default=None)
    _chain_starts(laps, lap_elapsed, first_start)
    # Lengths are a pool swim's, so their chain starts at the swim leg's start.
    swim_start = min(
        (leg.start_time for leg in sessions if leg.sport == "swimming" and leg.start_time is not None),
        default=first_start,
    )
    _chain_starts(lengths, length_elapsed, swim_start)

    owners = [_owner_of(r.timestamp, sessions) for r in records] if len(sessions) > 1 else []
    session = _main_session(sessions, owners)
    if session is None:
        session = FitSession(sport=None, total_time_s=0, total_distance_m=None)
    if len(sessions) > 1:
        logger.info(
            "fit_parser.multisport",
            session_count=len(sessions),
            sports=[s.sport for s in sessions],
            main_sport=session.sport,
        )

    if len(sessions) > 1 and any(owner >= 0 for owner in owners):
        # Each leg normalises its own records and laps: a run leg's one-foot
        # cadence doubles while the bike leg beside it is left alone.
        for idx, leg in enumerate(sessions):
            leg_records = [r for r, owner in zip(records, owners, strict=True) if owner == idx]
            leg_laps = [lap for lap in laps if _owner_of(lap.start, sessions) == idx]
            _normalise_step_cadence(leg_records, leg_laps, leg.sport)
    else:
        _normalise_step_cadence(records, laps, session.sport)

    pause_seconds = _pause_budget_within_records(records, sessions, pause_seconds)
    records = _fill_timestamp_gaps(records, pause_seconds=pause_seconds, stops=_timer_stops(timer_events))

    return FitData(
        records=records,
        laps=laps,
        session=session,
        device_infos=device_infos,
        creator_manufacturer=creator_manufacturer,
        session_count=len(sessions),
        interpolated_seconds=sum(1 for r in records if r.is_interpolated),
        lengths=lengths,
        clock_jump_s=clock_jump_s,
        splits=splits,
        strap_hr_only=strap_hr_only,
    )


def _fit_time(raw: object) -> datetime | None:
    """A raw FIT ``date_time`` count as the naive UTC datetime fitparse gives a known field, or
    None for "system time" and an absent value (see :func:`_as_datetime`)."""
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, int) and raw >= _FIT_MIN_WALL_CLOCK:
        return _FIT_EPOCH + timedelta(seconds=raw)
    return None


def _scaled(raw: object, scale: float) -> float | None:
    return raw / scale if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None


def _split_from(message: DataMessage) -> FitSplit:
    """A ``split`` message read by field number from its raw values (see :data:`SPLIT_MESG_NUM`).
    A developer field (a Connect IQ app's) numbers itself in its own space, so it is left out."""
    raw = {f.def_num: f.raw_value for f in message.fields if not isinstance(f.field_def, DevFieldDefinition)}
    kind = raw.get(_SPLIT_TYPE)
    return FitSplit(
        split_type=STEP_SPLIT_TYPES.get(kind, _as_text(kind)) if isinstance(kind, int) else _as_text(kind),
        start=_fit_time(raw.get(_SPLIT_START)),
        end=_fit_time(raw.get(_SPLIT_END)),
        timer_s=_scaled(raw.get(_SPLIT_TIMER), 1000.0) or 0.0,
        elapsed_s=_scaled(raw.get(_SPLIT_ELAPSED), 1000.0),
        distance_m=_scaled(raw.get(_SPLIT_DISTANCE), 100.0),
    )


@dataclass(frozen=True)
class _ClockJump:
    """One forward discontinuity of the device clock, in the timestamps as written."""

    before: datetime  # the last record before the step
    after: datetime  # the first record after it
    cut: timedelta  # the seconds the timeline loses there


def _find_clock_jumps(records: list[FitRecord], *, elapsed_seconds: float | None) -> list[_ClockJump]:
    """Where the record span runs past the file's wall clock, and by how much.

    The excess over the stated elapsed time is not recorded time: it is cut out
    of the step that holds it. That is the SMALLEST step at least as long as
    the excess, so a real pause longer than the jump (which the pause budget
    accounts for) is never taken for it; an excess no single step holds is cut
    from the largest steps whole, then from the smallest that holds the rest.
    """
    if elapsed_seconds is None:
        return []
    stamps = [r.timestamp for r in records if r.timestamp is not None]
    if len(stamps) < 2:
        return []
    excess = round((stamps[-1] - stamps[0]).total_seconds()) + 1 - round(elapsed_seconds)
    if excess <= CLOCK_SLACK_S:
        return []
    steps: dict[int, int] = {}
    for i, (a, b) in enumerate(zip(stamps, stamps[1:], strict=False)):
        missing = round((b - a).total_seconds()) - 1
        if missing > 0:
            steps[i] = missing
    cuts: dict[int, int] = {}
    remaining = excess
    while remaining > 0 and steps:
        holding = [i for i, missing in steps.items() if missing >= remaining]
        if holding:
            i = min(holding, key=lambda i: (steps[i], i))
            cuts[i] = remaining
            break
        i = max(steps, key=lambda i: (steps[i], -i))
        cuts[i] = steps.pop(i)
        remaining -= cuts[i]
    return [
        _ClockJump(before=stamps[i], after=stamps[i + 1], cut=timedelta(seconds=seconds))
        for i, seconds in sorted(cuts.items())
    ]


def _rebased(when: datetime | None, jumps: list[_ClockJump]) -> datetime | None:
    """``when`` on the timeline with the jumps cut out of it."""
    if when is None:
        return None
    shift = timedelta(0)
    for jump in jumps:
        if when >= jump.after:
            shift += jump.cut
            continue
        if when > jump.before:
            # Inside the step: a time in its kept part stays put, a time in the
            # part that was cut lands on the record that closes the step.
            return min(when, jump.after - jump.cut) - shift
        break
    return when - shift


def _rebase_clock_jumps(
    records: list[FitRecord],
    laps: list[FitLap],
    lengths: list[FitLength],
    sessions: list[FitSession],
    splits: list[FitSplit],
    *,
    elapsed_seconds: float | None,
    timer_events: list[TimerEvent] | None = None,
) -> int:
    """Cut a forward clock jump out of the timeline, in place; the seconds cut.

    A watch whose clock jumped forward mid-activity writes the later records,
    and the laps and lengths that start after them, hours later than they
    happened, while the elapsed time it states is the real one. The gap-fill
    had no pause budget for the step (elapsed equals timer) and interpolated it
    into hours of moving samples: the census found runs stored at several times
    their real load, with zone minutes far beyond their duration (BH-07). Every
    later record, lap, length, split and session start moves back by the cut, so
    the laps and the watch's steps keep their offsets in the stream;
    ``FitData.clock_jump_s`` carries the total for the transformer's anomaly.
    """
    jumps = _find_clock_jumps(records, elapsed_seconds=elapsed_seconds)
    if not jumps:
        return 0
    for record in records:
        record.timestamp = _rebased(record.timestamp, jumps)
    for lap in laps:
        lap.start = _rebased(lap.start, jumps)
    for length in lengths:
        length.start = _rebased(length.start, jumps)
    for split in splits:
        split.start = _rebased(split.start, jumps)
        split.end = _rebased(split.end, jumps)
    for session in sessions:
        session.start_time = _rebased(session.start_time, jumps)
    for event in timer_events or ():
        event.when = _rebased(event.when, jumps)
    cut_s = round(sum((jump.cut for jump in jumps), timedelta(0)).total_seconds())
    logger.warning("fit_parser.clock_jump", jumps=len(jumps), cut_s=cut_s, elapsed_s=elapsed_seconds)
    return cut_s


def _interpolate(a: int | float | None, b: int | float | None, fraction: float):
    if a is None:
        return b
    if b is None:
        return a
    return a + (b - a) * fraction


def _interpolate_int(a: int | None, b: int | None, fraction: float) -> int | None:
    value = _interpolate(a, b, fraction)
    return round(value) if value is not None else None


def _next_later_stamp(records: list[FitRecord], start: int, stamp: datetime) -> datetime | None:
    """The first timestamp at or after index ``start`` that is later than ``stamp``, or None."""
    for index in range(start, len(records)):
        later = records[index].timestamp
        if later is not None and later > stamp:
            return later
    return None


def _retime_duplicate_stamps(records: list[FitRecord]) -> list[FitRecord]:
    """One sample per second: a duplicate stamp moves into the empty second after it, or goes.

    Zwift stamps two samples with one second and then skips the next (the census:
    hundreds per ride, every duplicate followed by a 2-s step), so a duplicate is
    the next second's sample stamped early, and it moves into that empty second. A
    duplicate with no empty second after it is dropped. Kept as an extra sample, it
    made a 1 200-sample window shorter than 20 minutes and inflated the stream's
    peaks (BH-67). A record without a timestamp stays where it is; a backward step
    (never seen in the archive) is left to the fill, as before.

    Linear in the records: within one run of duplicates only unstamped records can sit
    between two of them (any other stamp ends the run), so the first later stamp is
    the same for the whole run and is looked up once. Looked up per duplicate, a
    file whose clock froze cost the square of its length.
    """
    out: list[FitRecord] = []
    placed: datetime | None = None  # the last placed record's stamp, re-timed or not
    written: datetime | None = None  # the last stamped record's stamp as the file wrote it
    following: datetime | None = None  # the first stamp after the current run of duplicates
    in_run = False
    retimed = dropped = 0
    for index, record in enumerate(records):
        stamp = record.timestamp
        if stamp is None:
            out.append(record)
            continue
        if stamp == written and placed is not None:
            if not in_run:
                following = _next_later_stamp(records, index + 1, stamp)
                in_run = True
            candidate = placed + timedelta(seconds=1)
            if following is not None and candidate < following:
                out.append(replace(record, timestamp=candidate))
                placed = candidate
                retimed += 1
            else:
                dropped += 1
            continue
        out.append(record)
        placed = written = stamp
        in_run = False
    if retimed or dropped:
        logger.info("fit_parser.duplicate_stamps", retimed=retimed, dropped=dropped)
    return out


def _pause_sample(rec: FitRecord, offset: int) -> FitRecord:
    """A second the device was paused: a rest sample, so the 1 Hz stream stays
    positionally honest. Its HR 0 / 0 W / 0 m/s / cadence 0 are placeholders, not
    readings — the stream builder and the interval analytics read them as gaps
    (``is_pause``) — and the athlete's altitude carries on."""
    return FitRecord(
        timestamp=rec.timestamp + timedelta(seconds=offset),
        hr=0, power=0, speed=0.0, cadence=0, position=None, altitude=rec.altitude,
        is_pause=True,
    )


def _missing_sample(rec: FitRecord, offset: int) -> FitRecord:
    """A timer second inside a hole too long to interpolate: on the timeline, with no reading."""
    return FitRecord(
        timestamp=rec.timestamp + timedelta(seconds=offset),
        hr=None, power=None, speed=None, cadence=None, position=None, altitude=None,
    )


def _interpolated_sample(rec: FitRecord, next_rec: FitRecord, offset: int, delta_s: int) -> FitRecord:
    """A smart-recording second: the straight line between the two samples around it. Its heart rate needs
    both: beside a discarded one it is discarded too, never the other's value carried over."""
    fraction = offset / delta_s
    hr_discarded = rec.hr_discarded or next_rec.hr_discarded
    return FitRecord(
        timestamp=rec.timestamp + timedelta(seconds=offset),
        hr=None if hr_discarded else _interpolate_int(rec.hr, next_rec.hr, fraction),
        power=_interpolate_int(rec.power, next_rec.power, fraction),
        speed=_interpolate(rec.speed, next_rec.speed, fraction),
        cadence=_interpolate_int(rec.cadence, next_rec.cadence, fraction),
        position=None,
        altitude=_interpolate(rec.altitude, next_rec.altitude, fraction),
        stance_time=_interpolate(rec.stance_time, next_rec.stance_time, fraction),
        stance_time_balance=_interpolate(rec.stance_time_balance, next_rec.stance_time_balance, fraction),
        vertical_oscillation=_interpolate(rec.vertical_oscillation, next_rec.vertical_oscillation, fraction),
        vertical_ratio=_interpolate(rec.vertical_ratio, next_rec.vertical_ratio, fraction),
        step_length=_interpolate(rec.step_length, next_rec.step_length, fraction),
        is_interpolated=True,
        hr_discarded=hr_discarded,
    )


def _pause_budget_within_records(
    records: list[FitRecord], sessions: list[FitSession], pause_seconds: int | None
) -> int | None:
    """The share of the pause budget (every leg's elapsed − timer) that lies between the first
    and the last record, which is all :func:`_fill_timestamp_gaps` can place: at most the records'
    span less the timer. A watch left stopped after its last record (or before its first) states
    that wait in its elapsed time too, and the budget handed on whole went, largest gap first, to
    the smart-recording gaps the timer ran through, so timer seconds read as pause-fill. None stays
    None (no elapsed time stated); a file without two stamped records keeps its budget."""
    if pause_seconds is None:
        return None
    stamps = [r.timestamp for r in records if isinstance(r.timestamp, datetime)]
    if len(stamps) < 2:
        return pause_seconds
    span_s = (max(stamps) - min(stamps)).total_seconds() + 1
    timer_s = sum(float(s.total_time_s or 0) for s in sessions)
    return min(pause_seconds, max(0, round(span_s - timer_s)))


def _timer_stops(events: list[TimerEvent]) -> list[tuple[datetime, datetime | None]]:
    """The spans the timer stood still, ``[stop, start)`` in file order of time; a stop with no
    later start runs open (None). Every ``stop*`` kind stops the timer; a second stop while
    stopped, or a start while running, changes nothing."""
    stops: list[tuple[datetime, datetime | None]] = []
    stopped_at: datetime | None = None
    for event in sorted(events, key=lambda e: e.when):
        if event.kind.startswith("stop"):
            if stopped_at is None:
                stopped_at = event.when
        elif event.kind == "start" and stopped_at is not None:
            stops.append((stopped_at, event.when))
            stopped_at = None
    if stopped_at is not None:
        stops.append((stopped_at, None))
    return stops


def _stopped_seconds_by_gap(
    records: list[FitRecord], gap_sizes: dict[int, int], stops: list[tuple[datetime, datetime | None]]
) -> dict[int, int]:
    """Per gap between two records (``gap_sizes``' keys), how many of its missing seconds lie in a
    span the timer stood still (:func:`_timer_stops`)."""
    out: dict[int, int] = {}
    for i, missing in gap_sizes.items():
        start = records[i].timestamp
        seconds = 0
        for stop, resume in stops:
            first = max(1, round((stop - start).total_seconds()))
            last = missing if resume is None else min(missing, round((resume - start).total_seconds()) - 1)
            seconds += max(0, last - first + 1)
        if seconds:
            out[i] = min(seconds, missing)
    return out


def _allocate_pause(
    gap_sizes: dict[int, int], budget: int, stopped: dict[int, int]
) -> dict[int, int]:
    """The pause budget per gap. The seconds the timer events place in a gap go first (``stopped``,
    largest first), then the rest of those gaps (a stop's own edge second), then the largest gaps,
    as before the events were read: with no event the budget goes to the largest gaps alone, and
    so does any part of it the events do not place."""
    pause_by_gap: dict[int, int] = {}
    remaining = max(0, budget)
    by_size = sorted(stopped.items(), key=lambda item: (-item[1], item[0]))
    passes = (
        [(i, seconds) for i, seconds in by_size],
        [(i, gap_sizes[i]) for i, _ in by_size],
        sorted(gap_sizes.items(), key=lambda item: (-item[1], item[0])),
    )
    for gaps in passes:
        for i, upto in gaps:
            if remaining <= 0:
                return pause_by_gap
            room = upto - pause_by_gap.get(i, 0)
            if room > 0:
                allocated = min(room, remaining)
                pause_by_gap[i] = pause_by_gap.get(i, 0) + allocated
                remaining -= allocated
    return pause_by_gap


def _fill_timestamp_gaps(
    records: list[FitRecord],
    *,
    pause_seconds: int | None = None,
    stops: list[tuple[datetime, datetime | None]] | None = None,
) -> list[FitRecord]:
    """Build a positionally honest 1 Hz stream from timestamped FIT records.

    A duplicate stamp first moves into the empty second after it, or is dropped
    (:func:`_retime_duplicate_stamps`). Missing timestamp seconds can then mean
    a device pause, Garmin smart recording, or a recording hole.
    ``total_elapsed_time - total_timer_time`` supplies the pause budget, filled
    with rest samples where the file's timer stop and start events put it
    (``stops``, :func:`_allocate_pause`); what they do not place, and all of it in
    a file without them, goes to the largest gaps. What the
    budget does not cover is linearly interpolated when it is at most
    :data:`MAX_INTERPOLATED_GAP_S` long, and filled with missing samples (every
    reading None, neither pause nor interpolated) when it is longer: a line
    across minutes with the timer running invents movement (BH-67). When the
    session does not expose elapsed time (including direct unit-test calls),
    preserve the conservative legacy behavior and treat every missing second as
    a pause.
    """
    if len(records) < 2:
        return records

    # Skip if no usable timestamps
    if not any(r.timestamp is not None for r in records):
        return records

    records = _retime_duplicate_stamps(records)

    gap_sizes: dict[int, int] = {}
    for i, (rec, next_rec) in enumerate(zip(records, records[1:], strict=False)):
        if rec.timestamp is None or next_rec.timestamp is None:
            continue
        missing = round((next_rec.timestamp - rec.timestamp).total_seconds()) - 1
        if missing > 0:
            gap_sizes[i] = missing

    pause_by_gap: dict[int, int] = {}
    if pause_seconds is None:
        pause_by_gap = dict(gap_sizes)
    else:
        # The timer events say where the watch stood still; without them, a real pause is
        # overwhelmingly more likely to be the largest gap. Deterministic either way.
        stopped = _stopped_seconds_by_gap(records, gap_sizes, stops) if stops else {}
        pause_by_gap = _allocate_pause(gap_sizes, pause_seconds, stopped)

    filled: list[FitRecord] = []
    gap_count = 0
    pause_filled_seconds = 0
    interpolated_seconds = 0
    missing_seconds = 0

    for i, rec in enumerate(records):
        filled.append(rec)

        if i == len(records) - 1:
            break

        next_rec = records[i + 1]
        if rec.timestamp is None or next_rec.timestamp is None:
            continue

        delta_s = round((next_rec.timestamp - rec.timestamp).total_seconds())
        if delta_s <= 1:
            continue

        gap_count += 1
        seconds_to_fill = delta_s - 1  # exclude boundaries (current and next)
        pause_fill = pause_by_gap.get(i, 0)
        uncovered = seconds_to_fill - pause_fill
        hole = uncovered > MAX_INTERPOLATED_GAP_S
        pause_filled_seconds += pause_fill
        if hole:
            missing_seconds += uncovered
        else:
            interpolated_seconds += uncovered

        for offset in range(1, delta_s):
            if offset <= pause_fill:
                filled.append(_pause_sample(rec, offset))
            elif hole:
                filled.append(_missing_sample(rec, offset))
            else:
                filled.append(_interpolated_sample(rec, next_rec, offset, delta_s))

    if gap_count > 0:
        logger.info(
            "fit_parser.gaps_filled",
            gap_count=gap_count,
            pause_seconds=pause_filled_seconds,
            interpolated_seconds=interpolated_seconds,
            missing_seconds=missing_seconds,
        )

    return filled
