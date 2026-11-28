"""The speed benchmark's athlete: one invented triathlete with production's shape, seeded into a
local database of its own, so ``scripts/perf/tool_bench.py`` times the real tools against years
of history (the code-quality project's speed piece, WORKLOG D179).

Production's athlete has a decade behind it: an imported pre-device log, then years of watch
recordings with streams, laps and peaks, a plan written week by week and matched to them, the
body's daily readings, a sync every eight hours. A small fixture hides what a tool costs on that
(a scan over 3 000 activities, a pool of streams to decode), so this one is built at that size,
through the app's own write paths wherever one exists:

- **the screens' athlete** first (``tests/traen/e2e/gallery_seed.py``'s parts, minus its twelve
  weeks of hand logs): the season, the declared facts, the thresholds, the board week with its
  done recordings, the shoes, the open check-in, the plan items and a suggestion;
- **thresholds that moved**: FTP, threshold pace and CSS candidates 400 and 90 days back;
- **the imported years** (``IMPORT_YEARS`` of them before the device years): five sessions a week through the
  manual write path as ``traen import-activities`` writes them (``source="import"``);
- **the device years** (``DEVICE_FIRST`` to the week before the board): about six sessions a
  week, runs and rides as FIT files the tests' encoder writes and the real transform reads
  (``SyncService.transform_one``: streams, laps, peaks, zones, intent, load, the match to a
  plan session), swims and strength as the device's summary rows; a run threshold test every
  eight weeks;
- **the plan behind them**: the last ``PLANNED_WEEKS`` weeks written through ``put_sessions``
  (the tests' seed path, ``tests/traen/plan_seed.py``) before their recordings are transformed,
  so each recording is matched as a sync matches it;
- **the body's readings**: every metric, daily, across the device years (a few days not worn),
  and a sync run every eight hours for the last year.

Every value is invented; nothing here is an athlete's. The seed day is the board's "today": the
benchmark reads it back (:func:`seed_day`) and holds its clock there.

Run (about 25 minutes; the database must be a local one whose name says ``bench``, made with
``traen coach upgrade``):
  DATABASE_URL=postgresql+psycopg://traen:traen@localhost:5432/traen_bench APP_DATABASE_URL=... \\
    TZ=Europe/Copenhagen python scripts/perf/bench_athlete.py [--device-weeks N] [--import-years N]
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import random
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))  # the checkout: `scripts` and `tests` are packages

#: The benchmark athlete's subject (never a real address: ``.invalid`` is reserved).
EMAIL = "bench-athlete@traen.invalid"
ZONE = "Europe/Copenhagen"
#: The device years start here, at most (``--device-weeks`` counts back from the board instead).
DEVICE_FIRST = dt.date(2020, 1, 6)
#: The imported log's years before the device years.
IMPORT_YEARS = 4
#: The weeks before the board's that carry a plan, matched to their recordings.
PLANNED_WEEKS = 26
#: A run threshold test every this many weeks, on a planned week's Tuesday.
TEST_EVERY_WEEKS = 8
#: The body's metrics a sync stores daily.
BODY_DAYS_SYNC_RUNS = 365


def require_local_bench_database(*, throwaway: bool = False) -> str:
    """The database a run writes, refused unless it is a local one whose name holds ``bench``.

    Read from the settings every session is opened with (the environment, then ``.env``), not
    from the environment alone: a ``.env`` naming another database would otherwise take the
    writes. ``database_url`` and, when set, ``app_database_url`` must name that one database.
    ``throwaway`` (``tool_bench.py --write``) also asks for a copy whose name ends ``_write``:
    the write changes the athlete, and the seeded database is what every ``--compare`` reads.
    """
    from sqlalchemy.engine import make_url

    from traen.config import get_settings

    settings = get_settings()
    urls = [make_url(url) for url in (settings.database_url, settings.app_database_url) if url]
    name = urls[0].database or ""
    if any(url.host not in ("localhost", "127.0.0.1") or url.database != name for url in urls) or "bench" not in name:
        raise SystemExit("the benchmark runs only on a local database whose name holds 'bench', named by both "
                         "DATABASE_URL and APP_DATABASE_URL (when set; the environment, then .env)")
    if throwaway and not name.endswith("_write"):
        raise SystemExit(f"--write changes the athlete: run it on a copy (createdb -T {name} {name}_write)")
    return name


# ── FIT files ────────────────────────────────────────────────────────────────


def _fit_header(t0: dt.datetime, *, power_meter: bool, indoor: bool) -> list:
    from tests.traen.transformers import fit_encoder as sim

    if indoor:  # a trainer app's file: its own creator record only
        return [("file_id", {"type": sim.FILE_ACTIVITY, "manufacturer": sim.MANUFACTURER["zwift"], "product": 0,
                             "time_created": t0}),
                ("device_info", {"timestamp": t0, "device_index": sim.DEVICE_INDEX_CREATOR, "device_type": 0,
                                 "manufacturer": sim.MANUFACTURER["zwift"], "product": 0,
                                 "source_type": sim.SOURCE_TYPE["ant"]})]
    messages = [("file_id", {"type": sim.FILE_ACTIVITY, "manufacturer": sim.MANUFACTURER["garmin"], "product": 4315,
                             "time_created": t0}),
                ("device_info", {"timestamp": t0, "device_index": sim.DEVICE_INDEX_CREATOR,
                                 "manufacturer": sim.MANUFACTURER["garmin"], "product": 4315,
                                 "source_type": sim.SOURCE_TYPE["local"]}),
                ("device_info", {"timestamp": t0, "device_index": 2,
                                 "device_type": sim.ANTPLUS_DEVICE_TYPE["heart_rate"],
                                 "manufacturer": sim.MANUFACTURER["garmin"], "product": 2,
                                 "source_type": sim.SOURCE_TYPE["antplus"]})]
    if power_meter:
        messages.append(("device_info", {"timestamp": t0, "device_index": 1,
                                         "device_type": sim.ANTPLUS_DEVICE_TYPE["bike_power"],
                                         "manufacturer": sim.MANUFACTURER["garmin"], "product": 1,
                                         "source_type": sim.SOURCE_TYPE["antplus"]}))
    return messages


def _encode(t0: dt.datetime, sport: str, sub_sport: str, steps: list[tuple[int, float, float]], *,
            rng: random.Random, every_s: int, lap_every_m: float | None, power: bool, indoor: bool = False) -> tuple:
    """FIT bytes for a session of ``steps`` — (seconds, speed m/s, power W or 0) each — with heart
    rate that follows the effort, laps every ``lap_every_m`` metres or one per step, and records
    every ``every_s`` seconds (1 Hz, or a watch's smart recording). Returns (bytes, summary)."""
    from tests.traen.transformers import fit_encoder as sim

    messages = _fit_header(t0, power_meter=power and not indoor, indoor=indoor)
    hr = 100.0
    distance = 0.0
    t = 0
    lap_start_t, lap_start_d = 0, 0.0
    laps: list[tuple[int, int, float, list[float], list[float]]] = []
    lap_hr: list[float] = []
    lap_power: list[float] = []
    hrs: list[float] = []
    watts: list[float] = []
    altitude = 40.0
    for step_s, speed, step_power in steps:
        for _ in range(step_s):
            target = (95.0 + 20.0 * speed if not power else 92.0 + 0.27 * step_power) + 0.004 * t / 60.0 * 10
            hr += (target - hr) / 25.0
            beat = hr + rng.uniform(-1.5, 1.5)
            v = max(0.0, speed * (1 + rng.uniform(-0.03, 0.03)))
            w = max(0.0, step_power * (1 + rng.uniform(-0.08, 0.08))) if power else None
            distance += v
            altitude += math.sin(t / 240.0) * 0.05
            hrs.append(beat)
            lap_hr.append(beat)
            if w is not None:
                watts.append(w)
                lap_power.append(w)
            if t % every_s == 0:
                record = {"timestamp": t0 + dt.timedelta(seconds=t), "heart_rate": round(beat),
                          "cadence": 88 if power else 84, "distance": round(distance, 2)}
                if not indoor:
                    record["enhanced_speed"] = round(v, 3)
                    record["enhanced_altitude"] = round(altitude, 1)
                else:
                    record["enhanced_speed"] = round(v, 3)
                if w is not None:
                    record["power"] = round(w)
                messages.append(("record", record))
            t += 1
            if lap_every_m is not None and distance - lap_start_d >= lap_every_m:
                laps.append((lap_start_t, t - lap_start_t, distance - lap_start_d, lap_hr, lap_power))
                lap_start_t, lap_start_d, lap_hr, lap_power = t, distance, [], []
        if lap_every_m is None:
            laps.append((lap_start_t, t - lap_start_t, distance - lap_start_d, lap_hr, lap_power))
            lap_start_t, lap_start_d, lap_hr, lap_power = t, distance, [], []
    if t > lap_start_t:
        laps.append((lap_start_t, t - lap_start_t, distance - lap_start_d, lap_hr, lap_power))
    trigger = sim.LAP_TRIGGER["distance"] if lap_every_m is not None else sim.LAP_TRIGGER["manual"]
    for index, (start, seconds, metres, lap_hrs, lap_watts) in enumerate(laps):
        lap = {"timestamp": t0 + dt.timedelta(seconds=start + seconds), "start_time": t0 + dt.timedelta(seconds=start),
               "total_timer_time": float(seconds), "total_elapsed_time": float(seconds),
               "total_distance": round(metres, 2), "message_index": index, "lap_trigger": trigger,
               "avg_heart_rate": round(sum(lap_hrs) / len(lap_hrs)) if lap_hrs else None,
               "max_heart_rate": round(max(lap_hrs)) if lap_hrs else None}
        if lap_watts:
            lap["avg_power"] = round(sum(lap_watts) / len(lap_watts))
        messages.append(("lap", lap))
    avg_hr = sum(hrs) / len(hrs)
    session = {"timestamp": t0 + dt.timedelta(seconds=t), "start_time": t0, "sport": sim.SPORT[sport],
               "sub_sport": sim.SUB_SPORT[sub_sport], "total_timer_time": float(t), "total_elapsed_time": float(t),
               "total_distance": round(distance, 2), "avg_heart_rate": round(avg_hr), "max_heart_rate": round(max(hrs)),
               "num_laps": len(laps)}
    if watts:
        session["avg_power"] = round(sum(watts) / len(watts))
    messages.append(("session", session))
    summary = {"duration": float(t), "distance": round(distance, 1), "averageHR": round(avg_hr, 1),
               "maxHR": float(round(max(hrs))), "averageSpeed": round(distance / t, 3)}
    if watts:
        mean = sum(watts) / len(watts)
        summary |= {"avgPower": round(mean, 1), "normPower": round(mean * 1.04, 1), "maxPower": round(max(watts), 1)}
    return sim.encode_fit(messages), summary


# ── the weekly rhythm ────────────────────────────────────────────────────────

#: A threshold pace of 4:30 /km (the gallery's), the easy pace and the FTP its recordings move at.
THRESHOLD_SPEED = 1000.0 / 270.0
FTP_W = 250.0


def _form(day: dt.date) -> float:
    """How fit the athlete is that day, as a factor on speed and power: a slow rise over the
    years, and a season's swell (best in late summer)."""
    years = (day - DEVICE_FIRST).days / 365.0
    return 0.9 + 0.012 * min(years, 6.0) + 0.03 * math.sin(2 * math.pi * (day.timetuple().tm_yday - 120) / 365)


def _run_steps(kind: str, day: dt.date, rng: random.Random) -> list[tuple[int, float, float]]:
    f = _form(day)
    easy, tempo, fast = THRESHOLD_SPEED * 0.78 * f, THRESHOLD_SPEED * 0.97 * f, THRESHOLD_SPEED * 1.06 * f
    if kind == "intervals":
        reps = rng.choice((5, 6))
        steps = [(900, easy, 0.0)]
        for _ in range(reps):
            steps += [(240, fast, 0.0), (120, easy * 0.85, 0.0)]
        return steps + [(600, easy, 0.0)]
    if kind == "tempo":
        return [(900, easy, 0.0), (1500 + 300 * rng.randint(0, 2), tempo, 0.0), (600, easy, 0.0)]
    if kind == "test":  # threshold_pace_20min: a full warm-up, 20 min as hard as held evenly
        return [(1200, easy, 0.0), (1200, THRESHOLD_SPEED * 1.0 * f, 0.0), (600, easy * 0.95, 0.0)]
    if kind == "long":
        return [(60 * rng.randint(75, 110), easy * 0.97, 0.0)]
    return [(60 * rng.randint(38, 55), easy, 0.0)]


def _ride_steps(kind: str, day: dt.date, rng: random.Random) -> list[tuple[int, float, float]]:
    f = _form(day)
    ftp = FTP_W * f

    def at(p: float) -> tuple[float, float]:
        return 6.0 + 4.5 * p, ftp * p

    if kind == "sweet_spot":
        steps = [(600, *at(0.6))]
        for n in range(3):
            steps.append((600, *at(0.95)))
            if n < 2:
                steps.append((300, *at(0.52)))
        return steps + [(600, *at(0.5))]
    if kind == "long":
        return [(60 * rng.randint(120, 210), *at(0.68))]
    return [(60 * rng.randint(60, 90), *at(0.65))]


def _week_plan(monday: dt.date, week_no: int, rng: random.Random, *, planned: bool) -> list[dict]:
    """A week's sessions: what was done each day, and (``planned``) what the plan said."""
    test_week = planned and week_no % TEST_EVERY_WEEKS == 0
    winter = monday.month in (11, 12, 1, 2, 3)
    unload = week_no % 4 == 3
    days = [
        (1, "run", "test" if test_week else ("intervals" if week_no % 2 else "tempo")),
        (2, "bike", "sweet_spot" if not unload else "easy"),
        (3, "swim", "technique"),
        (3, "run", "easy"),
        (4, "strength" if week_no % 2 else "swim", "strength" if week_no % 2 else "aerobic"),
        (5, "bike", "long" if not unload else "easy"),
        (6, "run", "long" if not unload else "easy"),
    ]
    out = []
    for offset, sport, kind in days:
        if rng.random() < 0.06:  # a session missed now and then
            continue
        out.append({"day": monday + dt.timedelta(days=offset), "sport": sport, "kind": kind,
                    "indoor": sport == "bike" and winter and kind != "long"})
    return out


def _planned_session(n: int, done: dict) -> dict:
    """The plan's session for a done one, built by the gallery's session builders."""
    from tests.traen.e2e import gallery_seed as g

    session_id = f"s_be{n:08x}"
    day, sport, kind = done["day"], done["sport"], done["kind"]
    if sport == "run":
        if kind == "test":
            return g.threshold_test(session_id, day)
        if kind in ("tempo", "intervals"):
            return g.tempo_run(session_id, day, minutes=55)
        if kind == "long":
            return g.easy_run(session_id, day, title="Long run")
        return g.easy_run(session_id, day)
    if sport == "bike":
        return g.long_ride(session_id, day) if kind == "long" else g.sweet_spot_ride(session_id, day)
    if sport == "swim":
        return g.technique_swim(session_id, day)
    return g.mobility(session_id, day, title="Strength and mobility")


# ── the parts ────────────────────────────────────────────────────────────────


def _screens_athlete(email: str) -> tuple:
    """The gallery's athlete (``seed_gallery_athlete`` with shoes, plan items and a suggestion)
    without its twelve weeks of hand logs, which the device years replace."""
    from tests.traen import session_analysis_fixtures as fx
    from tests.traen.e2e import gallery_seed as g
    from tests.traen.e2e import synthetic_athlete as synth
    from tests.traen.plan_seed import seed_macro
    from traen.coach.athlete import set_athlete_timezone
    from traen.db.context import use_athlete
    from traen.db.models import AnchorId, AnchorSport
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user, use_subject
    from traen.feedback import store
    from traen.timezone import athlete_today

    aid = provision_user(email, name="Bench Athlete")
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, ZONE)
    with use_athlete(aid):
        today = athlete_today()
    with use_subject(email):
        seed_macro(synth.macro_yaml(today), reason="bench seed: the season")
    g._seed_declared(aid, today)
    with use_athlete(aid), open_session() as s:
        for sport, anchor, value, unit in (
            (AnchorSport.CYCLING, AnchorId.FTP, g.FTP_W, "W"),
            (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, g.THRESHOLD_PACE_M_PER_S, "m/s"),
            (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, g.LTHR_RUN_BPM, "bpm"),
            (AnchorSport.SWIMMING, AnchorId.CSS, g.CSS_M_PER_S, "m/s"),
        ):
            fx.anchor_candidate(s, sport=sport, anchor_id=anchor, value=value, unit=unit, day=today)
        for back, lower in ((400, 2.0), (90, 1.0)):  # thresholds that moved
            before = today - dt.timedelta(days=back)
            fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=g.FTP_W - 15.0 * lower,
                                unit="W", day=before)
            fx.anchor_candidate(s, sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE,
                                value=g.THRESHOLD_PACE_M_PER_S - 0.15 * lower, unit="m/s", day=before)
            fx.anchor_candidate(s, sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS,
                                value=g.CSS_M_PER_S - 0.04 * lower, unit="m/s", day=before)
    with use_subject(email):
        g._write_board_weeks(today, long_text=False, rest_day=False, shoes=True)
    g._seed_done_activities(aid, today)
    synth.wellness_feed(aid, today)
    g._seed_shoes(aid, today)
    g._seed_check_in(email, today)
    g._seed_plan_items(aid, today)
    with use_athlete(aid), open_session() as s:
        store.add_suggestion(s, "Show the week's total distance on the Week screen.", "idea")
    return aid, today


def _history_weeks(today: dt.date, device_weeks: int | None) -> list[dt.date]:
    """The Mondays of the device years, oldest first, up to the week before the board's first day."""
    board_first = today - dt.timedelta(days=5)
    last_monday = board_first - dt.timedelta(days=board_first.weekday()) - dt.timedelta(weeks=1)
    first = DEVICE_FIRST if device_weeks is None else last_monday - dt.timedelta(weeks=device_weeks - 1)
    weeks = []
    monday = first - dt.timedelta(days=first.weekday())
    while monday <= last_monday:
        weeks.append(monday)
        monday += dt.timedelta(weeks=1)
    return weeks


def _seed_imports(email: str, aid, first_device_monday: dt.date, years: int, rng: random.Random) -> int:
    """The pre-device log: five sessions a week, a duration and mostly a distance, imported."""
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.schemas.manual_activity import ManualActivityLog
    from traen.sync.manual import log_manual_activity

    day = first_device_monday - dt.timedelta(weeks=52 * years)
    written = 0
    with use_athlete(aid), open_session() as s:
        while day < first_device_monday:
            plan = {1: ("run", "Run", 50, 9.5), 2: ("bike", "Ride", 75, 30.0), 3: ("swim", "Swim", 45, 2.2),
                    5: ("bike", "Long ride", 150, 65.0), 6: ("run", "Long run", 85, 15.0)}.get(day.weekday())
            if plan is not None and rng.random() > 0.1:
                sport, title, minutes, km = plan
                log_manual_activity(s, ManualActivityLog(
                    sport=sport, title=title, date=day, duration_minutes=minutes + rng.randint(-8, 12),
                    distance_km=round(km * rng.uniform(0.9, 1.1), 1) if rng.random() > 0.2 else None,
                    source="import"), allow_duplicate=True)
                written += 1
            day += dt.timedelta(days=1)
    return written


def _seed_plan(email: str, weeks: list[dict]) -> None:
    """The planned weeks, written before their recordings exist (as an athlete's plan is)."""
    import yaml

    from tests.traen.plan_seed import seed_week
    from traen.db.tenancy import use_subject

    with use_subject(email):
        for week in weeks:
            seed_week(yaml.safe_dump({"iso_week": week["iso_week"], "sessions": week["sessions"]}, sort_keys=False),
                      reason="bench seed: a past week")


def _device_row(done: dict, n: int, rng: random.Random) -> tuple[dict, bytes | None]:
    """The device's listing for a done session and, for a run or a ride, its FIT file."""
    day, sport, kind = done["day"], done["sport"], done["kind"]
    hour = 6 if sport == "run" and day.weekday() < 5 else (17 if sport in ("bike", "strength") else 7)
    t0 = dt.datetime.combine(day, dt.time(hour, rng.randint(0, 50)), tzinfo=dt.UTC)
    listing = {"activityId": 8_100_000_000 + n, "startTimeGMT": t0.strftime("%Y-%m-%d %H:%M:%S")}
    if sport == "run":
        steps = _run_steps(kind, day, rng)
        structured = kind in ("intervals", "test")
        fit, summary = _encode(t0, "running", "track" if kind == "intervals" else "street", steps, rng=rng,
                               every_s=1 if structured else 2, lap_every_m=None if structured else 1000.0,
                               power=False)
        return listing | {"activityType": {"typeKey": "running"}} | summary, fit
    if sport == "bike":
        steps = _ride_steps(kind, day, rng)
        indoor = done["indoor"]
        fit, summary = _encode(t0, "cycling", "virtual_activity" if indoor else "road", steps, rng=rng, every_s=1,
                               lap_every_m=None if kind == "sweet_spot" else 10_000.0, power=True, indoor=indoor)
        return listing | {"activityType": {"typeKey": "virtual_ride" if indoor else "road_biking"}} | summary, fit
    if sport == "swim":
        metres = 1800 + 100 * rng.randint(0, 12)
        seconds = metres / 100 * rng.uniform(108, 122)
        return listing | {"activityType": {"typeKey": "lap_swimming"}, "duration": round(seconds, 1),
                          "movingDuration": round(seconds * 0.9, 1), "distance": float(metres),
                          "poolLength": 25.0, "averageHR": 132.0, "manualActivity": False}, None
    seconds = 60.0 * rng.randint(35, 50)
    return listing | {"activityType": {"typeKey": "strength_training"}, "duration": seconds,
                      "averageHR": 104.0, "manualActivity": False}, None


def _seed_device_years(aid, done: list[dict], rng: random.Random, *, progress: bool) -> int:
    """Each done session as a sync stores it: a raw row, then the real transform, in day order."""
    from traen.db.context import use_athlete
    from traen.db.models import RawActivity
    from traen.db.session import open_session
    from traen.sync.service import SyncService

    started = time.perf_counter()
    for n, session in enumerate(done):
        listing, fit = _device_row(session, n, rng)
        with use_athlete(aid), open_session() as s:
            raw = RawActivity(provider="garmin", provider_activity_id=str(listing["activityId"]), raw_data=listing,
                              fit_data=fit, generated_by="sync", processed=False)
            s.add(raw)
            s.flush()
            SyncService(s, match_plan=True).transform_one(raw)  # as the sync builds it
        if progress and n % 200 == 199:
            print(f"  {n + 1}/{len(done)} recordings, {time.perf_counter() - started:.0f} s", flush=True)
    return len(done)


def _seed_body(aid, first: dt.date, today: dt.date, rng: random.Random) -> int:
    """Every body metric daily from ``first`` to yesterday, a few days not worn; the gallery's
    35-morning feed keeps its own three metrics."""
    from tests.traen.e2e import synthetic_athlete as synth
    from traen.db.context import use_athlete
    from traen.db.models import METRIC_ATTRIBUTES, WellnessMetric, WellnessObservation, WellnessStatus
    from traen.db.session import open_session

    feed = {WellnessMetric.OVERNIGHT_HRV, WellnessMetric.RESTING_HR, WellnessMetric.SLEEP_DURATION}
    base = {WellnessMetric.OVERNIGHT_HRV: 62.0, WellnessMetric.HRV_7DAY_AVG: 62.0, WellnessMetric.RESTING_HR: 47.0,
            WellnessMetric.SLEEP_DURATION: 440.0, WellnessMetric.SLEEP_EFFICIENCY: 88.0,
            WellnessMetric.SLEEP_SCORE: 78.0, WellnessMetric.STRESS_SCORE: 28.0,
            WellnessMetric.BODY_BATTERY_HIGH: 85.0, WellnessMetric.BODY_BATTERY_LOW: 22.0,
            WellnessMetric.WEIGHT: 74.0, WellnessMetric.ENDURANCE_SCORE: 6500.0}
    rows = 0
    with use_athlete(aid), open_session() as s:
        day = first
        while day < today:
            back = (today - day).days
            worn = rng.random() > 0.03
            season = math.sin(2 * math.pi * back / 365)
            for metric, value in base.items():
                if metric in feed and back <= synth.WELLNESS_HISTORY_DAYS:
                    continue
                if metric == WellnessMetric.WEIGHT and back % 6:
                    continue
                unit, kind, tier = METRIC_ATTRIBUTES[metric]
                observed = worn or metric == WellnessMetric.WEIGHT
                s.add(WellnessObservation(
                    date=day, metric=metric, value=round(value * (1 + 0.04 * season + rng.uniform(-0.05, 0.05)), 1)
                    if observed else None, unit=unit,
                    status=WellnessStatus.OBSERVED if observed else WellnessStatus.MISSING_DEVICE_NOT_WORN,
                    source_kind=kind, evidence_tier=tier, quality={}, source_endpoint="bench"))
                rows += 1
            day += dt.timedelta(days=1)
            if rows % 5000 < len(base):
                s.flush()
    return rows


def _seed_sync_runs(aid, today: dt.date) -> int:
    from traen.db.context import use_athlete
    from traen.db.models import SyncRun
    from traen.db.session import open_session

    now = dt.datetime.combine(today, dt.time(6), tzinfo=dt.UTC)
    with use_athlete(aid), open_session() as s:
        for n in range(BODY_DAYS_SYNC_RUNS * 3):
            at = now - dt.timedelta(hours=8 * n)
            s.add(SyncRun(window_start=at.date() - dt.timedelta(days=2), window_end=at.date(), completed_at=at,
                          status="ok", listed_activities=2, new_activities=n % 2, transformed=n % 2,
                          transform_failed=0, fit_failures=0, wellness_days_fetched=2, wellness_observed=2))
    return BODY_DAYS_SYNC_RUNS * 3


def seed(*, device_weeks: int | None = None, import_years: int = IMPORT_YEARS, progress: bool = True) -> dict:
    """Seed the benchmark athlete (``EMAIL``) and return what was written, by part."""
    from traen.db.tenancy import provision_user
    from traen.timezone import use_athlete_zone, zone_from_name

    rng = random.Random(20261127)
    with use_athlete_zone(zone_from_name(ZONE)):
        t = time.perf_counter()
        aid, today = _screens_athlete(EMAIL)
        assert aid == provision_user(EMAIL)
        counts: dict = {"seed_day": today.isoformat(), "screens_s": round(time.perf_counter() - t, 1)}
        mondays = _history_weeks(today, device_weeks)
        counts["imported"] = _seed_imports(EMAIL, aid, mondays[0], import_years, rng)
        done_by_week = [_week_plan(monday, n, rng, planned=n >= len(mondays) - PLANNED_WEEKS)
                        for n, monday in enumerate(mondays)]
        planned_weeks = []
        number = 0
        for monday, sessions in zip(mondays[-PLANNED_WEEKS:], done_by_week[-PLANNED_WEEKS:], strict=True):
            planned = []
            for session in sessions:
                number += 1
                planned.append(_planned_session(number, session))
            iso = monday.isocalendar()
            planned_weeks.append({"iso_week": f"{iso.year}-W{iso.week:02d}", "sessions": planned})
        t = time.perf_counter()
        _seed_plan(EMAIL, planned_weeks)
        counts["planned_weeks"] = len(planned_weeks)
        counts["planned_sessions"] = number
        counts["plan_s"] = round(time.perf_counter() - t, 1)
        t = time.perf_counter()
        done = [session for week in done_by_week for session in week]
        counts["recordings"] = _seed_device_years(aid, done, rng, progress=progress)
        counts["recordings_s"] = round(time.perf_counter() - t, 1)
        counts["body_rows"] = _seed_body(aid, mondays[0], today, rng)
        counts["sync_runs"] = _seed_sync_runs(aid, today)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--device-weeks", type=int, default=None,
                        help="weeks of device history before the board (default: back to 2020-01-06)")
    parser.add_argument("--import-years", type=int, default=IMPORT_YEARS, help="years of the imported log")
    args = parser.parse_args(argv)
    require_local_bench_database()
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

    try:
        resolve_athlete_id(EMAIL)
    except UnknownSubjectError:
        pass
    else:
        raise SystemExit(f"{EMAIL} is seeded already: seed a fresh database (traen coach upgrade) instead")
    started = time.perf_counter()
    counts = seed(device_weeks=args.device_weeks, import_years=args.import_years)
    counts["total_s"] = round(time.perf_counter() - started, 1)
    print(counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
