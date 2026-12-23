"""Temporary, for part 0 of the power and pace curve: what re-marking the thresholds the owner typed in on
one day as ``manual_entry`` would change. Reads production on the read-only role and writes nothing there;
its files go to a folder outside the repository. Removed from the branch before it merges.

    python scripts/scratch/anchor_remark.py rows <day>
    python scripts/scratch/anchor_remark.py state <stored|manual> <day> <out.json>
    python scripts/scratch/anchor_remark.py dry <stored|manual> <day> <out.json>

``manual`` hands every reader the day's protocol-less ``protocol_test`` rows as ``manual_entry``, in memory.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
os.chdir(Path.home())  # never the repository's .env

from scripts.prod.traen_prod import secret_value  # noqa: E402

URL = secret_value("CLAUDE_READONLY_URL")
os.environ["DATABASE_URL"] = os.environ["APP_DATABASE_URL"] = URL
os.environ["TRAEN_REQUIRE_EXPLICIT_ATHLETE"] = "1"

import sqlalchemy as sa  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy.orm.attributes import set_committed_value  # noqa: E402

from scripts.census_db import athlete_session, census_athletes, failure_line, read_only_engine  # noqa: E402
from traen.analytics.threshold_state import candidates  # noqa: E402
from traen.analytics.threshold_state.models import CandidateSourceType, ProtocolQuality  # noqa: E402
from traen.db.models import ActivityResult, ThresholdAnchorCandidate  # noqa: E402

SPOT_DAYS = ("2026-04-10", "2026-04-20", "2026-06-01", "2026-07-15", "2026-08-10", "2026-09-15", "2026-10-15",
             "2026-11-15", "2026-12-23")


def typed_in(row, day: dt.date) -> bool:
    return (row.source_type is CandidateSourceType.PROTOCOL_TEST and row.source_date == day
            and not (row.evidence_ref or {}).get("test_protocol_id"))


def the_owner(engine):
    counts = []
    for athlete in census_athletes(engine):
        with athlete_session(engine, athlete) as session:
            counts.append((session.scalar(sa.select(sa.func.count()).select_from(ActivityResult)), athlete))
    return max(counts, key=lambda pair: pair[0])[1]


def rows(session, day: dt.date) -> None:
    held = session.execute(sa.select(ThresholdAnchorCandidate).order_by(
        ThresholdAnchorCandidate.sport, ThresholdAnchorCandidate.anchor_id, ThresholdAnchorCandidate.source_date,
    )).scalars().all()
    print("candidates by source:", dict(Counter(r.source_type.value for r in held)))
    print("protocol_test rows naming no protocol, by day:", dict(Counter(
        r.source_date.isoformat() for r in held if typed_in(r, r.source_date))))
    for r in held:
        ref = r.evidence_ref or {}
        print(r.source_date, r.sport.value, r.anchor_id.value, f"{r.value:g}", r.unit, r.source_type.value,
              r.protocol_quality.value, "protocol:", ref.get("test_protocol_id"), "self_reported:",
              ref.get("self_reported"), "via:", ref.get("declared_via"), "outlier:", r.outlier_status.value,
              "<- typed in that day" if typed_in(r, day) else "")


def as_manual(session, day: dt.date) -> None:
    chosen = {r.id: (r.sport, r.anchor_id, r.value, r.source_date)
              for r in session.execute(sa.select(ThresholdAnchorCandidate)).scalars() if typed_in(r, day)}
    session.expunge_all()
    print("read as manual_entry:", len(chosen), file=sys.stderr)

    def remark(target, *_):
        if target.id in chosen:
            set_committed_value(target, "source_type", CandidateSourceType.MANUAL_ENTRY)
            set_committed_value(target, "protocol_quality", ProtocolQuality.UNKNOWN)

    event.listen(ThresholdAnchorCandidate, "load", remark)
    event.listen(ThresholdAnchorCandidate, "refresh", remark)
    read = candidates._stored_cap_rows  # reads its columns, never the entity

    def without(db):
        left = list(chosen.values())
        kept = []
        for row in read(db):
            if row in left and row[3] == day:
                left.remove(row)
                continue
            kept.append(row)
        return kept

    candidates._stored_cap_rows = without


def state(session) -> dict:
    from traen.analytics.zones_view import get_current_training_zones, transform_anchors

    out = {}
    for text in SPOT_DAYS:
        day = dt.date.fromisoformat(text)
        zones = get_current_training_zones(session, as_of=day)
        out[text] = {
            "load anchors": {k: v.model_dump(mode="json") for k, v in transform_anchors(session, as_of=day).items()},
            "zones": {f"{sport.value} {metric.value}": z.model_dump(mode="json")
                      for (sport, metric), z in zones.items() if sport.value in ("run", "bike")},
        }
        session.expunge_all()
    return out


def main() -> None:
    what, *rest = sys.argv[1:]
    engine = read_only_engine(URL)
    try:
        owner = the_owner(engine)
        if what == "rows":
            with athlete_session(engine, owner) as session:
                rows(session, dt.date.fromisoformat(rest[0]))
            return
        side, day, out = rest[0], dt.date.fromisoformat(rest[1]), Path(rest[2]).resolve()
        if REPO in out.parents:
            raise SystemExit("write outside the repository")
        if side == "manual":
            with athlete_session(engine, owner) as session:
                as_manual(session, day)
        if what == "state":
            with athlete_session(engine, owner) as session:
                out.write_text(json.dumps(state(session), indent=1, default=str))
            return
        engine.dispose()
        from traen.db.context import use_athlete
        from traen.db.session import create_read_only_engine, session_scope
        from traen.sync.retransform_dry_run import retransform_dry_run

        engine = create_read_only_engine()
        with use_athlete(owner), session_scope(engine) as session:
            report = retransform_dry_run(session, since=day, detail=True)
        out.write_text(report.model_dump_json(indent=1))
    except SystemExit:
        raise
    except Exception as exc:
        raise SystemExit(failure_line(what, exc)) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
