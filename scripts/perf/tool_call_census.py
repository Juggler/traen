"""How long the plugin's tool calls take on production: per tool, the calls, their outcomes and
their duration percentiles, read from the call record (``tool_calls``, ``traen.app.mcp.calls``).
The code-quality project's speed piece (WORKLOG D179) reads it before and after each change, so a
speed claim stands on production's own numbers.

It reads over the censuses' one read-only connection (``scripts/census_db.py``, which says why
each of its rules holds): the read-only role, every transaction READ ONLY and checked, each athlete
in its own transaction inside ``use_athlete`` so RLS scopes every query.

**Which tools a write follows** (``writes``): for each of the plugin's write tools, its answered
calls and, per tool, how many of them followed an answered call of it within ``--before`` minutes.
That is the third question the owner's principle asks of a change to the plugin, which tools Claude
actually calls (``AGENTS.md``, "The MCP surface"): whether a draft audit or a load read comes before
a session write, for example. Only the plugin's calls count (``caller`` ``mcp``).

**Which refusals** (``refusals``): per tool and caller, the refused calls by outcome and refusal
code (``tool_calls.refusal_code``, ``traen.app.mcp.calls.refusal_code_of``): how often a write is
refused for a stale brief, a stale base revision, the past/done guard, ``STRUCTURE_IN_PROSE``, a busy
lock or invalid arguments. A row stored before the code was kept (migration ``a7d3f9c2e614``) reads
``null``.

**Nothing but structure is printed.** ``tool_calls`` holds no text (its model says so): a tool's
name, a duration, an outcome, a refusal's code and a caller. Athletes are numbered in id order, never named; a
failure prints its exception type and SQLSTATE and exits 2.

Run (from a checkout, in the deployment's zone; the URL is fetched from Secret Manager with the
operator's key by ``--from-secret``, or read from ``TRAEN_CENSUS_DSN``, and never echoed):
  TZ=Europe/Copenhagen PYTHONIOENCODING=utf-8 python scripts/perf/tool_call_census.py --from-secret [--days 30]
  (``--before 60``: the minutes before a write that ``writes`` reads)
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


#: The plugin's write tools, whose calls ``writes`` reads the calls before.
WRITE_TOOLS = ("put_sessions", "put_plan_items", "plan_revert")

# The athlete's own plugin calls over the window, oldest first: RLS scopes it.
CALLS_SQL = sa.text(
    "select tool, called_at, outcome from tool_calls where called_at >= :since and caller = 'mcp' order by called_at"
)


def write_contexts(calls: list[tuple[str, dt.datetime, str]], before: dt.timedelta) -> dict:
    """For each write tool with an answered call: ``{calls, preceded_by: {tool: n}}``, where ``n``
    counts its answered calls that followed an answered call of ``tool`` within ``before``. ``calls``
    is ``(tool, called_at, outcome)``, oldest first; a refused or failed call is never read, so it
    precedes nothing and counts as no write."""
    answered = [(tool, at) for tool, at, outcome in calls if outcome == "ok"]
    out: dict[str, dict] = {}
    for index, (tool, at) in enumerate(answered):
        if tool not in WRITE_TOOLS:
            continue
        entry = out.setdefault(tool, {"calls": 0, "preceded_by": {}})
        entry["calls"] += 1
        seen = {earlier for earlier, then in answered[:index] if at - before <= then <= at}
        for earlier in seen:
            entry["preceded_by"][earlier] = entry["preceded_by"].get(earlier, 0) + 1
    for entry in out.values():
        entry["preceded_by"] = dict(sorted(entry["preceded_by"].items(), key=lambda kv: (-kv[1], kv[0])))
    return out


def athlete_writes(session, since: dt.datetime, before: dt.timedelta) -> dict:
    """The athlete's :func:`write_contexts` since ``since``."""
    rows = [(row.tool, row.called_at, row.outcome) for row in session.execute(CALLS_SQL, {"since": since})]
    return write_contexts(rows, before)


# The athlete's refused calls over the window, one row per tool, caller, outcome and code: RLS scopes it.
REFUSALS_SQL = sa.text(
    "select tool, caller, outcome, refusal_code, count(*) as calls from tool_calls "
    "where called_at >= :since and outcome like 'refused%' group by tool, caller, outcome, refusal_code "
    "order by tool, caller, calls desc, outcome, refusal_code nulls first"
)


def athlete_refusals(session, since: dt.datetime) -> list[dict]:
    """The athlete's refused calls since ``since``, counted by tool, caller, outcome and refusal code
    (``null`` for a row stored before the code was kept)."""
    return [
        {"tool": row.tool, "caller": row.caller, "outcome": row.outcome, "refusal_code": row.refusal_code,
         "calls": row.calls}
        for row in session.execute(REFUSALS_SQL, {"since": since})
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
    parser.add_argument(
        "--before", type=int, default=60, help="minutes before a write that count as its context (default 60)"
    )
    args = parser.parse_args(argv)
    if args.from_secret:
        os.environ[CENSUS_DSN_ENV] = _read_only_url_from_secret()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=args.days)
    try:
        engine = read_only_engine(census_dsn())
        before = dt.timedelta(minutes=args.before)
        out = {
            "days": args.days,
            "since": since.isoformat(timespec="seconds"),
            "before_minutes": args.before,
            "athletes": [],
        }
        for number, athlete_id in enumerate(census_athletes(engine), start=1):
            with athlete_session(engine, athlete_id) as session:
                out["athletes"].append(
                    {
                        "athlete": number,
                        "tools": athlete_timings(session, since),
                        "writes": athlete_writes(session, since, before),
                        "refusals": athlete_refusals(session, since),
                    }
                )
    except Exception as exc:  # noqa: BLE001 - a census prints the failure's type and SQLSTATE only
        print(failure_line("tool-call census", exc), file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
