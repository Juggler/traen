"""The snapshot's data dictionary: every table and column the query tool serves, said once.

``TABLES`` is the ONE source. The snapshot's ``data_dictionary`` table is generated from it
(:func:`dictionary_rows`), the tool's 0-row answer and its refusals list a table's columns from
it, and the harness's ``query-dictionary`` check holds it equal, both ways, to the tables
``schema.DDL`` creates. A column the builder writes is added here, in ``schema`` and in the
builder together, or the check (and the build's strict insert) fails.

What a row says: the column's SQLite type, its unit (also the end of its name), what it means,
who measured it (``MEASURED_BY``) and, for a closed vocabulary, its allowed values. A table's own
row (``column_name`` ``*``) says its grain, key and joins; the rows of table ``*`` are the rules
that hold for every table and the recipes for the usual traps.
"""

from __future__ import annotations

from typing import NamedTuple, get_args

from traen.analytics.ai_estimates import POINTS, UNITS, ZONE_LIMITS
from traen.analytics.strength_catalogue import BODY_PART
from traen.analytics.strength_max import MOST_REPS
from traen.analytics.swim_pace import SWIM_PACE_BASIS
from traen.enums import EffortLabel, SportType
from traen.transformers.base import DATA_TIERS

DEVICE = "device"
GARMIN = "Garmin estimate"
TRAEN = "traen calculation"
ATHLETE = "athlete"
AI = "AI estimate"

#: Who measured a column: the watch or sensor, Garmin's own model, traen's derivation, the athlete, an AI agent.
MEASURED_BY = (DEVICE, GARMIN, TRAEN, ATHLETE, AI)

#: The snapshot's numbers the text below states, here so the text and the code read one value: a title's
#: characters (``snapshot``), the days ``days`` runs past today, the months of threshold samples, and the
#: values ``median()`` and ``stdev()`` take at most (``sqlite_run``).
TITLE_CHARS = 60
FUTURE_DAYS = 28
THRESHOLD_MONTHS = 24
MAX_AGGREGATE_VALUES = 100_000
#: Every sport, in ``SportType``'s order: what a sport column holds and the per-sport columns are of.
SPORTS: tuple[str, ...] = tuple(s.value for s in SportType)


class Column(NamedTuple):
    name: str
    type: str  # INTEGER, REAL or TEXT
    unit: str | None
    meaning: str
    measured_by: str
    allowed: str | None = None


class Table(NamedTuple):
    name: str
    kind: str  # table or view
    grain: str
    key: str
    joins: str
    columns: tuple[Column, ...]


#: ``Column``, by a name short enough for the tables below.
_c = Column


_BINARY = "0, 1"
_SPORTS = ", ".join(SPORTS)
_WEEKDAYS = "Mon, Tue, Wed, Thu, Fri, Sat, Sun"


def _calendar(day: str) -> tuple[Column, ...]:
    """The weekday and week of a row's ``day`` column."""
    return (
        _c("weekday", "TEXT", None, f"Weekday of {day}.", TRAEN, _WEEKDAYS),
        _c("iso_week", "TEXT", None, f"ISO week of {day}, YYYY-Www.", TRAEN),
        _c("week_start", "TEXT", None, "Monday of that ISO week; joins days.week_start.", TRAEN),
    )


def _load_state(prefix: str, scope: str) -> tuple[Column, ...]:
    name = f"{prefix}_" if prefix else ""
    return (
        _c(f"{name}load", "REAL", None, f"Load done that day, {scope} (sum of activities.load).", TRAEN),
        _c(f"{name}ctl", "REAL", None, f"Chronic training load (42-day EMA of load), {scope}.", TRAEN),
        _c(f"{name}atl", "REAL", None, f"Acute training load (7-day EMA of load), {scope}.", TRAEN),
        _c(f"{name}tsb", "REAL", None, f"Training stress balance, ctl − atl, {scope}.", TRAEN),
    )


_BODY_PART = _c("body_part", "TEXT", None, "Body part, read from the exercise's name.", TRAEN,
                ", ".join(dict.fromkeys(BODY_PART.values())))
_MOVEMENT = _c("movement", "TEXT", None, "Movement, read from the exercise's name.", TRAEN, ", ".join(BODY_PART))


TABLES: tuple[Table, ...] = (
    Table(
        "days", "table",
        f"One row per day on the athlete's calendar, from the first activity to {FUTURE_DAYS} days ahead "
        "(further when a session is planned later).",
        "date",
        "Any table's date, morning_date or week_start.",
        (
            _c("date", "TEXT", None, "The day, YYYY-MM-DD.", TRAEN),
            *_calendar("date"),
            _c("is_today", "INTEGER", None, "1 on the athlete's today.", TRAEN, _BINARY),
            _c("is_future", "INTEGER", None, "1 after today.", TRAEN, _BINARY),
            _c("illness_id", "TEXT", None, "The recorded illness (its plan item id) covering this day; NULL "
               "outside one. One id a day: a day two illnesses share holds the newer one's. Its onset, and "
               "which days it counts, are its episode's (plan_items).", ATHLETE),
        ),
    ),
    Table(
        "activities", "table",
        "One row per session that stands: recorded by a device or logged by the athlete. A "
        "self-report a recording replaced, and one the athlete took back, are not here.",
        "activity_key",
        "laps, swim_lengths, zones and peak_efforts by activity_key; planned_sessions by "
        "planned_session_id = session_id; days by date.",
        (
            _c("activity_key", "TEXT", None, "The session's key (Garmin's id, or man_… for a self-report): "
               "what activity_detail takes.", DEVICE),
            _c("date", "TEXT", None, "Day the session started.", DEVICE),
            _c("start_local", "TEXT", None, "Start on the athlete's clock, YYYY-MM-DD HH:MM; NULL for a self-report "
               "or import given no clock time.", DEVICE),
            _c("end_local", "TEXT", None, "End on the athlete's clock, YYYY-MM-DD HH:MM: start_local plus the "
               "longer of duration_min and the recording's elapsed time, pauses included; NULL where start_local "
               "is.", TRAEN),
            *_calendar("date"),
            _c("sport", "TEXT", None, "Sport.", TRAEN, _SPORTS),
            _c("sub_sport", "TEXT", None, "Garmin's activity type (road_biking, virtual_ride, treadmill_running, "
               "lap_swimming …); NULL for a self-report.", DEVICE),
            _c("indoor", "INTEGER", None, "1 indoors (trainer, treadmill, pool, gym), 0 outdoors, NULL when the "
               "type is unknown.", TRAEN, _BINARY),
            _c("source", "TEXT", None, "How the session was recorded: typed_in is entered by hand in Garmin "
               "Connect, self_report logged in traen, import from the athlete's pre-device log.", TRAEN,
               "device, typed_in, self_report, import"),
            _c("device", "TEXT", None, "Garmin's id of the recording device; NULL when none is stored.", DEVICE),
            _c("title", "TEXT", None, f"The session's name, first {TITLE_CHARS} characters.", ATHLETE),
            _c("duration_min", "INTEGER", "min", "Recorded duration, whole minutes.", DEVICE),
            _c("moving_min", "REAL", "min", "Moving time; NULL when the device recorded none.", DEVICE),
            _c("distance_km", "REAL", "km", "Distance.", DEVICE),
            _c("load", "REAL", None, "Training load on traen's scale (100 = one hour at threshold): what "
               "fitness and training_load sum.", TRAEN),
            _c("load_basis", "TEXT", None, "What the load was computed from.", TRAEN,
               "power, power_curve, hr, pace, css, rpe, planned, explicit, duration"),
            _c("hr_load", "REAL", None, "Runs only: the load of the run's heart rate, on load's scale, kept beside "
               "its pace-based load (equal to load when hr is the basis); NULL for other sports and for a run "
               "without HR, a lactate threshold HR or a resting HR.", TRAEN),
            _c("intensity_ratio", "REAL", None, "Intensity relative to the threshold in force that day (IF for "
               "power); a load on power_curve used another.", TRAEN),
            _c("data_tier", "TEXT", None, "; ".join(f"{tier}: {meaning}" for tier, meaning in DATA_TIERS.items())
               + ".", TRAEN, ", ".join(DATA_TIERS)),
            _c("avg_hr_bpm", "INTEGER", "bpm", "Average heart rate; NULL when the strap measured under 80 % of a "
               "run (hr_measured_min).", DEVICE),
            _c("max_hr_bpm", "INTEGER", "bpm", "Highest heart rate; NULL as avg_hr_bpm.", DEVICE),
            _c("hr_source", "TEXT", None, "Where the heart rate came from.", DEVICE,
               "paired_sensor, wrist_optical, unknown"),
            _c("hr_measured_min", "REAL", "min", "Runs whose recording says when the chest strap measured well: "
               "those minutes, all that the run's heart-rate figures rest on. NULL where it does not say (every run "
               "before July 2026): there every reading counts, a dry strap's and the wrist's too, so an average can "
               "be a few bpm off one that leaves them out.", TRAEN),
            _c("avg_power_w", "INTEGER", "W", "Average power.", DEVICE),
            _c("normalized_power_w", "INTEGER", "W", "Normalized (weighted) power.", TRAEN),
            _c("max_power_w", "INTEGER", "W", "Highest power.", DEVICE),
            _c("pace_s_per_km", "REAL", "s/km", "Runs only: moving time over distance, the recorded duration "
               "where moving_min is NULL.", TRAEN),
            _c("pace_s_per_100m", "REAL", "s/100m", f"Swims only: {SWIM_PACE_BASIS}; NULL with no distance, or "
               "for a self-report with no swim report or an untimed rep in it.", TRAEN),
            _c("avg_cadence_per_min", "REAL", "1/min", "Average cadence: rpm on the bike, steps a minute "
               "running.", DEVICE),
            _c("elevation_gain_m", "REAL", "m", "Total ascent.", DEVICE),
            _c("decoupling_pct", "REAL", "%", "Aerobic decoupling: (first-half EF − second-half EF) / "
               "first-half EF × 100.", TRAEN),
            _c("decoupling_basis", "TEXT", None, "What decoupling_pct compares with heart rate.", TRAEN,
               "speed_hr, power_hr"),
            _c("efficiency_factor", "REAL", None, "Output per heartbeat: normalized power / avg HR on the bike "
               "(W/bpm), speed / avg HR running ((m/s)/bpm).", TRAEN),
            _c("ef_basis", "TEXT", None, "The output efficiency_factor divides.", TRAEN,
               "weighted_power, grade_adjusted_speed, raw_speed"),
            _c("rpe", "REAL", None, "Session effort, 1-10.", ATHLETE),
            _c("rpe_source", "TEXT", None, "Whose rpe: athlete (traen's post-session record), athlete_log (a "
               "self-report), watch (asked by the watch).", ATHLETE, "athlete, athlete_log, watch"),
            _c("feel", "INTEGER", None, "How the athlete felt, 1 (very weak) to 5 (very strong).", ATHLETE),
            _c("effort_label", "TEXT", None, "How hard the session's hardest part was, in the athlete's words: "
               "all_out had nothing left, race and hard had; NULL when they have not said.", ATHLETE,
               ", ".join(get_args(EffortLabel))),
            _c("fresh", "INTEGER", None, "1 when they were rested as it began, 0 when not; NULL when they have "
               "not said.", ATHLETE, _BINARY),
            _c("reserve_min", "INTEGER", "min", "How many more minutes they say they could have held it; 0: "
               "nothing left.", ATHLETE),
            _c("planned_session_id", "TEXT", None, "The planned session this one completed "
               "(planned_sessions.session_id); NULL when unplanned.", TRAEN),
            _c("has_notes", "INTEGER", None, "1 when the athlete wrote notes on it (activity_detail has them).",
               ATHLETE, _BINARY),
            _c("flags", "TEXT", None, "Comma-separated recording anomalies (power_spikes, hr_dropouts …); "
               "athlete_flagged: the athlete marked the recording a glitch.", TRAEN),
            _c("aerobic_te", "REAL", None, "Garmin's aerobic training effect, 0-5.", GARMIN),
            _c("anaerobic_te", "REAL", None, "Garmin's anaerobic training effect, 0-5.", GARMIN),
            _c("temperature_c", "REAL", "°C", "Air temperature from the weather record; outdoor sessions "
               "only.", GARMIN),
            _c("shoe_id", "TEXT", None, "A run's shoe (shoes.shoe_id): the one the athlete set on it, else the "
               "shoe of the planned session it completed; NULL when none, and on other sports.", TRAEN),
            _c("shoe_source", "TEXT", None, "Where shoe_id came from: athlete (set on the run), session_athlete "
               "(the planned session's, set by the athlete), session_job (the planned session's, picked by "
               "traen and not confirmed by the athlete).", TRAEN, "athlete, session_athlete, session_job"),
        ),
    ),
    Table(
        "laps", "table",
        "One row per recorded lap or interval of an activity. Pool lengths are in swim_lengths, never here.",
        "activity_key, lap",
        "activities by activity_key.",
        (
            _c("activity_key", "TEXT", None, "The activity.", DEVICE),
            _c("lap", "INTEGER", None, "Lap number within the activity, from 1.", DEVICE),
            _c("kind", "TEXT", None, "The lap's kind as the file records it (a workout step's warmup, active, "
               "recovery, cooldown …); NULL when it records none.", DEVICE),
            _c("trigger", "TEXT", None, "What ended the lap (manual, distance, time …).", DEVICE),
            _c("start_offset_s", "INTEGER", "s", "Wall-clock seconds from the activity's start.", DEVICE),
            _c("duration_s", "INTEGER", "s", "Lap time.", DEVICE),
            _c("distance_m", "REAL", "m", "Lap distance.", DEVICE),
            _c("pace_s_per_km", "REAL", "s/km", "Lap pace per km, every sport (divide by 10 for a swim's "
               "per 100 m).", DEVICE),
            _c("avg_hr_bpm", "INTEGER", "bpm", "Average heart rate.", DEVICE),
            _c("max_hr_bpm", "INTEGER", "bpm", "Highest heart rate.", DEVICE),
            _c("avg_power_w", "INTEGER", "W", "Average power.", DEVICE),
            _c("max_power_w", "INTEGER", "W", "Highest power.", DEVICE),
            _c("normalized_power_w", "INTEGER", "W", "Normalized power.", DEVICE),
            _c("avg_cadence_per_min", "INTEGER", "1/min", "Average cadence.", DEVICE),
            _c("elevation_gain_m", "REAL", "m", "Ascent.", DEVICE),
            _c("elevation_loss_m", "REAL", "m", "Descent.", DEVICE),
            _c("dominant_zone", "TEXT", None, "traen's zone holding most of the lap's time.", TRAEN),
        ),
    ),
    Table(
        "swim_lengths", "table",
        "One row per pool length of a swim: swum, or a rest at the wall (idle = 1).",
        "activity_key, length",
        "activities by activity_key.",
        (
            _c("activity_key", "TEXT", None, "The swim.", DEVICE),
            _c("length", "INTEGER", None, "Length number within the swim, from 1.", DEVICE),
            _c("idle", "INTEGER", None, "1 for a rest at the wall.", DEVICE, _BINARY),
            _c("start_offset_s", "INTEGER", "s", "Wall-clock seconds from the swim's start.", DEVICE),
            _c("duration_s", "INTEGER", "s", "Time.", DEVICE),
            _c("distance_m", "REAL", "m", "The pool length; NULL on a rest.", DEVICE),
            _c("stroke_count", "INTEGER", None, "Strokes; NULL on a rest.", DEVICE),
            _c("stroke", "TEXT", None, "Stroke (freestyle, breaststroke, backstroke, butterfly, drill, mixed); "
               "NULL on a rest.", DEVICE),
        ),
    ),
    Table(
        "zones", "table",
        "One row per activity, zone basis and zone with time in it: hr zones Z1-Z5c on lactate threshold "
        "HR, power zones Z1-Z6 on FTP. Pace zones are not stored.",
        "activity_key, basis, zone",
        "activities by activity_key.",
        (
            _c("activity_key", "TEXT", None, "The activity.", DEVICE),
            _c("date", "TEXT", None, "Day of the activity.", DEVICE),
            _c("sport", "TEXT", None, "Sport of the activity.", TRAEN, _SPORTS),
            _c("basis", "TEXT", None, "What the zones are of.", TRAEN, "hr, power"),
            _c("is_primary", "INTEGER", None, "1 on the one basis that counts for the activity: its load's, "
               "else power where a ride has it, else hr.", TRAEN, _BINARY),
            _c("zone", "TEXT", None, "Zone name.", TRAEN, "Z1, Z2, Z3, Z4, Z5a, Z5b, Z5c (hr); Z1-Z6 (power)"),
            _c("time_min", "REAL", "min", "Time in the zone. On a partial-tier activity the hr time is the "
               "whole duration, in the zone of the average HR.", TRAEN),
        ),
    ),
    Table(
        "wellness", "table",
        "One row per morning with any stored reading. Night metrics (HRV, sleep, resting HR) are of the "
        "night that ended that morning; stress and body_battery_low are of the whole day morning_date.",
        "morning_date",
        "days by morning_date = date; activities of the day before by night_of = date.",
        (
            _c("morning_date", "TEXT", None, "The morning the readings belong to.", DEVICE),
            _c("night_of", "TEXT", None, "The evening the night began: morning_date − 1 day.", TRAEN),
            *_calendar("morning_date"),
            _c("overnight_hrv_ms", "REAL", "ms", "Overnight heart-rate variability.", DEVICE),
            _c("hrv_7day_avg_ms", "REAL", "ms", "Garmin's 7-day HRV average.", GARMIN),
            _c("resting_hr_bpm", "REAL", "bpm", "Resting heart rate.", DEVICE),
            _c("sleep_duration_min", "REAL", "min", "Sleep time.", DEVICE),
            _c("sleep_efficiency_ratio", "REAL", None, "Time asleep over time in bed, 0-1.", GARMIN),
            _c("sleep_start_local", "TEXT", None, "When the watch found the night's sleep began, on the athlete's "
               "clock, YYYY-MM-DD HH:MM: the end less sleep_duration_min / sleep_efficiency_ratio.", DEVICE),
            _c("sleep_end_local", "TEXT", None, "When the night's sleep ended, on the athlete's clock, "
               "YYYY-MM-DD HH:MM.", DEVICE),
            _c("sleep_score", "REAL", None, "Garmin's sleep score, 0-100.", GARMIN),
            _c("stress_score", "REAL", None, "Garmin's all-day stress, 0-100; NULL on today, the day so far.",
               GARMIN),
            _c("body_battery_high", "REAL", None, "Garmin's Body Battery on waking, 0-100.", GARMIN),
            _c("body_battery_low", "REAL", None, "Garmin's lowest Body Battery of the day, 0-100; NULL on "
               "today, the day so far.", GARMIN),
            _c("weight_kg", "REAL", "kg", "Weigh-in.", DEVICE),
            _c("endurance_score", "REAL", None, "Garmin's endurance score.", GARMIN),
            _c("missing", "TEXT", None, "The columns with no reading, each with why (column:reason, "
               "comma-separated).", TRAEN,
               "missing_device_not_worn, missing_worn_no_signal, missing_vendor_gap, not_available_in_source, "
               "unknown_missing_reason, day_in_progress"),
        ),
    ),
    Table(
        "fitness", "table",
        "One row per day from the first activity to today: the day's load and the fitness model after it, "
        "for all sports and per sport (the curve training_load reads). ctl, atl and tsb are NULL in a "
        "curve's first 7 days.",
        "date",
        "days by date.",
        (
            _c("date", "TEXT", None, "The day.", TRAEN),
            _c("iso_week", "TEXT", None, "ISO week of date.", TRAEN),
            _c("week_start", "TEXT", None, "Monday of that ISO week.", TRAEN),
            *_load_state("", "all sports"),
            *(column for sport in SPORTS for column in _load_state(sport, f"{sport} only")),
        ),
    ),
    Table(
        "planned_sessions", "table",
        "One row per session in the athlete's plan, past and future.",
        "session_id",
        "activities by session_id = activities.planned_session_id; days by date.",
        (
            _c("session_id", "TEXT", None, "The session's id (s_…): what plan_session takes.", ATHLETE),
            _c("date", "TEXT", None, "Day it is planned for.", ATHLETE),
            *_calendar("date"),
            _c("sport", "TEXT", None, "Sport.", ATHLETE, _SPORTS),
            _c("title", "TEXT", None, f"Title, first {TITLE_CHARS} characters.", ATHLETE),
            _c("intent", "TEXT", None, "Its workout type (easy, long, threshold, vo2max, endurance, "
               "sweet_spot …).", ATHLETE),
            _c("intensity", "TEXT", None, "Its effective intensity, the stricter of the type's and the "
               "structure's.", TRAEN, "hard, quality, easy"),
            _c("planned_min", "REAL", "min", "Planned duration.", TRAEN),
            _c("status", "TEXT", None, "done: an activity completed it; missed: its day passed without one; "
               "planned: today or later.", TRAEN, "done, missed, planned"),
        ),
    ),
    Table(
        "thresholds", "table",
        "One row per threshold anchor and period it stood at one value and status, as the selection "
        f"pipeline stated it (what thresholds states) on each month start over the last {THRESHOLD_MONTHS} months "
        "and today. A period starts on its evidence_date when that falls between two samples, else on the sample "
        "that first saw it.",
        "sport, anchor, valid_from",
        "activities by sport and date BETWEEN valid_from AND coalesce(valid_to, date).",
        (
            _c("sport", "TEXT", None, "Sport.", TRAEN, "bike, run, swim"),
            _c("anchor", "TEXT", None, "The anchor (ftp, lthr_bike, threshold_pace, lthr_run, css, "
               "critical_power, hr_max_run …).", TRAEN),
            _c("value", "REAL", None, "The value, in unit.", TRAEN),
            _c("unit", "TEXT", None, "The value's unit (W, bpm, m/s …); a pace anchor is a speed.", TRAEN),
            _c("display", "TEXT", None, "The value as the athlete reads it (a pace as m:ss /km).", TRAEN),
            _c("status", "TEXT", None, "current: zones and targets are built from it; stale: the best evidence "
               "on record is past its band, nothing prescribes from it; provisional: shown for reference, sets "
               "nothing.", TRAEN, "current, stale, provisional"),
            _c("source", "TEXT", None, "What the evidence was.", TRAEN,
               "protocol_test, lab_test, race_derived, workout_derived, submax_model, vendor_estimate, "
               "manual_entry"),
            _c("evidence_date", "TEXT", None, "Day of the evidence.", TRAEN),
            _c("valid_from", "TEXT", None, "First day of the period.", TRAEN),
            _c("valid_to", "TEXT", None, "Last day of the period; NULL while it stands.", TRAEN),
        ),
    ),
    Table(
        "estimates", "table",
        "One row per AI agent's estimate and point: what the agent, given the data as it stood that day, thought the "
        "athlete could hold (curve) and where the five zones part (zone). Not tests; they set nothing. The agents of "
        "one week read the same data, so take their median.",
        "date, sport, source, point",
        "thresholds by sport and date BETWEEN valid_from AND coalesce(valid_to, date); days by date.",
        (
            _c("date", "TEXT", None, "Day the estimate speaks for.", AI),
            _c("sport", "TEXT", None, "Sport.", AI, ", ".join(POINTS)),
            _c("source", "TEXT", None, "The agent (opus-1, opus-2 …).", AI),
            _c("kind", "TEXT", None, "curve: held for the point's duration or distance, all out; zone: a limit "
               "between two zones.", AI, "curve, zone"),
            _c("point", "TEXT", None, "; ".join(
                [f"{sport}: {', '.join(points)}" for sport, points in POINTS.items()]
                + [f"zone limits: {', '.join(ZONE_LIMITS)}"]) + ".", AI),
            _c("value", "REAL", None, "The estimate, in unit; a pace is lower when faster.", AI),
            _c("unit", "TEXT", None, "The value's unit.", AI, ", ".join(UNITS.values())),
            _c("evidence", "TEXT", None, "The agent's own words on the sessions that counted most, the same on each of "
               "its rows of a day and sport: read it with DISTINCT.", AI),
        ),
    ),
    Table(
        "peak_efforts", "table",
        "One row per best effort inside one activity: a ride's best average power over 5 s, 30 s, 1, 3, 5, "
        "12, 20 and 60 min; a run's fastest time over 400 m, 800 m, 1 km, 1 mile, 3, 5 and 10 km. A stop "
        "counts as time: 0 W, no distance. Efforts of a recording with a sensor artefact or flagged by the "
        "athlete, of a run whose speed spiked, and faster than the world record are left out.",
        "activity_key, kind, duration_s, distance_m",
        "activities by activity_key.",
        (
            _c("activity_key", "TEXT", None, "The activity.", DEVICE),
            _c("date", "TEXT", None, "Day of the effort.", DEVICE),
            _c("sport", "TEXT", None, "Sport.", TRAEN, "bike, run"),
            _c("kind", "TEXT", None, "power (a ride's) or pace (a run's).", TRAEN, "power, pace"),
            _c("duration_s", "INTEGER", "s", "Window of a power effort; NULL for pace.", TRAEN),
            _c("distance_m", "REAL", "m", "Distance of a pace effort; NULL for power.", TRAEN),
            _c("power_w", "REAL", "W", "Best average power over duration_s.", TRAEN),
            _c("time_s", "REAL", "s", "Fastest time over distance_m.", TRAEN),
        ),
    ),
    Table(
        "shoes", "table",
        "One row per running shoe the athlete keeps in traen, retired ones included.",
        "shoe_id",
        "activities by shoe_id.",
        (
            _c("shoe_id", "TEXT", None, "The shoe.", TRAEN),
            _c("name", "TEXT", None, "The athlete's name for it.", ATHLETE),
            _c("shoe_type", "TEXT", None, "The athlete's kind for it.", ATHLETE,
               "race, track_spikes, tempo, daily, max_cushion, trail, other"),
            _c("counts_from", "TEXT", None, "The first day a run adds to distance_km.", ATHLETE),
            _c("retired_on", "TEXT", None, "The day the athlete retired it; NULL while in use.", ATHLETE),
            _c("starting_km", "REAL", "km", "Its distance before traen counted it.", ATHLETE),
            _c("distance_km", "REAL", "km", "starting_km plus the recorded distance of every run on it from "
               "counts_from (what Profile shows).", TRAEN),
            _c("runs", "INTEGER", None, "Runs on it from counts_from.", TRAEN),
        ),
    ),
    Table(
        "strength_sets", "table",
        "One row per strength set the athlete logged, skipped sets included; a session's sets not logged have "
        "no row.",
        "activity_key, block_index, item_index, set_index",
        "activities by activity_key; its planned_sessions row through activities.planned_session_id (intent "
        "rehab or mobility is rehab).",
        (
            _c("activity_key", "TEXT", None, "The activity.", ATHLETE),
            _c("date", "TEXT", None, "The activity's day.", TRAEN),
            _c("block_index", "INTEGER", None, "Block in the planned session, from 0.", ATHLETE),
            _c("item_index", "INTEGER", None, "Exercise within the block, from 0.", ATHLETE),
            _c("set_index", "INTEGER", None, "Set of the exercise, from 1.", ATHLETE),
            _c("exercise", "TEXT", None, f"The exercise's name, first {TITLE_CHARS} characters.", ATHLETE),
            _c("exercise_id", "TEXT", None, "The exercise's stable id across sessions (program: or "
               "prescription:); NULL when it has none, then only exercise names it.", ATHLETE),
            _BODY_PART,
            _MOVEMENT,
            _c("warm_up", "INTEGER", None, "1 for a set of an exercise named a warm-up.", TRAEN, _BINARY),
            _c("status", "TEXT", None, "How the athlete logged the set.", ATHLETE, "as_prescribed, done, skipped"),
            _c("outcome", "TEXT", None, "The set against its planned set: on_target, under, over, adjusted "
               "(one up, one down), skipped, or extra (not in the plan); NULL when the activity completed no "
               "planned strength session.", TRAEN,
               "on_target, under, over, adjusted, skipped, extra"),
            _c("mode", "TEXT", None, "Whether the set counts reps or time.", ATHLETE, "reps, time"),
            _c("side", "TEXT", None, "each_side: reps are per side; alternating: reps are both sides "
               "together.", ATHLETE, "bilateral, each_side, alternating"),
            _c("reps", "INTEGER", None, "Reps done; NULL when skipped, or logged as prescribed against a range.",
               ATHLETE),
            _c("time_s", "REAL", "s", "Seconds done on a time set.", ATHLETE),
            _c("load", "REAL", None, "Load for one rep in load_unit; with load_semantics assistance it is help, "
               "so more is easier.", ATHLETE),
            _c("load_unit", "TEXT", None, "The load's unit.", ATHLETE, "kg, lb, bodyweight, assisted"),
            _c("load_semantics", "TEXT", None, "What load means.", ATHLETE,
               "external, added_to_bodyweight, bodyweight, assistance"),
            _c("from_plan", "INTEGER", None, "1 when a value here is its planned set's (a range stays NULL): reps, "
               "time_s and load of a set logged as prescribed, or the load of a done set that left it empty, which "
               "means the planned load; 0 when all are the athlete's own.",
               TRAEN, _BINARY),
            _c("effort", "REAL", None, "The athlete's effort for the set on effort_scale.", ATHLETE),
            _c("effort_scale", "TEXT", None, "rpe (0-10) or rir (reps in reserve; 5 may mean 5 or more).", ATHLETE,
               "rpe, rir"),
            _c("reps_left", "REAL", None, "Reps left in reserve after the set: effort's, else the middle of the "
               "planned effort for a set that went as planned.", TRAEN),
            _c("reps_left_from", "TEXT", None, "stated: the athlete said it; planned: the plan asked for it and "
               "nobody observed it.", TRAEN, "stated, planned"),
            _c("target_reps_min", "INTEGER", None, "Planned reps, low end.", ATHLETE),
            _c("target_reps_max", "INTEGER", None, "Planned reps, high end.", ATHLETE),
            _c("target_time_s", "REAL", "s", "Planned seconds.", ATHLETE),
            _c("target_load_min", "REAL", None, "Planned load in load_unit, low end.", ATHLETE),
            _c("target_load_max", "REAL", None, "Planned load in load_unit, high end.", ATHLETE),
        ),
    ),
    Table(
        "strength_exercises", "table",
        "One row per exercise the athlete has done, warm-ups left out, the latest first, on every strength log on "
        "record. One logged both with and without its id is two rows.",
        "exercise_id (exercise where it is NULL)",
        "strength_sets by exercise_id.",
        (
            _c("exercise_id", "TEXT", None, "The exercise's stable id; NULL when only its name tells it apart.",
               ATHLETE),
            _c("exercise", "TEXT", None, f"Its latest name, first {TITLE_CHARS} characters.", ATHLETE),
            _BODY_PART,
            _MOVEMENT,
            _c("sessions", "INTEGER", None, "Sessions with a set of it done.", TRAEN),
            _c("sets", "INTEGER", None, "Sets done.", TRAEN),
            _c("first_date", "TEXT", None, "Day first done.", TRAEN),
            _c("last_date", "TEXT", None, "Day last done.", TRAEN),
            _c("load_unit", "TEXT", None, "Unit of every load here, the one last used; NULL when never done against "
               "an outside weight (weight added to the body is not covered).",
               TRAEN, "kg, lb"),
            _c("best_load", "REAL", None, "Heaviest load done, a max typed in the app included.", ATHLETE),
            _c("best_reps", "INTEGER", None, "Most reps at best_load.", ATHLETE),
            _c("best_date", "TEXT", None, "Day of that set.", ATHLETE),
            _c("est_1rm", "REAL", None, "Estimated one rep max today, from sets of up to "
               f"{MOST_REPS} reps to failure whose reps left are known. Before a test it can read high for an "
               "endurance athlete. NULL without such a set in a year, and for any exercise but a two-sided squat, "
               "hinge, push, pull or knee lift on a bar, a machine or dumbbells.", TRAEN),
            _c("est_1rm_low", "REAL", None, "Low end of its 80 % range, wider with every week without such a set.",
               TRAEN),
            _c("est_1rm_high", "REAL", None, "High end of that range.", TRAEN),
            _c("est_3rm", "REAL", None, "Estimated three rep max today.", TRAEN),
            _c("est_3rm_low", "REAL", None, "Low end of its 80 % range.", TRAEN),
            _c("est_3rm_high", "REAL", None, "High end of that range.", TRAEN),
            _c("est_from", "TEXT", None, "What the latest set behind the estimate rests on. tested: a single lifted "
               "all out; stated: reps left by the athlete's word; planned: reps left as the plan asked, which nobody "
               "observed, so the estimate partly repeats the plan.", TRAEN, "tested, stated, planned"),
            _c("est_last_date", "TEXT", None, "Day of that set.", TRAEN),
            _c("tested_1rm", "REAL", None, "Last single lifted all out: logged with 0 reps in reserve, or with a "
               "slightly heavier one missed that day, or typed in the app as a one rep max.", ATHLETE),
            _c("tested_date", "TEXT", None, "Its day.", ATHLETE),
            _c("testable", "INTEGER", None, "1 when a one rep max test fits the lift.", TRAEN, _BINARY),
        ),
    ),
    Table(
        "weekly_by_sport", "view",
        "One row per ISO week and sport, from the first activity's week to this week, 0 where the week "
        "had no session of the sport.",
        "week_start, sport",
        "days by week_start.",
        (
            _c("week_start", "TEXT", None, "Monday of the week.", TRAEN),
            _c("iso_week", "TEXT", None, "ISO week.", TRAEN),
            _c("sport", "TEXT", None, "Sport.", TRAEN, _SPORTS),
            _c("sessions", "INTEGER", None, "Activities.", TRAEN),
            _c("duration_min", "INTEGER", "min", "Sum of duration_min.", TRAEN),
            _c("distance_km", "REAL", "km", "Sum of distance_km.", TRAEN),
            _c("load", "REAL", None, "Sum of load.", TRAEN),
            _c("longest_min", "INTEGER", "min", "Longest session's duration_min.", TRAEN),
        ),
    ),
    Table(
        "data_dictionary", "table",
        "One row per column of every table, a row per table (column_name *) with its grain, key and joins, "
        "and the rules of table * that hold everywhere.",
        "table_name, column_name",
        "None.",
        (
            _c("table_name", "TEXT", None, "The table, or * for a rule of every table.", TRAEN),
            _c("column_name", "TEXT", None, "The column, * for the table itself, or the rule's name.", TRAEN),
            _c("type", "TEXT", None, "SQLite type.", TRAEN, "INTEGER, REAL, TEXT"),
            _c("unit", "TEXT", None, "Unit, which also ends the column's name.", TRAEN),
            _c("meaning", "TEXT", None, "What it is.", TRAEN),
            _c("measured_by", "TEXT", None, "Who measured it.", TRAEN, ", ".join(MEASURED_BY)),
            _c("allowed_values", "TEXT", None, "The values it may hold, for a closed vocabulary.", TRAEN),
        ),
    ),
)

#: The name ending each unit's columns carry (the "units" rule below, held by ``query-dictionary``):
#: a column with a unit ends in its suffix, so a query reads the unit off the name.
UNIT_SUFFIXES: dict[str, str] = {
    "min": "_min", "s": "_s", "ms": "_ms", "km": "_km", "m": "_m", "bpm": "_bpm", "W": "_w", "kg": "_kg",
    "%": "_pct", "°C": "_c", "s/km": "_s_per_km", "s/100m": "_s_per_100m", "1/min": "_per_min",
}

#: The rules of every table, and the recipes for the usual traps: the rows of table ``*``.
RULES: tuple[tuple[str, str], ...] = (
    ("dates", "Every date is a day on the athlete's own calendar, YYYY-MM-DD; weeks are ISO weeks from "
              "Monday. SQLite's date('now') is UTC: use days.is_today."),
    ("nulls", "NULL is not measured or not derived, never 0: count(column) counts measured rows, and avg() "
              "skips NULL."),
    ("units", "A unit ends its column's name: "
              + ", ".join(f"{suffix} ({unit})" for unit, suffix in UNIT_SUFFIXES.items()) + "."),
    ("weighted_pace", "A pace over several sessions or laps is total time over total distance: runs "
                      "sum(pace_s_per_km * distance_km) / sum(distance_km) over the rows with a pace; swims "
                      "sum(pace_s_per_100m * distance_km) / sum(distance_km) over the rows with a pace, though rows on "
                      "different clocks (pool recording, report, timer) are not one swum pace; laps sum(duration_s) / "
                      "sum(distance_m) * 1000. avg(pace_s_per_km) weights a short lap like a long one."),
    ("one_zone_basis", "zones holds a ride's hr and power zones as separate rows: sum time_min over one basis "
                       "(basis = 'hr', or is_primary = 1), never over both."),
    ("functions", "median(x) and stdev(x) (sample standard deviation) are added, as aggregates and window "
                  f"functions, each over at most {MAX_AGGREGATE_VALUES:,} values."),
)


def table(name: str) -> Table:
    """The table ``name`` (a ``KeyError`` for one the snapshot has not)."""
    return _BY_NAME[name]


_BY_NAME: dict[str, Table] = {t.name: t for t in TABLES}

#: Every table and view the snapshot holds, which a query may read.
TABLE_NAMES: frozenset[str] = frozenset(_BY_NAME)


def column_names(name: str) -> list[str]:
    """The columns of table ``name``, in order."""
    return [c.name for c in _BY_NAME[name].columns]


def dictionary_rows() -> list[tuple]:
    """The ``data_dictionary`` table's rows, in its column order."""
    rows: list[tuple] = []
    for t in TABLES:
        meaning = f"{t.kind.capitalize()}. {t.grain} Key: {t.key}. Joins: {t.joins}"
        rows.append((t.name, "*", None, None, meaning, None, None))
        rows.extend((t.name, c.name, c.type, c.unit, c.meaning, c.measured_by, c.allowed) for c in t.columns)
    rows.extend(("*", name, None, None, rule, None, None) for name, rule in RULES)
    return rows
