"""The overview's session-level sections: the key sessions of the past months, the
last weeks day by day, and every session of the last weeks."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from typing import Any

from traen.analytics.flagged_recording import (
    FLAGGED_MARK,
    flagged_day_legend,
    flagged_includes_legend,
    flagged_row_legend,
)
from traen.analytics.overview.collect import OverviewData
from traen.analytics.overview.fmt import SPORT_CODE, clip, mmss, pace_per_100m, pace_per_km, r0, r1, r2, tsv
from traen.analytics.overview.models import OverviewDepth, OverviewSection
from traen.analytics.overview.prepare import TEST_TITLE, Prepared, kind_of, moving_seconds, speed_artefact, sport_of
from traen.analytics.overview.sections_training import wellness_value
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.timezone import athlete_local

#: What makes a session "key" — read off its own measurements against today's
#: anchors, never off the sync's intent label (which calls some commutes tempo):
#: sustained power at sweet-spot/threshold (20 min >= 88 % FTP) or VO2max (5 min >=
#: 105 % FTP); a run with a 1 km at >= 97 % or a 3 km at >= 93 % of threshold speed;
#: a long ride or run; or a test in the title.
_BIKE_20MIN_FTP = 0.88
_BIKE_5MIN_FTP = 1.05
_RUN_1K_SPEED = 0.97
_RUN_3K_SPEED = 0.93
_LONG_MIN = {"bike": 120, "run": 75}

#: Key-session detail is a cue to the session's structure, not its full lap list.
_KEY_DETAIL_CHARS = 90

#: A strength log lists every exercise; it gets the room its names need.
_STRENGTH_DETAIL_CHARS = 240

#: The sync writes its intent label into the one-line summary of a session it could
#: not split into bouts ("Bike: 32 min tempo @169w"). The label is a classification,
#: not a measurement — it calls some easy commutes tempo — so the brief keeps the
#: numbers and drops the word.
_SUMMARY_INTENT = re.compile(r"(: \d+ min) (?:endurance|recovery|tempo|threshold|vo2max|sprint|mixed)\b")


def summary(text: str | None) -> str | None:
    return _SUMMARY_INTENT.sub(r"\1", text) if text else text


#: What a training effect the device did not report prints as — never 0.0, which reads
#: as a measured zero (a watch can report the aerobic effect alone).
NO_TRAINING_EFFECT = "–"


def training_effect(value: float | None) -> str:
    """One Garmin training effect (0-5) as the tables print it: one decimal, or "–"."""
    return NO_TRAINING_EFFECT if value is None else f"{value:.1f}"


def _pace(a: Any) -> str | None:
    sport = sport_of(a)
    if sport == "run":
        return pace_per_km(a.distance_km, moving_seconds(a))
    if sport == "swim":
        return pace_per_100m(a.distance_km, moving_seconds(a))
    return None


def _best(data: OverviewData, a: Any, distance: float) -> float | None:
    """A run's fastest ``distance`` inside it; None for a recording flagged as a glitch (WP34), and for
    one whose speed stream sets no best (``speed_artefact``: a GPS spike fabricates a fast one)."""
    if athlete_flagged(a.anomalies) or speed_artefact(a):
        return None
    return (data.run_peaks.get(a.id) or {}).get(distance)


def _key(data: OverviewData, a: Any) -> str:
    """The recording's ``activity_key``, the name a flag legend gives it (every row of the read has one)."""
    return data.activity_keys[a.raw_activity_id]


def marked_title(a: Any, width: int) -> str | None:
    """The row's title cell; a flagged recording's carries :data:`FLAGGED_MARK` after it (census ruling 6)."""
    title = clip(a.title, width)
    if not athlete_flagged(a.anomalies):
        return title
    return f"{title} {FLAGGED_MARK}" if title else FLAGGED_MARK


def hard_ride(data: OverviewData, a: Any) -> bool:
    """A ride with sustained power at sweet spot or threshold, or at VO2max, against
    today's FTP — or a test. The bike half of the key-session rule. A recording flagged as a
    glitch is never key on its power (WP34), only on its title."""
    if TEST_TITLE.search(a.title or ""):
        return True
    if athlete_flagged(a.anomalies):
        return False
    ftp = data.load_anchors.get("ftp")
    if ftp is None:
        return False
    return bool(
        (a.peak_power_20min and a.peak_power_20min >= _BIKE_20MIN_FTP * ftp.value)
        or (a.peak_power_5min and a.peak_power_5min >= _BIKE_5MIN_FTP * ftp.value)
    )


def _is_key(data: OverviewData, a: Any) -> bool:
    sport = sport_of(a)
    if TEST_TITLE.search(a.title or "") and sport in ("run", "bike", "swim"):
        return True
    if (a.duration_minutes or 0) >= _LONG_MIN.get(sport, 10_000):
        return True
    if sport == "bike":
        return hard_ride(data, a)
    if sport == "run":
        threshold = data.load_anchors.get("threshold_speed")
        if threshold is None:
            return False
        one, three = _best(data, a, 1000.0), _best(data, a, 3000.0)
        return bool(
            (one and 1000.0 / one >= _RUN_1K_SPEED * threshold.value)
            or (three and 3000.0 / three >= _RUN_3K_SPEED * threshold.value)
        )
    return False


def key_sessions(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    recent_start = data.today - dt.timedelta(days=depth.recent_days - 1)
    since = data.today - dt.timedelta(days=round(depth.key_months * 30.44))
    rows = []
    marked = False
    for a in data.activities:
        day = prep.day_of[a.id]
        if not (since <= day < recent_start) or not _is_key(data, a):
            continue
        one = _best(data, a, 1000.0)
        # A flagged recording is key only on its length or title: its p5, p20 and best1k stay blank, and
        # its mark covers every measured cell left in the row (census ruling 6).
        flagged = athlete_flagged(a.anomalies)
        marked = marked or flagged
        bike = sport_of(a) == "bike" and not flagged
        rows.append([
            day.isoformat(), sport_of(a), kind_of(data, a), marked_title(a, 30), a.duration_minutes,
            r1(a.distance_km) if a.distance_km else None, a.avg_hr, a.max_hr,
            a.avg_power if sport_of(a) == "bike" else None, a.weighted_power if sport_of(a) == "bike" else None,
            a.peak_power_5min if bike else None, a.peak_power_20min if bike else None, mmss(one) if one else None,
            _pace(a), r0(a.load_score), r0(prep.fixed.load_of.get(a.id)),
            clip(summary(a.interval_summary), _KEY_DETAIL_CHARS),
        ])
    ftp = data.load_anchors.get("ftp")
    thr = data.load_anchors.get("threshold_speed")
    rule = []
    if ftp is not None:
        rule.append(f"a ride with 20-min power >= {_BIKE_20MIN_FTP * ftp.value:.0f} W or 5-min power >= "
                    f"{_BIKE_5MIN_FTP * ftp.value:.0f} W (88 % / 105 % of today's FTP)")
    if thr is not None:
        rule.append(f"a run with a 1 km faster than {mmss(1000 / (_RUN_1K_SPEED * thr.value))}/km or a 3 km "
                    f"faster than {mmss(1000 / (_RUN_3K_SPEED * thr.value))}/km (97 % / 93 % of threshold speed)")
    rule.append("a ride >= 120 min or run >= 75 min, or a test in the title")
    legend = (
        f"from {since} to the start of section 12: every session whose own measurements make it more than "
        f"routine — {'; '.join(rule)}. avg_w/np_w/p5/p20 = average, normalized, best 5- and 20-min power of a "
        "ride; best1k = fastest 1 km inside a run (from its speed stream); pace = whole-session average; load = "
        "stored, fx_load = on the fixed yardstick (section 4); other columns as in section 12."
    )
    if marked:
        legend += " " + flagged_row_legend("key on its length or title only; its p5, p20 and best1k are blank")
    body = legend + "\n" + (
        tsv(("date", "sport", "kind", "title", "min", "km", "avg_hr", "max_hr", "avg_w", "np_w", "p5", "p20",
             "best1k", "pace", "load", "fx_load", "detail"), rows) if rows else "none"
    )
    return OverviewSection(
        key="key_sessions", title=f"10. Key sessions, the {depth.key_months} months before section 12",
        body=body,
    )


#: The daily table's wellness columns, in order.
_DAILY_WELLNESS = (
    "overnight_hrv", "hrv_7day_avg", "resting_hr", "sleep_duration", "sleep_score", "stress_score",
    "body_battery_high", "body_battery_low", "weight",
)

#: How a value of the day still running prints (``Prepared.wellness_so_far``): beside the
#: number, so it never reads as the day's whole.
SO_FAR = "so far"


def _wellness_cells(prep: Prepared, day: dt.date, metrics: tuple[str, ...]) -> list[Any]:
    """One day's wellness cells: its final values, and today's stress and Body Battery
    low marked as the day so far (bug hunt BH-35)."""
    final, so_far = prep.wellness_by_day.get(day, {}), prep.wellness_so_far.get(day, {})
    return [
        f"{wellness_value(m, so_far[m])} {SO_FAR}" if m in so_far else wellness_value(m, final.get(m))
        for m in metrics
    ]


def daily(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    rows = []
    flagged_keys: list[str] = []
    for offset in reversed(range(depth.recent_days)):
        day = data.today - dt.timedelta(days=offset)
        acts = prep.by_day.get(day, [])
        codes = Counter(SPORT_CODE.get(sport_of(a), "O") for a in acts)
        sessions = " ".join(f"{k}{v}" for k, v in sorted(codes.items())) or "-"
        # A flagged recording's time, distance and load still count in the day (D31); the mark says one is in it.
        flagged = [_key(data, a) for a in acts if athlete_flagged(a.anomalies)]
        if flagged:
            sessions = f"{sessions} {FLAGGED_MARK}"
            flagged_keys += flagged
        point, fixed = prep.curve.get(day), prep.fixed.curve.get(day)
        rows.append([
            day.isoformat(), day.strftime("%a"), sessions,
            sum(a.duration_minutes or 0 for a in acts) or None,
            r0(sum(a.load_score or 0.0 for a in acts)) or None,
            r0(point.ctl) if point and point.ctl is not None else None,
            r0(point.atl) if point and point.atl is not None else None,
            r0(point.tsb) if point and point.tsb is not None else None,
            r0(sum(prep.fixed.load_of.get(a.id, 0.0) for a in acts)) or None,
            r0(fixed.ctl) if fixed and fixed.ctl is not None else None,
            *_wellness_cells(prep, day, _DAILY_WELLNESS),
        ])
    legend = (
        "one row per day: sessions as sport codes with counts (R run, B bike, S swim, St strength, O other), min "
        "and load summed; load/ctl/atl/tsb as stored, at day end, fx_load/fx_ctl the same on the fixed yardstick "
        "(section 4); hrv = overnight HRV ms, hrv7 = Garmin's 7-day HRV average, rhr, sleep_h, sleep_sc, stress, "
        "bb_hi/bb_lo = body battery, kg"
    )
    if any(m in prep.wellness_so_far.get(data.today, {}) for m in _DAILY_WELLNESS):  # the day so far is today's
        legend += (
            f"; '{SO_FAR}' = today's stress or Body Battery low, which Garmin takes over the whole day: the day "
            "so far, not the day's figure"
        )
    if flagged_keys:
        legend += "; " + flagged_day_legend(flagged_keys)
    body = legend + "\n" + tsv(
        ("date", "dow", "sessions", "min", "load", "ctl", "atl", "tsb", "fx_load", "fx_ctl", "hrv", "hrv7", "rhr",
         "sleep_h", "sleep_sc", "stress", "bb_hi", "bb_lo", "kg"),
        rows,
    )
    return OverviewSection(key="daily", title=f"11. Last {depth.recent_days} days, day by day", body=body)


def strength_summary(sets: Any) -> str | None:
    """The logged sets per exercise, in the order logged.

    A set's status is ``done`` (the athlete entered what they did), ``as_prescribed``
    (they confirmed the prescription without entering numbers — performed, with no
    invented actuals) or ``skipped``. Only a skipped set is counted as skipped.
    """
    if not isinstance(sets, list) or not sets:
        return None
    grouped: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for s in sets:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or s.get("program_exercise_id") or "?")
        if title not in grouped:
            order.append(title)
        grouped[title].append(s)
    parts = []
    for title in order:
        items = grouped[title]
        done = [s for s in items if s.get("status", "done") == "done"]
        confirmed = sum(1 for s in items if s.get("status") == "as_prescribed")
        skipped = sum(1 for s in items if s.get("status") == "skipped")
        reps = [s.get("actual_reps") for s in done if s.get("actual_reps")]
        secs = [s.get("actual_seconds") for s in done if s.get("actual_seconds")]
        loads = [s.get("actual_load") for s in done if s.get("actual_load")]
        unit = next((s.get("load_unit") for s in done if s.get("actual_load")), "")
        side = "/side" if any(s.get("side") == "each_side" for s in done) else ""
        volumes = []
        if reps:
            volumes.append(f"{len(done)}x{_span(reps)}{side}" + (f"@{_span(loads)}{unit}" if loads else ""))
        elif secs:
            volumes.append(f"{len(done)}x{_span(secs)}s{side}" + (f"@{_span(loads)}{unit}" if loads else ""))
        elif done:
            volumes.append(_sets(len(done)))
        if confirmed:
            volumes.append(f"{_sets(confirmed)} as prescribed")
        if not volumes:
            volumes.append("0 sets")
        parts.append(f"{title} {' + '.join(volumes)}" + (f" ({skipped} skipped)" if skipped else ""))
    return "; ".join(parts)


def _sets(n: int) -> str:
    return f"{n} set{'' if n == 1 else 's'}"


def _span(values: list[Any]) -> str:
    nums = [v for v in values if isinstance(v, (int, float))]
    if not nums:
        return ""
    lo, hi = min(nums), max(nums)
    return f"{lo:g}" if lo == hi else f"{lo:g}-{hi:g}"


def recent_activities(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    """Every activity of the recent window, one row each."""
    since = data.today - dt.timedelta(days=depth.recent_days - 1)
    rows = []
    flagged_keys: list[str] = []
    for a in data.activities:
        day = prep.day_of[a.id]
        if day < since:
            continue
        if athlete_flagged(a.anomalies):
            flagged_keys.append(_key(data, a))
        sport = sport_of(a)
        kind = kind_of(data, a)
        te = None
        if a.aerobic_te is not None and a.avg_hr:
            te = f"{a.aerobic_te:.1f}/{training_effect(a.anaerobic_te)}"
        detail = clip(summary(a.interval_summary), depth.detail_chars)
        if sport == "strength":
            detail = clip(strength_summary(a.strength_sets), _STRENGTH_DETAIL_CHARS) or detail
        start = None if kind == "hand-logged" else athlete_local(a.started_at, data.now_local.tzinfo).strftime("%H:%M")
        rows.append([
            day.isoformat(), start, sport, kind, marked_title(a, 26), a.duration_minutes,
            r2(a.distance_km) if a.distance_km else None, a.avg_hr, a.max_hr, a.avg_power, a.weighted_power,
            _pace(a), r0(a.avg_cadence) if a.avg_cadence else None,
            r0(a.elevation_gain_m) if a.elevation_gain_m else None, r0(a.load_score),
            a.load_basis.value if a.load_basis else None, te, detail,
            "summary" if a.data_tier == "volume_only" else None,
        ])
    legend = (
        "every recorded activity, oldest first. kind = the source's activity type (virtual = trainer ride, its "
        "km virtual; hand-logged = dashboard log with no clock time); pace: run min/km, swim min/100 m over the "
        "moving (else recorded) time; runs' avg_w/np_w = Garmin running power (wrist-based, not comparable "
        "with bike power); cad = rpm (bike) or steps/min (run); elev = metres climbed; load = as stored; basis = "
        "what scored it (planned/rpe/duration = estimates); "
        "te = Garmin aerobic/anaerobic training effect (0-5, needs HR; – = not reported); "
        "detail = detected work bouts as "
        "'N x length @ output' with 'P. m:ss' = the recovery between them (on easy runs these are often just "
        "auto-laps), or the logged sets for strength; tier summary = summary-only upload, no streams"
    )
    if flagged_keys:
        legend += "; " + flagged_includes_legend(flagged_keys)
    body = legend + "\n" + tsv(
        ("date", "start", "sport", "kind", "title", "min", "km", "avg_hr", "max_hr", "avg_w", "np_w", "pace",
         "cad", "elev", "load", "basis", "te", "detail", "tier"),
        rows,
    )
    return OverviewSection(
        key="activities", title=f"12. Every session, last {depth.recent_days} days", body=body
    )
