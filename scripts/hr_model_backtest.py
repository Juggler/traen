"""Backtest the personal heart-rate model on the owner's own recordings (``traen.analytics.response.backtest`` holds the
protocol).

    python scripts/hr_model_backtest.py read /outside/git/history.json       # production, read-only: counts only
    python scripts/hr_model_backtest.py counts /outside/git/history.json     # the same counts from the file
    python scripts/hr_model_backtest.py develop /outside/git/history.json    # choose the settings, no database
    python scripts/hr_model_backtest.py score /outside/git/history.json      # the scored period, once

``read`` opens ``scripts.census_db``'s read-only connection (``TRAEN_CENSUS_DSN``, else the operator's secret), reads
the athlete with the most recordings and writes each steady stretch with its day's thresholds to a file that must lie
outside the repository: numbers and days, no title, note or place. The others read that file alone. Every command
prints counts and averages, never a threshold or a day's figure.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.orm import undefer  # noqa: E402

from scripts.census_db import CENSUS_DSN_ENV, athlete_session, census_athletes, failure_line, read_only_engine  # noqa: E402
from traen.analytics.response import backtest, personal  # noqa: E402
from traen.analytics.response.expected import HEAT_MARK_C  # noqa: E402
from traen.analytics.response.steady import steady_stretches  # noqa: E402

#: The scored period opens here, where the first thresholds do (the counts of 2026-12-23; no accuracy had been read):
#: nothing later is read by ``develop``.
SCORED_FROM = dt.date(2026, 7, 1)
#: Nights the resting heart rate's median is read over, and the fewest it needs (``wellness_view``'s band).
RESTING_NIGHTS, RESTING_FEWEST = 28, 14
FIELDS = {"bike": ("lthr_bike", "ftp"), "run": ("lthr_run", "threshold_speed")}
BATCH = 40


def _read(path: Path) -> None:
    if REPO in path.resolve().parents:
        raise SystemExit("write outside the repository")
    from scripts.prod.traen_prod import secret_value

    engine = read_only_engine(os.environ.get(CENSUS_DSN_ENV) or secret_value("CLAUDE_READONLY_URL"))
    try:
        listings = []
        for athlete in census_athletes(engine):
            with athlete_session(engine, athlete) as session:
                listings.append((athlete, _listing(session)))
        listings.sort(key=lambda x: -len(x[1]["recordings"]))
        if len(listings) > 1 and 10 * len(listings[1][1]["recordings"]) > len(listings[0][1]["recordings"]):
            raise SystemExit("a second athlete holds more than a tenth as many recordings: whose are the owner's?")
        athlete, found = listings[0]
        recordings, left_out, stretches = found.pop("recordings"), Counter(found.pop("left_out")), []
        for at in range(0, len(recordings), BATCH):
            with athlete_session(engine, athlete) as session:
                stretches += _stretches(session, recordings[at : at + BATCH], left_out)
            print(f"{min(at + BATCH, len(recordings))}/{len(recordings)} recordings", file=sys.stderr, flush=True)
        days = sorted({dt.date.fromisoformat(s["day"]) for s in stretches})
        thresholds: dict[str, dict] = {}
        for at in range(0, len(days), BATCH):
            with athlete_session(engine, athlete) as session:
                thresholds.update(_thresholds(session, days[at : at + BATCH]))
            print(f"{min(at + BATCH, len(days))}/{len(days)} days", file=sys.stderr, flush=True)
    except Exception as exc:
        raise SystemExit(failure_line("the read", exc)) from None
    finally:
        engine.dispose()
    history = {**found, "stretches": stretches, "thresholds": thresholds, "left_out": dict(left_out)}
    path.write_text(json.dumps(history), encoding="utf-8")
    _counts(history)


def _listing(session) -> dict:
    """The rides and runs worth decoding, every training day, the resting heart rates, and what was left out."""
    from traen.analytics.activity_history import provenance_by_raw_id
    from traen.analytics.threshold_state.candidates import athlete_flagged
    from traen.db.models import ActivityResult as A
    from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus
    from traen.enums import HrSource, SportType
    from traen.hr_quality.service import findings_by_raw
    from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS
    from traen.timezone import athlete_day
    from traen.transformers.garmin import TRAIL_RUN_TYPE_KEYS

    rows = session.execute(
        sa.select(A.id, A.raw_activity_id, A.sport_type, A.started_at, A.duration_minutes, A.hr_source, A.anomalies,
                  A.weather, A.avg_hr)
        .where(A.sport_type.in_([SportType.RUN, SportType.BIKE, SportType.SWIM])).order_by(A.started_at)
    ).all()
    mine = [r for r in rows if r.sport_type is not SportType.SWIM and (r.duration_minutes or 0) >= 10 and r.avg_hr]
    provenance = provenance_by_raw_id(session, [r.raw_activity_id for r in mine])
    findings = findings_by_raw(session, [r.raw_activity_id for r in mine])
    recordings, left_out = [], Counter()
    for r in mine:
        provider, type_key, located = provenance.get(r.raw_activity_id, ("manual", None, False))
        sport, indoor = r.sport_type.value, type_key in NOT_OUTDOOR_TYPE_KEYS
        why = ("self-report" if provider == "manual" else "wrist sensor" if r.hr_source is HrSource.WRIST_OPTICAL
               else "flagged" if athlete_flagged(r.anomalies) else "trail run" if type_key in TRAIL_RUN_TYPE_KEYS
               else "run without a position" if sport == "run" and (indoor or not located) else None)
        if why:
            left_out[f"{sport}: {why}"] += 1
            continue
        recordings.append({
            "id": r.id, "sport": sport, "day": athlete_day(r.started_at), "indoor": indoor,
            "sensor": r.hr_source.value if r.hr_source else "not recorded", "temp": (r.weather or {}).get("temp_c"),
            "findings": [(f.start_s, f.end_s) for f in findings.get(r.raw_activity_id, [])],
        })
    resting = session.execute(
        sa.select(WellnessObservation.date, WellnessObservation.value)
        .where(WellnessObservation.metric == WellnessMetric.RESTING_HR,
               WellnessObservation.status == WellnessStatus.OBSERVED)
    ).all()
    return {
        "recordings": recordings, "left_out": left_out,
        "active_days": sorted({athlete_day(r.started_at).isoformat() for r in rows}),
        "resting": {day.isoformat(): value for day, value in resting if value},
    }


def _stretches(session, recordings: list[dict], left_out: Counter) -> list[dict]:
    from traen.analytics.streams import read_stream
    from traen.db.models import ActivityStream

    streams = {
        row.activity_result_id: row for row in session.execute(
            sa.select(ActivityStream).where(ActivityStream.activity_result_id.in_([r["id"] for r in recordings]))
            .options(undefer(ActivityStream.payload))
        ).scalars()
    }
    out = []
    for number, r in enumerate(recordings):
        row = streams.get(r["id"])
        if row is None:
            left_out[f"{r['sport']}: no stream"] += 1
            continue
        payload = read_stream(row, hr_source=None).payload
        found = steady_stretches(r["sport"], payload.channels, payload.step_s)
        if not found:
            left_out[f"{r['sport']}: no steady stretch"] += 1
        hardest = 0.0
        for order, s in enumerate(found):
            faulty = any(start < s.end_s and end > s.start_s for start, end in r["findings"])
            left_out[f"{r['sport']} stretch: over a heart-rate finding"] += faulty
            out.append({
                "session": f"{r['day'].isoformat()}/{r['id'].hex[:8]}", "sport": r["sport"],
                "day": r["day"].isoformat(),
                "indoor": r["indoor"], "sensor": r["sensor"], "temp": r["temp"], "faulty": faulty, "hr": s.hr,
                "output": s.output, "seconds": s.seconds, "session_minutes": s.active_minutes,
                "bout_minutes": s.bout_minutes, "grade": s.grade, "first": order == 0,
                "after_harder": hardest > 1.03 * s.output,
            })
            hardest = max(hardest, s.output)
    return out


def _thresholds(session, days: list[dt.date]) -> dict[str, dict]:
    from traen.analytics.threshold_state.candidates import prime_threshold_reads
    from traen.analytics.threshold_state.horizon import scoring_horizon
    from traen.analytics.zones_view import transform_anchors
    from traen.memo import analytics_memo

    out = {}
    with analytics_memo():
        prime_threshold_reads(session, [scoring_horizon(day) for day in days])
        for day in days:
            held = transform_anchors(session, as_of=scoring_horizon(day))
            out[day.isoformat()] = {
                field: {"value": held[field].value, "status": held[field].status,
                        "age": (day - held[field].source_date).days if held[field].source_date else None}
                for pair in FIELDS.values() for field in pair if field in held
            }
    return out


# ── from the file ────────────────────────────────────────────────────────────


def _load(path: Path) -> tuple[list[backtest.Row], list[dt.date], Counter]:
    """The file as the backtest's rows; what is left out, or kept as history alone, is counted."""
    history = json.loads(path.read_text(encoding="utf-8"))
    resting = {dt.date.fromisoformat(day): value for day, value in history["resting"].items()}
    active = [dt.date.fromisoformat(day) for day in history["active_days"]]
    rows, dropped = [], Counter()
    for s in history["stretches"]:
        day = dt.date.fromisoformat(s["day"])
        held = history["thresholds"][s["day"]]
        lthr, output = (held.get(field) for field in FIELDS[s["sport"]])
        nights = [v for k in range(1, RESTING_NIGHTS + 1) if (v := resting.get(day - dt.timedelta(days=k)))]
        why = ("heart-rate finding" if s["faulty"]
               else f"{HEAT_MARK_C:.0f} C or hotter" if (s["temp"] or 0) >= HEAT_MARK_C else None)
        if why:
            dropped[f"{s['sport']}: {why}"] += 1
            continue
        rest = statistics.median(nights) if len(nights) >= RESTING_FEWEST else None
        missing = ("no LTHR" if lthr is None else "no threshold output" if output is None
                   else "no resting heart rate" if rest is None else None)
        if missing:
            dropped[f"{s['sport']}: history alone, {missing}"] += 1
        anchors = None if missing else personal.Anchors(lthr=lthr["value"], output=output["value"], resting=rest)
        effort = personal.Effort(output=s["output"], session_minutes=s["session_minutes"],
                                 bout_minutes=s["bout_minutes"], indoor=s["indoor"])
        observed = personal.Observed(session=s["session"], day=day, effort=effort, hr=s["hr"])
        rows.append(backtest.Row(sport=s["sport"], observed=observed, seconds=s["seconds"], resting=rest,
                                 anchors=anchors, fresh=_fresh(lthr, output), groups=_groups(s, lthr, output, active)))
    return rows, active, dropped


def _fresh(lthr: dict | None, output: dict | None) -> bool:
    return bool(lthr and output and lthr["status"] == output["status"] == "fresh")


def _bin(value: float | None, edges: tuple[float, ...], unit: str) -> str:
    if value is None:
        return "unknown"
    below = next((e for e in edges if value < e), None)
    return f"under {below:g}{unit}" if below is not None else f"{edges[-1]:g}{unit} or more"


def _groups(s: dict, lthr: dict | None, output: dict | None, active: list[dt.date]) -> tuple[tuple[str, str], ...]:
    day = dt.date.fromisoformat(s["day"])
    recent = [d for d in active if day - dt.timedelta(days=60) <= d < day]
    last = [day, *sorted(recent, reverse=True)]
    gap = max(((a - b).days for a, b in zip(last, last[1:4], strict=False)), default=60)
    ages = [held["age"] for held in (lthr, output) if held and held["age"] is not None]
    return (
        ("thresholds", "fresh" if _fresh(lthr, output) else "stale or provisional"),
        ("oldest threshold", _bin(max(ages, default=None), (42, 120, 240), " days")),
        ("bout length", _bin(s["seconds"] / 60, (10, 20), " min")),
        ("session minute", _bin(s["session_minutes"], (15, 60), " min")),
        ("place", "indoor" if s["indoor"] else "outdoor"),
        ("temperature", _bin(s["temp"], (10, 20, 25), " C")),
        ("sensor", s["sensor"]),
        ("order", "first of the session" if s["first"] else "after a harder one" if s["after_harder"] else "later"),
        ("days off in the last three sessions", _bin(gap, (7, 14), " days")),
        ("net grade", "ride" if s["grade"] is None else _bin(abs(s["grade"]) * 100, (0.5, 2), " %")),
    )


def _counts(history: dict) -> None:
    print("left out:", json.dumps(history["left_out"], sort_keys=True))
    cells: dict[str, Counter] = {}
    for s in history["stretches"]:
        held = history["thresholds"][s["day"]]
        lthr, output = (held.get(field) for field in FIELDS[s["sport"]])
        cell = cells.setdefault(f"{s['sport']} {s['day'][:4]} Q{(int(s['day'][5:7]) + 2) // 3}", Counter())
        cell["stretches"] += 1
        cell["indoor"] += s["indoor"]
        cell["both thresholds"] += lthr is not None and output is not None
        cell["both fresh"] += _fresh(lthr, output)
        for name, threshold in (("LTHR", lthr), ("output", output)):
            cell[f"{name} {threshold['status'] if threshold else 'none'}"] += 1
        day = dt.date.fromisoformat(s["day"])
        nights = sum((day - dt.timedelta(days=k)).isoformat() in history["resting"] for k in range(1, 29))
        cell["resting heart rate"] += nights >= RESTING_FEWEST
        cell[f"sensor {s['sensor']}"] += 1
        cell["over 20 min"] += s["seconds"] > 1200
    sessions = Counter()
    for sport, day, _ in {(s["sport"], s["day"], s["session"]) for s in history["stretches"]}:
        sessions[f"{sport} {day[:4]} Q{(int(day[5:7]) + 2) // 3}"] += 1
    for name in sorted(cells):
        print(name, json.dumps({"sessions": sessions[name], **cells[name]}))


def _line(name: str, result: dict | None) -> None:
    print(f"  {name}: {json.dumps(result)}")


def _develop(path: Path) -> None:
    rows, active, dropped = _load(path)
    earlier = backtest.stood_in([r for r in rows if r.observed.day < SCORED_FROM])
    print("left out or history alone, both periods:", json.dumps(dropped, sort_keys=True))
    print("development stretches:", json.dumps(Counter(r.sport for r in earlier)), "with a stand-in threshold:",
          json.dumps(Counter(r.sport for r in earlier if r.anchors)))
    first = min(r.observed.day for r in earlier)
    last = SCORED_FROM - dt.timedelta(days=1)
    table = backtest.choose(earlier, active, first, last)
    for t in table:
        print(t["score"], t["settings"], json.dumps(t["sports"]), "less the start:", json.dumps(t["less_the_start"]))
    results = {name: backtest.forward(earlier, active, how, first, last, min_sessions=fewest)[0]
               for name, (how, fewest) in backtest.rivals(table[0]["settings"]).items()}
    for sport in ("bike", "run"):
        ours = [s for s in results["the model"] if s.row.sport == sport]
        for name, theirs in results.items():
            _line(f"{sport}, the best option less {name}, output known",
                  backtest.between(ours, theirs, lambda s: s.by_output))


def _score(path: Path) -> None:
    rows, active, _ = _load(path)
    last = max(r.observed.day for r in rows)
    settings = personal.Settings()
    print(f"scored from {SCORED_FROM} to {last}: {settings}")
    results = {name: backtest.forward(rows, active, how, SCORED_FROM, last, min_sessions=fewest)[0]
               for name, (how, fewest) in backtest.rivals(settings).items()}
    for bpm in (-10, 10):
        moved = [replace(r, anchors=r.anchors and replace(r.anchors, resting=r.anchors.resting + bpm)) for r in rows]
        results[f"heart rate at no output {bpm:+d}"] = backtest.forward(moved, active, settings, SCORED_FROM, last)[0]
    scored = results["the model"]
    keys = {(s.row.observed.session, s.row.observed.effort) for s in scored}
    sides = {"zone known": lambda s: s.by_zone, "zone known, table's width": lambda s: s.at_table_width,
             "output known": lambda s: s.by_output}
    for sport in ("bike", "run"):
        due = [r for r in rows if r.sport == sport and r.anchors and r.observed.day >= SCORED_FROM]
        under = sum(r.observed.effort.output <= r.anchors.output for r in due)
        mine = [s for s in scored if s.row.sport == sport]
        print(f"== {sport}: {json.dumps(backtest.verdict(mine, sport))}")
        print(f"  {len(due)} stretches with thresholds, {len(due) - under} above threshold, "
              f"{under - len(mine)} without a range, {len(mine)} scored")
        for name, side in sides.items():
            _line(name, backtest.compare(mine, side))
        for name, theirs in results.items():
            shared = [s for s in theirs if s.row.sport == sport
                      and (s.row.observed.session, s.row.observed.effort) in keys]
            for what in ("zone known", "output known"):
                _line(f"{name}, {what}", backtest.compare(shared, sides[what]))
                _line(f"  the model less it, {what}", backtest.between(mine, shared, sides[what]))
        cells: dict[tuple[str, str], list] = {}
        for s in mine:
            day, share = s.row.observed.day, s.row.observed.effort.output / s.row.anchors.output
            for group in (("zone", s.zone), ("share of threshold", _bin(share, (0.75, 0.9), "")),
                          ("quarter", f"Q{(day.month + 2) // 3}"), *s.row.groups):
                cells.setdefault(group, []).append(s)
        for (name, value), members in sorted(cells.items()):
            _line(f"{name} {value}, zone known", backtest.compare(members, sides["zone known"]))
            _line(f"{name} {value}, output known", backtest.compare(members, sides["output known"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("read", "counts", "develop", "score"))
    parser.add_argument("history", type=Path)
    args = parser.parse_args()
    run = {"read": _read, "counts": lambda path: _counts(json.loads(path.read_text(encoding="utf-8"))),
           "develop": _develop, "score": _score}
    run[args.command](args.history)


if __name__ == "__main__":
    main()
