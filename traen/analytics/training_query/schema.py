"""The snapshot's SQLite tables, view and indexes, as DDL.

Written out rather than generated from ``dictionary.TABLES`` (only the sports are ``dictionary.SPORTS``,
``SportType``'s), so the dictionary is checked against something: the harness's ``query-dictionary``
runs ``DDL`` in an empty in-memory database and holds every table's and view's columns (and a table
column's type) equal to the dictionary's, both ways.
The builder inserts by these column lists (``snapshot``), so a row that names a column not here, or
leaves one out, fails the build.

``weekly_by_sport`` is a view over ``days`` and ``activities``: its weeks come from ``days``, so a
week with no session of a sport is a row of zeros rather than a missing row.

``days.illness_id`` is dropped from a snapshot built without the plan store (``snapshot``'s
``illness`` rule), ``estimates.evidence`` from the advisors' export: no view or index names either, so a
drop never touches another object.
"""

from __future__ import annotations

from traen.analytics.training_query.dictionary import SPORTS

_LOAD = ", ".join(
    f"{prefix}{measure} REAL"
    for prefix in ("", *(f"{sport}_" for sport in SPORTS))
    for measure in ("load", "ctl", "atl", "tsb")
)

DDL = f"""
CREATE TABLE days (
    date TEXT, weekday TEXT, iso_week TEXT, week_start TEXT, is_today INTEGER, is_future INTEGER,
    illness_id TEXT
);
CREATE TABLE activities (
    activity_key TEXT, date TEXT, start_local TEXT, end_local TEXT, weekday TEXT, iso_week TEXT,
    week_start TEXT, sport TEXT, sub_sport TEXT, indoor INTEGER, source TEXT, device TEXT, title TEXT,
    duration_min INTEGER, moving_min REAL, distance_km REAL, load REAL, load_basis TEXT, hr_load REAL,
    intensity_ratio REAL, data_tier TEXT, avg_hr_bpm INTEGER, max_hr_bpm INTEGER, hr_source TEXT,
    hr_measured_min REAL,
    avg_power_w INTEGER, normalized_power_w INTEGER, max_power_w INTEGER, pace_s_per_km REAL,
    pace_s_per_100m REAL, avg_cadence_per_min REAL, elevation_gain_m REAL, decoupling_pct REAL,
    decoupling_basis TEXT, efficiency_factor REAL, ef_basis TEXT, rpe REAL, rpe_source TEXT,
    feel INTEGER, effort_label TEXT, fresh INTEGER, reserve_min INTEGER,
    planned_session_id TEXT, has_notes INTEGER, flags TEXT, aerobic_te REAL, anaerobic_te REAL,
    temperature_c REAL, shoe_id TEXT, shoe_source TEXT
);
CREATE TABLE laps (
    activity_key TEXT, lap INTEGER, kind TEXT, trigger TEXT, start_offset_s INTEGER,
    duration_s INTEGER, distance_m REAL, pace_s_per_km REAL, avg_hr_bpm INTEGER, max_hr_bpm INTEGER,
    avg_power_w INTEGER, max_power_w INTEGER, normalized_power_w INTEGER,
    avg_cadence_per_min INTEGER, elevation_gain_m REAL, elevation_loss_m REAL, dominant_zone TEXT
);
CREATE TABLE swim_lengths (
    activity_key TEXT, length INTEGER, idle INTEGER, start_offset_s INTEGER, duration_s INTEGER,
    distance_m REAL, stroke_count INTEGER, stroke TEXT
);
CREATE TABLE zones (
    activity_key TEXT, date TEXT, sport TEXT, basis TEXT, is_primary INTEGER, zone TEXT, time_min REAL
);
CREATE TABLE wellness (
    morning_date TEXT, night_of TEXT, weekday TEXT, iso_week TEXT, week_start TEXT,
    overnight_hrv_ms REAL, hrv_7day_avg_ms REAL, resting_hr_bpm REAL, sleep_duration_min REAL,
    sleep_efficiency_ratio REAL, sleep_start_local TEXT, sleep_end_local TEXT, sleep_score REAL,
    stress_score REAL, body_battery_high REAL, body_battery_low REAL, weight_kg REAL, endurance_score REAL,
    missing TEXT
);
CREATE TABLE fitness (date TEXT, iso_week TEXT, week_start TEXT, {_LOAD});
CREATE TABLE planned_sessions (
    session_id TEXT, date TEXT, weekday TEXT, iso_week TEXT, week_start TEXT, sport TEXT,
    title TEXT, intent TEXT, intensity TEXT, planned_min REAL, status TEXT
);
CREATE TABLE thresholds (
    sport TEXT, anchor TEXT, value REAL, unit TEXT, display TEXT, status TEXT, source TEXT,
    evidence_date TEXT, valid_from TEXT, valid_to TEXT
);
CREATE TABLE estimates (
    date TEXT, sport TEXT, source TEXT, kind TEXT, point TEXT, value REAL, unit TEXT, evidence TEXT
);
CREATE TABLE peak_efforts (
    activity_key TEXT, date TEXT, sport TEXT, kind TEXT, duration_s INTEGER, distance_m REAL,
    power_w REAL, time_s REAL
);
CREATE TABLE shoes (
    shoe_id TEXT, name TEXT, shoe_type TEXT, counts_from TEXT, retired_on TEXT, starting_km REAL,
    distance_km REAL, runs INTEGER
);
CREATE TABLE strength_sets (
    activity_key TEXT, date TEXT, block_index INTEGER, item_index INTEGER, set_index INTEGER, exercise TEXT,
    exercise_id TEXT, body_part TEXT, movement TEXT, warm_up INTEGER, status TEXT, outcome TEXT, mode TEXT,
    side TEXT, reps INTEGER, time_s REAL, load REAL, load_unit TEXT, load_semantics TEXT, from_plan INTEGER,
    effort REAL, effort_scale TEXT, reps_left REAL, reps_left_from TEXT,
    target_reps_min INTEGER, target_reps_max INTEGER, target_time_s REAL, target_load_min REAL,
    target_load_max REAL
);
CREATE TABLE strength_exercises (
    exercise_id TEXT, exercise TEXT, body_part TEXT, movement TEXT, sessions INTEGER, sets INTEGER,
    first_date TEXT, last_date TEXT, load_unit TEXT, best_load REAL, best_reps INTEGER, best_date TEXT,
    est_1rm REAL, est_1rm_low REAL, est_1rm_high REAL, est_3rm REAL, est_3rm_low REAL, est_3rm_high REAL,
    est_from TEXT, est_last_date TEXT, tested_1rm REAL, tested_date TEXT, testable INTEGER
);
CREATE TABLE data_dictionary (
    table_name TEXT, column_name TEXT, type TEXT, unit TEXT, meaning TEXT, measured_by TEXT,
    allowed_values TEXT
);
CREATE VIEW weekly_by_sport AS
WITH weeks AS (SELECT DISTINCT week_start, iso_week FROM days WHERE is_future = 0),
     sports (sport) AS (VALUES {", ".join(f"('{sport}')" for sport in SPORTS)})
SELECT w.week_start AS week_start,
       w.iso_week AS iso_week,
       s.sport AS sport,
       count(a.activity_key) AS sessions,
       coalesce(sum(a.duration_min), 0) AS duration_min,
       round(coalesce(sum(a.distance_km), 0), 2) AS distance_km,
       round(coalesce(sum(a.load), 0), 1) AS load,
       coalesce(max(a.duration_min), 0) AS longest_min
  FROM weeks w
 CROSS JOIN sports s
  LEFT JOIN activities a ON a.week_start = w.week_start AND a.sport = s.sport
 GROUP BY w.week_start, w.iso_week, s.sport;
CREATE INDEX ix_days_date ON days (date);
CREATE INDEX ix_days_week ON days (week_start);
CREATE INDEX ix_activities_key ON activities (activity_key);
CREATE INDEX ix_activities_date ON activities (date);
CREATE INDEX ix_activities_week ON activities (week_start, sport);
CREATE INDEX ix_laps_key ON laps (activity_key, lap);
CREATE INDEX ix_lengths_key ON swim_lengths (activity_key, length);
CREATE INDEX ix_zones_key ON zones (activity_key);
CREATE INDEX ix_wellness_date ON wellness (morning_date);
CREATE INDEX ix_fitness_date ON fitness (date);
CREATE INDEX ix_planned_date ON planned_sessions (date);
CREATE INDEX ix_estimates_date ON estimates (date);
CREATE INDEX ix_peaks_key ON peak_efforts (activity_key);
CREATE INDEX ix_strength_key ON strength_sets (activity_key);
"""
