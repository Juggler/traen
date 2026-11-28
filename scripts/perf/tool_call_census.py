"""How long the plugin's tool calls take on production: per tool, the calls, their outcomes and
their duration percentiles, read from the call record (``tool_calls``, ``traen.app.mcp.calls``).
The code-quality project's speed piece (WORKLOG D179) reads it before and after each change, so a
speed claim stands on production's own numbers.

It reads over the censuses' one read-only connection (``scripts/census_db.py``, which says why
each of its rules holds): the read-only role, every transaction READ ONLY and checked, each athlete
in its own transaction inside ``use_athlete`` so RLS scopes every query.

**Nothing but structure is printed.** ``tool_calls`` holds no text (its model says so): a tool's
name, a duration, an outcome and a caller. Athletes are numbered in id order, never named; a
failure prints its exception type and SQLSTATE and exits 2.

Run (from a checkout, in the deployment's zone; the URL is fetched from Secret Manager with the
operator's key by ``--from-secret``, or read from ``TRAEN_CENSUS_DSN``, and never echoed):
  TZ=Europe/Copenhagen PYTHONIOENCODING=utf-8 python scripts/perf/tool_call_census.py --from-secret [--days 30]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

import sqlalchemy as sa

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))  # the checkout: `scripts` is a package

from scripts.census_db import (  # noqa: E402
    CENSUS_DSN_ENV,
    athlete_session,
    census_athletes,
    census_dsn,
    failure_line,
    read_only_engine,
)

# One row per tool and caller over the window: RLS scopes it to the athlete the session names.
TIMINGS_SQL = sa.text(
    "select tool, caller, count(*) as calls, "
    "count(*) filter (where outcome = 'ok') as ok, "
    "count(*) filter (where outcome = 'error') as errors, "
    "percentile_cont(0.5) within group (order by duration_ms) as p50, "
    "percentile_cont(0.95) within group (order by duration_ms) as p95, "
    "max(duration_ms) as max "
    "from tool_calls where called_at >= :since group by tool, caller order by tool, caller"
)


def athlete_timings(session, since: dt.datetime) -> list[dict]:
    """The athlete's call timings since ``since``, one dict per tool and caller."""
    return [
        {
            "tool": row.tool,
            "caller": row.caller,
            "calls": row.calls,
            "ok": row.ok,
            "errors": row.errors,
            "p50_ms": round(row.p50),
            "p95_ms": round(row.p95),
            "max_ms": row.max,
        }
        for row in session.execute(TIMINGS_SQL, {"since": since})
    ]


def _read_only_url_from_secret() -> str:
    """The read-only role's URL, fetched by ``scripts/prod/traen_prod.py``'s own reader (the
    operator's Scaleway key; ``CLAUDE_READONLY_URL``, never the app's role)."""
    from scripts.prod.traen_prod import database_url  # noqa: PLC0415

    return database_url(write=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--days", type=int, default=30, help="the window, in days back from now (default 30)")
    parser.add_argument("--from-secret", action="store_true", help="fetch the read-only URL from Secret Manager")
    args = parser.parse_args(argv)
    if args.from_secret:
        os.environ[CENSUS_DSN_ENV] = _read_only_url_from_secret()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=args.days)
    try:
        engine = read_only_engine(census_dsn())
        out = {"days": args.days, "since": since.isoformat(timespec="seconds"), "athletes": []}
        for number, athlete_id in enumerate(census_athletes(engine), start=1):
            with athlete_session(engine, athlete_id) as session:
                out["athletes"].append({"athlete": number, "tools": athlete_timings(session, since)})
    except Exception as exc:  # noqa: BLE001 - a census prints the failure's type and SQLSTATE only
        print(failure_line("tool-call census", exc), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
