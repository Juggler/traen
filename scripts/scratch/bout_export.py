"""Temporary, for the bout rethink: the owner's recorded runs, rides and swims as numbers, written
OUTSIDE the repository, so the old and the new bout code can be run side by side offline.

Read only (``scripts.census_db``'s engine on the read-only role). One pickle per activity: the parsed
FIT without positions, the transform's inputs of its day, the listing's numbers (no title, notes or
place), the matched plan's structure with every name blanked, and the stored bouts and label.
Removed from the branch before it merges.

    python scripts/scratch/bout_export.py <out-dir> [--since 2019-01-01]
"""

from __future__ import annotations

import argparse
import datetime as dt
import pickle
import sys
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import sqlalchemy as sa  # noqa: E402
from sqlalchemy.orm import undefer  # noqa: E402

from scripts.census_db import athlete_session, census_athletes, failure_line, read_only_engine  # noqa: E402
from scripts.prod.traen_prod import secret_value  # noqa: E402

KEEP_TEXT = {"startTimeGMT", "startTimeLocal", "typeKey", "sport", "duration", "distance"}
DROP = {"activityName", "description", "locationName", "startLatitude", "startLongitude", "endLatitude",
        "endLongitude", "ownerDisplayName", "ownerFullName", "metadataDTO", "timeZoneUnitDTO"}
PLAN_TEXT = {"name", "description", "notes", "purpose", "title", "cues", "rationale", "instructions", "focus"}


def numbers(node):
    """The listing or detail with its numbers, its type and its start alone."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            low = key.lower()
            if key in DROP or "latitude" in low or "longitude" in low or "owner" in low or "url" in low:
                continue
            if isinstance(value, str) and key not in KEEP_TEXT:
                continue
            out[key] = numbers(value)
        return out
    if isinstance(node, list):
        return [numbers(v) for v in node if not isinstance(v, str)]
    return node


def nameless(node, key=None):
    if isinstance(node, dict):
        return {k: nameless(v, k) for k, v in node.items()}
    if isinstance(node, list):
        return [nameless(v, key) for v in node]
    return "x" if isinstance(node, str) and key in PLAN_TEXT else node


def plan_of(session, activity):
    from traen.analytics.session_analysis.subject import prescription_parts, resolve_planned
    from traen.timezone import athlete_day

    _s, entry, planned, _r, _w = resolve_planned(session, activity, athlete_day(activity.started_at))
    if planned is None:
        return None
    structure, info, sport = prescription_parts(planned)
    return {
        "sport": sport.value if sport else None, "structure": nameless(structure),
        "workout_type": info.get("workout_type"), "test_protocol_id": info.get("test_protocol_id"),
        "minutes": entry.duration_minutes if entry is not None else None,
    }


def one(session, service, raw_id):
    from traen.db.models import ActivityResult, RawActivity
    from traen.transformers.fit_parser import parse_fit

    raw = session.execute(
        sa.select(RawActivity).where(RawActivity.id == raw_id).options(undefer(RawActivity.fit_data))
    ).scalar_one()
    metrics, zone_sets = service.transform_inputs_for(raw)
    fit = parse_fit(raw.fit_data)
    for record in fit.records:
        record.position = None
    fit.device_infos = []
    activity = session.execute(
        sa.select(ActivityResult).where(ActivityResult.raw_activity_id == raw_id)
    ).scalars().one_or_none()
    stored = None
    plan = None
    if activity is not None:
        stored = {k: getattr(activity, k) for k in (
            "session_intent", "interval_analysis", "interval_summary", "hr_pace_decoupling", "load_score",
            "duration_minutes")}
        stored["sport"] = activity.sport_type.value
        try:
            plan = plan_of(session, activity)
        except Exception as exc:  # the plan is an extra here
            plan = {"failed": failure_line("the plan", exc)}
    return {
        "key": raw.provider_activity_id, "raw_data": numbers(raw.raw_data), "detail_data": numbers(raw.detail_data),
        "fit": fit, "metrics": dict(metrics), "zone_sets": list(zone_sets), "stored": stored, "plan": plan,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--since", type=dt.date.fromisoformat, default=dt.date(2019, 1, 1))
    args = parser.parse_args()
    out = args.out.resolve()
    if REPO in out.parents or out == REPO:
        raise SystemExit("write outside the repository")
    rows_dir = out / "rows"
    rows_dir.mkdir(parents=True, exist_ok=True)

    from traen.db.models import ActivityResult, RawActivity
    from traen.enums import SportType
    from traen.sync.service import SyncService

    engine = read_only_engine(secret_value("CLAUDE_READONLY_URL"))
    listing = (
        sa.select(RawActivity.id, ActivityResult.started_at)
        .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        .where(RawActivity.fit_data.is_not(None), ActivityResult.sport_type.in_(
            [SportType.RUN, SportType.BIKE, SportType.SWIM]))
        .where(ActivityResult.started_at >= dt.datetime.combine(args.since, dt.time(), dt.UTC))
        .order_by(ActivityResult.started_at.desc())
    )
    held: list[tuple] = []
    for athlete in census_athletes(engine):
        with athlete_session(engine, athlete) as session:
            rows = session.execute(listing).all()
        held.append((len(rows), athlete, rows))
    held.sort(key=lambda x: -x[0])
    # The owner's recordings and nobody else's: his are nearly all there are, or this stops.
    if len(held) > 1 and 10 * held[1][0] > held[0][0]:
        raise SystemExit("a second athlete holds more than a tenth as many recordings: whose are the owner's?")
    _, athlete, rows = held[0]
    print(f"{len(rows)} recordings", flush=True)
    todo = [r for r in rows if not (rows_dir / f"{r[0]}.pkl").exists()]
    failed, started, tries = 0, time.monotonic(), 0
    while todo and tries < 40:
        tries += 1
        try:
            lost = False
            while todo and not lost:  # a short transaction per 25, so a dropped link costs little
                with athlete_session(engine, athlete) as session:
                    service = SyncService(session)
                    for raw_id, _ in list(todo[:25]):
                        try:
                            row = one(session, service, raw_id)
                        except sa.exc.OperationalError as exc:
                            print(failure_line("a batch, tried again", exc), flush=True)
                            lost = True
                            break
                        except Exception as exc:
                            failed += 1
                            print(failure_line("one recording", exc), flush=True)
                            todo.pop(0)
                            continue
                        path = rows_dir / f"{raw_id}.pkl"
                        path.with_suffix(".tmp").write_bytes(pickle.dumps(row, protocol=5))
                        path.with_suffix(".tmp").replace(path)
                        todo.pop(0)
                        session.expunge_all()
                done = len(rows) - len(todo)
                print(f"{done}/{len(rows)} after {time.monotonic() - started:.0f} s", flush=True)
            if lost:
                engine.dispose()
                time.sleep(5)
        except Exception as exc:
            print(failure_line("a batch, tried again", exc), flush=True)
            engine.dispose()
            time.sleep(5)
    target = out / "bouts.tar.xz"
    with tarfile.open(target, "w:xz") as tar:
        tar.add(rows_dir, arcname="rows")
    print(f"done: {len(list(rows_dir.glob('*.pkl')))} written, {failed} failed, "
          f"{target.stat().st_size / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
