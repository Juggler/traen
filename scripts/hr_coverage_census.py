"""BH-126's census: the stored Garmin runs and rides whose heart rate covers less than the HR
load's floor (``MIN_HR_COVERAGE``), or whose HR load a summary timer longer than the FIT rescales
(E-S177), with their load as stored and as the next transform stores it.
What the owner reviews before approving a retransform of those rows. Nothing here repairs anything.

The library is ``traen/sync/hr_coverage_census.py``; this file connects, scopes, calls and prints,
over the censuses' one read-only connection (``scripts/census_db.py``: the rules it keeps and the
role it connects as). A failure prints its exception type and SQLSTATE and exits 2; progress goes
to stderr as counts only.

The output is JSON keyed by athlete id: the floor, every stored run and ride with FIT records
by the tenth of its HR coverage (``none``: no reading at all, which the floor never touches), and
one row per activity below the floor (or rescaled above it) with its activity key, day, timer and HR minutes, coverage,
longest gap, and its load, basis and HR load as stored and as next transformed. The transform runs
in memory against the anchors in force on each activity's own day, as ``traen db retransform``
runs it. It parses every stored run and ride's FIT once, so expect minutes per athlete. The
change adds no migration, so it reads at the code's schema.

Run (Git Bash, from a checkout that carries the floor; the URL comes from the secret, never
echoed):
  TRAEN_CENSUS_DSN="$CLAUDE_READONLY_URL" TZ=Europe/Copenhagen \\
    PYTHONIOENCODING=utf-8 python scripts/hr_coverage_census.py [--athlete <uuid>]
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import sqlalchemy as sa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the checkout: `scripts` is a package

from scripts.census_db import (  # noqa: E402
    athlete_session,
    census_athletes,
    census_dsn,
    failure_line,
    read_only_engine,
)
from traen.sync.hr_coverage_census import hr_coverage_census  # noqa: E402


def _progress(athlete_id: uuid.UUID):
    def report(done: int, total: int) -> None:
        print(f"  {str(athlete_id)[:8]}: {done}/{total} runs and rides read", file=sys.stderr, flush=True)

    return report


def census_for(engine: sa.Engine, athlete_id: uuid.UUID) -> dict:
    """One athlete's census, in one read-only transaction scoped to that athlete, on their calendar."""
    with athlete_session(engine, athlete_id) as session:
        return hr_coverage_census(session, progress=_progress(athlete_id)).model_dump(mode="json")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--athlete", type=uuid.UUID, help="one athlete id (default: every athlete)")
    args = parser.parse_args()

    dsn = census_dsn()
    out: dict[str, dict] = {}
    try:
        engine = read_only_engine(dsn)
        try:
            athletes = [args.athlete] if args.athlete else census_athletes(engine)
            for athlete_id in athletes:
                out[str(athlete_id)] = census_for(engine, athlete_id)
        finally:
            engine.dispose()
    except Exception as exc:  # noqa: BLE001 — the type and SQLSTATE only: the text quotes the DSN
        print(failure_line("census", exc), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
