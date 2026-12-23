"""Backtest the personal heart-rate model on the owner's own recordings (``traen.analytics.response.backtest`` holds the
protocol).

    python scripts/hr_model_backtest.py read /outside/git/history.json       # production, read-only: counts only
    python scripts/hr_model_backtest.py score /outside/git/history.json 2026-12-24    # from a day on, no database

``read`` opens ``scripts.census_db``'s read-only connection (``TRAEN_CENSUS_DSN``, else the operator's secret), reads
the athlete with the most recordings and writes each steady stretch with its day's thresholds to a file that must lie
outside the repository: numbers and days, no title, note or place. ``score`` reads that file alone. Both print counts
and averages, never a threshold or a day's figure. A period is scored once: days a setting was chosen on, or that were
scored before (to 2026-12-23), show nothing new.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sqlalchemy as sa  # noqa: E402

from scripts.census_db import CENSUS_DSN_ENV, athlete_session, census_athletes, failure_line, read_only_engine  # noqa: E402
from traen.analytics.response import backtest, own_hr, personal  # noqa: E402
from traen.analytics.response.expected import HEAT_MARK_C, SCORED_FROM_SECONDS  # noqa: E402
from traen.sync.own_hr import read_recordings, read_stretches  # noqa: E402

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
    from traen.db.models import WellnessMetric, WellnessObservation, WellnessStatus

    recordings, active_days, left_out = read_recordings(session, tuple(FIELDS))
    resting = session.execute(
        sa.select(WellnessObservation.date, WellnessObservation.value)
        .where(WellnessObservation.metric == WellnessMetric.RESTING_HR,
               WellnessObservation.status == WellnessStatus.OBSERVED)
    ).all()
    return {
        "recordings": recordings, "left_out": left_out, "active_days": [day.isoformat() for day in active_days],
        "resting": {day.isoformat(): value for day, value in resting if value},
    }


def _planned(session, recordings: list) -> dict:
    """Per recording of a planned session, its bouts' start and end by the plan's clock and what their power or pace was
    written as; a session with a bout of no written length is left out."""
    from traen.db.coach_models import PlanSession
    from traen.db.models import ActivityResult
    from traen.enums import SportType
    from traen.transformers.plan_flattener import flatten_plan

    out = {}
    query = sa.select(ActivityResult.id, PlanSession.sport, PlanSession.prescription).join(
        PlanSession, PlanSession.id == ActivityResult.planned_session_id
    ).where(ActivityResult.id.in_([r.id for r in recordings]), PlanSession.sport.in_(tuple(FIELDS)))
    for activity, sport, prescription in session.execute(query):
        bouts = flatten_plan(SportType(sport), (prescription or {}).get("session_structure") or [])
        if any(b.duration_seconds is None for b in bouts):
            continue
        at, spans = 0.0, []
        for b in bouts:
            spans.append((at, at + b.duration_seconds, b.intensity_zone or b.intensity_percent
                          if b.intensity_of in ("ftp", "threshold_speed") else None))
            at += b.duration_seconds
        out[activity] = spans
    return out


def _written(spans: list, stretch) -> str | float | None:
    """What the planned bout over most of ``stretch`` was written as: a zone's name or a percent; None with none."""
    shared = [(min(end, stretch.end_s) - max(start, stretch.start_s), what) for start, end, what in spans]
    seconds, what = max(shared, key=lambda x: x[0], default=(0.0, None))
    return what if seconds > stretch.seconds / 2 else None


def _stretches(session, recordings: list, left_out: Counter) -> list[dict]:
    out, planned = [], _planned(session, recordings)
    for r, found in read_stretches(session, recordings, left_out):
        hardest = 0.0
        for order, s in enumerate(found):
            left_out[f"{r.sport} stretch: over a heart-rate finding"] += r.faulty(s)
            out.append({
                "session": r.session, "sport": r.sport, "day": r.day.isoformat(), "indoor": r.indoor,
                "sensor": r.sensor or "not recorded", "temp": r.temp_c, "faulty": r.faulty(s), "hr": s.hr,
                "output": s.output, "seconds": s.seconds, "session_minutes": s.active_minutes,
                "bout_minutes": s.bout_minutes, "grade": s.grade, "first": order == 0,
                "after_harder": hardest > 1.03 * s.output, "written": _written(planned.get(r.id, []), s),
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
        rows.append(backtest.Row(sport=s["sport"], observed=observed, seconds=s["seconds"], anchors=anchors,
                                 groups=_groups(s, lthr, output, active)))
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
        ("written", "at a percent" if isinstance(s.get("written"), float | int) else "at a zone" if s.get("written")
         else "not planned, or at neither"),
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


def _end_minute(row: backtest.Row) -> float:
    """The session minute a stretch ended at: its effort stands at the middle of the portion scored, from minute 3."""
    return row.observed.effort.session_minutes + (row.seconds - SCORED_FROM_SECONDS) / 120


def _score(path: Path, first: dt.date) -> None:
    rows, active, dropped = _load(path)
    print("left out or history alone:", json.dumps(dropped, sort_keys=True))
    last = max(r.observed.day for r in rows)
    settings = personal.Settings()
    print(f"scored from {first} to {last}: {settings}")
    results = {name: backtest.forward(rows, active, how, first, last, min_sessions=fewest)[0]
               for name, (how, fewest) in backtest.rivals(settings).items()}
    for days in (7, 14):
        results[f"the model {days} days ahead"] = backtest.forward(rows, active, settings, first, last, ahead=days)[0]
    scored = results["the model"]
    keys = {(s.row.observed.session, s.row.observed.effort) for s in scored}
    sides = {"zone known": lambda s: s.by_zone, "zone known, table's width": lambda s: s.at_table_width,
             "zone and length alone": lambda s: s.by_zone_alone, "output known": lambda s: s.by_output}
    for sport in ("bike", "run"):
        due = [r for r in rows if r.sport == sport and r.anchors and r.observed.day >= first]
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
            day, effort = s.row.observed.day, s.row.observed.effort
            last_day = max((r.observed.day for r in rows if r.sport == sport and r.observed.day < day), default=day)
            for group in (("zone", s.zone), (f"zone {s.zone}", "indoor" if effort.indoor else "outdoor"),
                          ("quarter", f"Q{(day.month + 2) // 3}"),
                          ("days since the sport's last stretch", _bin((day - last_day).days, (4, 8, 15), " days")),
                          *s.row.groups):
                cells.setdefault(group, []).append(s)
                if effort.indoor and s.zone == own_hr.ZONE and group[0] in ("session minute", "order", "written"):
                    cells.setdefault((f"{s.zone} indoors, {group[0]}", group[1]), []).append(s)
        for zone in sorted({s.zone for s in mine}):
            for place, indoor in (("indoors", True), ("outdoors", False)):
                held = [s.row for s in mine if s.zone == zone and s.row.observed.effort.indoor is indoor]
                if held:
                    print(f"  longest in {zone} {place}: {max(r.seconds for r in held) / 60:.1f} min, ending no later "
                          f"than minute {max(_end_minute(r) for r in held):.1f}")
        for (name, value), members in sorted(cells.items()):
            _line(f"{name} {value}, zone known", backtest.compare(members, sides["zone known"]))
            _line(f"{name} {value}, output known", backtest.compare(members, sides["output known"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("read", "score"))
    parser.add_argument("history", type=Path)
    parser.add_argument("first", type=dt.date.fromisoformat, nargs="?", help="score: the first day scored")
    args = parser.parse_args()
    if args.command == "read":
        _read(args.history)
    elif args.first is None:
        parser.error("score needs the first day to score")
    else:
        _score(args.history, args.first)


if __name__ == "__main__":
    main()
