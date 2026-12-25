"""How the plugin's tool calls go on production, read from the call record (``tool_calls``,
``traen.app.mcp.calls``): per tool, the calls, their outcomes and their duration percentiles; which
tools a write follows; the refusals; and where the athlete's Claude visibly struggles. The
code-quality project's speed piece (WORKLOG D179) reads the timings before and after each change, so
a speed claim stands on production's own numbers; the weekly confusion report reads the rest.

It reads over the censuses' one read-only connection (``scripts/census_db.py``, which says why
each of its rules holds): the read-only role, every transaction READ ONLY and checked, each athlete
in its own transaction inside ``use_athlete`` so RLS scopes every query.

**Which tools a write follows** (``writes``): for each of the plugin's write tools, its answered
calls and, per tool, how many of them followed an answered call of it within ``--before`` minutes.
That is the third question the owner's principle asks of a change to the plugin, which tools Claude
actually calls (``AGENTS.md``, "Product invariants"): whether a draft audit or a load read comes before
a session write, for example. Only the plugin's calls count (``caller`` ``mcp``).

**Which refusals** (``refusals``): per tool and caller, the refused calls by outcome and refusal
code (``tool_calls.refusal_code``, ``traen.app.mcp.calls.refusal_code_of``): how often a write is
refused for a stale brief, a stale base revision, the past/done guard, ``STRUCTURE_IN_PROSE``, a busy
lock or invalid arguments. A row stored before the code was kept (migration ``a7d3f9c2e614``) reads
``null``.

**Where Claude struggles** (``confusion``): read from the athlete's plugin calls (caller ``mcp``) of
the client families ``--family`` names (all by default; a row with no family reads ``unknown``), and
the section says per family what it counted. The record keeps per call only the tool, the time, the
outcome, the refusal code and the client: no argument, no result, no text. A development session reading
through the athlete's own connector has his client family and reference, so it counts as his Claude (D271:
the 2026-12-11 store audit is one visit of 368 ``plan_history`` calls). So a retry with changed
inputs shows only as a failed call followed by another call of the same tool, and a call to the wrong
tool does not show at all (another eval covers which tool Claude picks). Its parts:

- ``visits``: one family's consecutive calls with no gap over ``--gap`` minutes (default 30), a
  stand-in for a conversation: two conversations of one family at once read as one visit, and one
  paused for longer reads as two. Their count, and the median calls per visit.
- ``failures``: per tool, its refused calls by refusal code (by outcome where the code is null: a
  refusal stored before codes were kept) and its errors (code ``error``), beside the tool's calls.
- ``retries``: from each failed call (any ``refused*`` or ``error``) that is not itself a retry, the
  next call of the same tool in the same visit within ``RETRY_WINDOW`` (10 minutes) of it is its
  retry: answered, the failure recovered; failed again, the chain goes on from that call; none, it was
  abandoned. Per tool and the first failure's code: the failures, recovered, abandoned, the retries
  that failed again, and the median attempts it took to recover. Whether a retry changed its inputs
  cannot be seen, nor whether an abandoned write was done another way.
- ``skipped_reads``: per visit that made a plan write (any outcome: an attempt counts), whether each
  read the tool text asks for (``EXPECTED_READS``, which names where) was answered earlier in that
  visit, before the write's first call there. Per write, the visits with it and per read how many
  lacked it. A read in an earlier visit of the same conversation is not seen, and the skill asks for
  ``plan_audit`` only before a write that moves a week's dose, which the record cannot tell.
- ``repeats``: a tool called ``REPEAT_AT`` (3) or more times in one visit: per tool, the visits where
  it happened and the most calls in one. Paging, or reading several sessions, explains many a read;
  the record cannot tell those from a loop.
- ``unused``: published tools (``traen.app.tools.iter_tools``) with no counted call in the window.

**Nothing but structure is printed.** ``tool_calls`` holds no text (its model says so): a tool's
name, a duration, an outcome, a refusal's code and a caller. Athletes are numbered in id order, never
named; a failure prints its exception type and SQLSTATE and exits 2. ``--markdown`` prints the
confusion section alone as a readable report, for a page anyone may read (a GitHub job summary in a
public repository): athletes by number, the window as a count of days, tool names, codes, counts and
medians. Never a call's or a visit's time, which would show when the athlete talks to Claude.

Run (from a checkout, in the deployment's zone; the URL is fetched from Secret Manager with the
operator's key by ``--from-secret``, or read from ``TRAEN_CENSUS_DSN``, and never echoed):
  TZ=Europe/Copenhagen PYTHONIOENCODING=utf-8 python scripts/perf/tool_call_census.py --from-secret [--days 30]
  (``--before 60``: the minutes before a write that ``writes`` reads)
The weekly confusion report (``--gap 30``: the minutes that end a visit; ``--family claude-ai``,
repeatable: only those clients):
  TZ=Europe/Copenhagen PYTHONIOENCODING=utf-8 python scripts/perf/tool_call_census.py --from-secret --days 7 --markdown
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from pathlib import Path
from typing import NamedTuple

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
from traen.db.tool_call_models import TOOL_CALL_CLIENT_FAMILIES  # noqa: E402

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


#: The plugin's write tools, whose calls ``writes`` reads the calls before; also the plan writes
#: ``skipped_reads`` reads the calls before.
WRITE_TOOLS = ("put_sessions", "put_plan_items", "plan_revert")

#: What a plugin row with no client family reads as: the column allows one, though ``/mcp`` names a
#: family on every call it records (``traen.app.mcp.calls.mcp_client``).
NO_FAMILY = "unknown"
#: The families ``--family`` takes, in the order a report lists them.
FAMILIES = (*TOOL_CALL_CLIENT_FAMILIES, NO_FAMILY)


class Call(NamedTuple):
    """One plugin call as ``writes`` and ``confusion`` read it: no argument, no result, no text."""

    tool: str
    at: dt.datetime
    outcome: str
    refusal_code: str | None
    family: str


# The athlete's own plugin calls over the window, oldest first: RLS scopes it.
CALLS_SQL = sa.text(
    "select tool, called_at, outcome, refusal_code, client_family from tool_calls "
    "where called_at >= :since and caller = 'mcp' order by called_at"
)


def plugin_calls(session, since: dt.datetime) -> list[Call]:
    """The athlete's plugin calls since ``since``, oldest first."""
    return [
        Call(row.tool, row.called_at, row.outcome, row.refusal_code, row.client_family or NO_FAMILY)
        for row in session.execute(CALLS_SQL, {"since": since})
    ]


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


def athlete_writes(calls: Sequence[Call], before: dt.timedelta) -> dict:
    """The athlete's :func:`write_contexts` over their plugin calls."""
    return write_contexts([(call.tool, call.at, call.outcome) for call in calls], before)


# ── confusion: where Claude visibly struggles (the module docstring says what each part counts) ──

#: How soon after a failed call the next call of the same tool, in the same visit, is its retry.
RETRY_WINDOW = dt.timedelta(minutes=10)
#: A tool called this many times or more in one visit is a repeat.
REPEAT_AT = 3

#: The reads the tool text asks for before a plan write, one row per read: ``(read, the writes it
#: comes before)``. ``skipped_reads`` checks each against the write's first call in a visit.
EXPECTED_READS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # The skill (plugins/traen/skills/athlete-notes/SKILL.md), step 1: "Before you plan, review,
    # change or record training, read plan_brief, athlete_overview and list_interactions"; "Without plan_brief, do not
    # change the plan".
    ("plan_brief", WRITE_TOOLS),
    ("athlete_overview", WRITE_TOOLS),
    ("list_interactions", WRITE_TOOLS),
    # The skill, step 2: "Before a write that moves a week's dose, check the draft with plan_audit(draft=...)".
    ("plan_audit", ("put_sessions",)),
    # The skill, step 3: "Change only the items that change, several in one put_plan_items call, each from
    # plan_items' full read"; and
    # put_plan_items' definition: "the item's whole YAML with the base_revision plan_items returned".
    ("plan_items", ("put_plan_items",)),
    # read_authoring_contract's definition: the session YAML put_sessions takes and each item kind's YAML
    # put_plan_items takes, "Read it before your first write of either".
    ("read_authoring_contract", ("put_sessions", "put_plan_items")),
)


def reads_before(write: str) -> tuple[str, ...]:
    """The reads :data:`EXPECTED_READS` asks for before ``write``, in its order."""
    return tuple(read for read, writes in EXPECTED_READS if write in writes)


def _failed(call: Call) -> bool:
    return call.outcome != "ok"


def _code(call: Call) -> str:
    """A failed call's code: its refusal code, else its outcome (``error``, or a refusal stored
    before codes were kept)."""
    return call.refusal_code or call.outcome


def _median(values: Sequence[int]) -> int | float | None:
    if not values:
        return None
    middle = statistics.median(values)
    return int(middle) if float(middle).is_integer() else float(middle)


def visits(calls: Sequence[Call], gap: dt.timedelta) -> list[list[Call]]:
    """``calls`` (oldest first) as visits: one family's consecutive calls, a new visit after a gap of
    more than ``gap``. Calls of two families never share a visit, even interleaved. Ordered by each
    visit's first call."""
    runs: dict[str, list[list[Call]]] = {}
    for call in calls:
        family = runs.setdefault(call.family, [])
        if family and call.at - family[-1][-1].at <= gap:
            family[-1].append(call)
        else:
            family.append([call])
    return sorted((visit for family in runs.values() for visit in family), key=lambda visit: visit[0].at)


def failures(calls: Sequence[Call]) -> list[dict]:
    """Per tool and code, its failed calls (``failed``) beside all its calls (``of_calls``); the
    most failures first."""
    totals = Counter(call.tool for call in calls)
    failed = Counter((call.tool, _code(call)) for call in calls if _failed(call))
    return [
        {"tool": tool, "code": code, "failed": count, "of_calls": totals[tool]}
        for (tool, code), count in sorted(failed.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def retries(split: Sequence[Sequence[Call]], window: dt.timedelta = RETRY_WINDOW) -> list[dict]:
    """Per tool and first failure's code, how its failure chains ended: ``failures`` (chains),
    ``recovered``, ``abandoned``, ``failed_again`` (retries that failed too) and
    ``median_attempts`` (the retries a recovered chain took; ``None`` when none recovered). A chain
    starts at a failed call that is no retry of an earlier one; each hop is the next call of the same
    tool in the visit within ``window`` of the failed call before it. The most abandoned first."""
    found: dict[tuple[str, str], dict] = {}
    attempts: dict[tuple[str, str], list[int]] = {}
    for visit in split:
        chained: set[int] = set()
        for start, call in enumerate(visit):
            if not _failed(call) or start in chained:
                continue
            key = (call.tool, _code(call))
            entry = found.setdefault(key, {"tool": key[0], "code": key[1], "failures": 0, "recovered": 0,
                                           "abandoned": 0, "failed_again": 0})
            entry["failures"] += 1
            current, tries = start, 0
            while True:
                after = next((i for i in range(current + 1, len(visit)) if visit[i].tool == call.tool), None)
                if after is None or visit[after].at - visit[current].at > window:
                    entry["abandoned"] += 1
                    break
                chained.add(after)
                tries += 1
                if not _failed(visit[after]):
                    entry["recovered"] += 1
                    attempts.setdefault(key, []).append(tries)
                    break
                entry["failed_again"] += 1
                current = after
    rows = [{**entry, "median_attempts": _median(attempts.get(key, []))} for key, entry in found.items()]
    return sorted(rows, key=lambda row: (-row["abandoned"], -row["failures"], row["tool"], row["code"]))


def skipped_reads(split: Sequence[Sequence[Call]]) -> dict:
    """Per plan write made in some visit: ``{visits, lacking: {read: n}}``, ``n`` the visits whose
    first call of the write had no answered call of ``read`` before it in the visit (the reads of
    :func:`reads_before`, in its order)."""
    out: dict[str, dict] = {}
    for write in WRITE_TOOLS:
        lacking = dict.fromkeys(reads_before(write), 0)
        made = 0
        for visit in split:
            first = next((i for i, call in enumerate(visit) if call.tool == write), None)
            if first is None:
                continue
            made += 1
            answered = {call.tool for call in visit[:first] if not _failed(call)}
            for read in lacking:
                if read not in answered:
                    lacking[read] += 1
        if made:
            out[write] = {"visits": made, "lacking": lacking}
    return out


def repeats(split: Sequence[Sequence[Call]], at_least: int = REPEAT_AT) -> list[dict]:
    """Per tool called ``at_least`` times or more in one visit: the ``visits`` where it was and the
    ``most_calls`` in one. The most visits first."""
    found: dict[str, dict] = {}
    for visit in split:
        for tool, count in Counter(call.tool for call in visit).items():
            if count >= at_least:
                entry = found.setdefault(tool, {"tool": tool, "visits": 0, "most_calls": 0})
                entry["visits"] += 1
                entry["most_calls"] = max(entry["most_calls"], count)
    return sorted(found.values(), key=lambda row: (-row["visits"], -row["most_calls"], row["tool"]))


def unused(calls: Sequence[Call], published: Iterable[str]) -> list[str]:
    """The published tools with no call in ``calls``, by name."""
    return sorted(set(published) - {call.tool for call in calls})


def confusion(
    calls: Sequence[Call], *, gap: dt.timedelta, families: Collection[str] | None, published: Iterable[str]
) -> dict:
    """The ``confusion`` section over ``calls`` (one athlete's plugin calls, oldest first) of the
    client ``families`` (``None``: every family): per family the calls and visits it counted (each
    family named, or each one called when none is), then each part (the module docstring says what
    each counts and cannot see)."""
    counted = [call for call in calls if families is None or call.family in families]
    split = visits(counted, gap)
    present = families if families is not None else {call.family for call in counted}
    by_family = {}
    for family in (family for family in FAMILIES if family in present):
        sizes = [len(visit) for visit in split if visit[0].family == family]
        by_family[family] = {"calls": sum(sizes), "visits": len(sizes), "median_calls_per_visit": _median(sizes)}
    return {
        "families": by_family,
        "visits": {"count": len(split), "median_calls": _median([len(visit) for visit in split])},
        "failures": failures(counted),
        "retries": retries(split),
        "skipped_reads": skipped_reads(split),
        "repeats": repeats(split),
        "unused": unused(counted, published),
    }


def published_tools() -> list[str]:
    """The names ``/mcp`` publishes (``traen.app.tools.iter_tools``)."""
    from traen.app.tools import iter_tools  # noqa: PLC0415 - the tool registry, read only for ``unused``

    return [name for name, _ in iter_tools()]


# ── the Markdown report: structure and counts only, never a call's or a visit's time ──

#: The rows a Markdown table shows; the rest are counted in a line under it.
MARKDOWN_ROWS = 10


def _number(value: int | float | None) -> str:
    if value is None:
        return "n/a"
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    """A Markdown table of at most :data:`MARKDOWN_ROWS` rows (no lines for no rows): a string cell
    as it is, a number (or ``None``, a median of nothing) right-aligned."""
    if not rows:
        return []
    shown = rows[:MARKDOWN_ROWS]
    align = ["---" if isinstance(cell, str) else "---:" for cell in shown[0]]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(align) + " |"]
    lines += ["| " + " | ".join(c if isinstance(c, str) else _number(c) for c in row) + " |" for row in shown]
    if (hidden := len(rows) - len(shown)) > 0:
        lines += ["", f"And {hidden} more {'row' if hidden == 1 else 'rows'}."]
    return lines


def _part(title: str, meaning: str, body: list[str]) -> list[str]:
    """One confusion part: its title, the plain line on what it means, then its body or ``None.``"""
    return ["", f"#### {title}", "", meaning, "", *(body or ["None."])]


def _skipped_reads_body(made: dict) -> list[str]:
    """The visits with each write, then each read a write lacked, the most lacked first."""
    if not made:
        return []
    lacked = sorted(
        ((write, read, n, entry["visits"]) for write, entry in made.items() for read, n in entry["lacking"].items()
         if n),
        key=lambda row: (-row[2], WRITE_TOOLS.index(row[0]), reads_before(row[0]).index(row[1])),
    )
    made_line = "Visits with a write: " + ", ".join(f"`{w}` {e['visits']}" for w, e in made.items()) + "."
    table = _table(["write", "read it lacked", "visits without it", "of visits"],
                   [(f"`{w}`", f"`{r}`", n, of) for w, r, n, of in lacked])
    return [made_line, "", *(table or ["Every expected read came first."])]


def _athlete_markdown(number: int, report: dict) -> list[str]:
    """One athlete's confusion section: the calls and visits by family, then each part."""
    lines = ["", f"### Athlete {number}", ""]
    families = report["families"]
    if not report["visits"]["count"]:
        named = f" from {', '.join(families)}" if families else ""
        return [*lines, f"No plugin calls{named} in the window."]
    lines += _table(["family", "calls", "visits", "median calls per visit"],
                    [(family, c["calls"], c["visits"], c["median_calls_per_visit"]) for family, c in families.items()])
    lines += _part(
        "Failures",
        "Calls refused (by refusal code) or failed with an error (`error`), per tool, beside all its calls.",
        _table(["tool", "code", "failed", "of calls"],
               [(f"`{r['tool']}`", f"`{r['code']}`", r["failed"], r["of_calls"]) for r in report["failures"]]),
    )
    lines += _part(
        "Retries",
        "From each failure, the next call of the same tool in the same visit within "
        f"{int(RETRY_WINDOW.total_seconds() // 60)} minutes: recovered when it was answered, abandoned when none "
        "came; attempts count the retries a recovery took. Whether a retry changed its inputs cannot be seen.",
        _table(["tool", "first code", "failures", "abandoned", "recovered", "failed again", "median attempts"],
               [(f"`{r['tool']}`", f"`{r['code']}`", r["failures"], r["abandoned"], r["recovered"], r["failed_again"],
                 r["median_attempts"]) for r in report["retries"]]),
    )
    lines += _part(
        "Skipped reads",
        "Visits that wrote the plan (a refused attempt counts) without first reading, answered and in the same "
        "visit, what the tool text asks for. `plan_audit` is asked only before a write that moves a week's dose.",
        _skipped_reads_body(report["skipped_reads"]),
    )
    lines += _part(
        "Repeats",
        f"A tool called {REPEAT_AT} or more times in one visit. Paging or several sessions explain many a read; "
        "a write repeated is the one to look at.",
        _table(["tool", "visits", "most calls in one visit"],
               [(f"`{r['tool']}`", r["visits"], r["most_calls"]) for r in report["repeats"]]),
    )
    lines += _part("Unused", "Published tools with no call in the window.",
                   [", ".join(f"`{tool}`" for tool in report["unused"])] if report["unused"] else [])
    return lines


def markdown_report(out: dict) -> str:
    """The census's ``confusion`` sections as a Markdown report: per athlete number, the calls and
    visits by family, then each part, most telling first, with a line on what it means. It reads
    the window as its count of days (``out["since"]`` never) and prints no call's or visit's time,
    no id and no email."""
    families = ", ".join(out["families"]) if out["families"] else "all"
    lines = [
        f"## Tool-call confusion, the last {out['days']} {'day' if out['days'] == 1 else 'days'}",
        "",
        f"The plugin's calls (caller `mcp`), client families: {families}. A visit is one family's calls "
        f"with no gap over {out['gap_minutes']} minutes, a stand-in for a conversation. The record holds no "
        "arguments or results: a call to the wrong tool does not show here.",
    ]
    if not out["athletes"]:
        lines += ["", "No athletes."]
    for athlete in out["athletes"]:
        lines += _athlete_markdown(athlete["athlete"], athlete["confusion"])
    return "\n".join(lines) + "\n"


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
    parser.add_argument(
        "--gap", type=int, default=30, help="minutes without a call that end a visit, in confusion (default 30)"
    )
    parser.add_argument(
        "--family", action="append", choices=FAMILIES, help="count only this client family in confusion (repeatable)"
    )
    parser.add_argument("--markdown", action="store_true", help="print the confusion report as Markdown, not JSON")
    args = parser.parse_args(argv)
    if args.gap < 1:
        parser.error("--gap is at least 1 minute")
    if args.from_secret:
        os.environ[CENSUS_DSN_ENV] = _read_only_url_from_secret()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=args.days)
    families = [family for family in FAMILIES if family in args.family] if args.family else None
    published = published_tools()
    engine = None
    try:
        engine = read_only_engine(census_dsn())
        before = dt.timedelta(minutes=args.before)
        gap = dt.timedelta(minutes=args.gap)
        out = {
            "days": args.days,
            "since": since.isoformat(timespec="seconds"),
            "before_minutes": args.before,
            "gap_minutes": args.gap,
            "families": families,
            "athletes": [],
        }
        for number, athlete_id in enumerate(census_athletes(engine), start=1):
            with athlete_session(engine, athlete_id) as session:
                calls = plugin_calls(session, since)
                out["athletes"].append(
                    {
                        "athlete": number,
                        "tools": athlete_timings(session, since),
                        "writes": athlete_writes(calls, before),
                        "refusals": athlete_refusals(session, since),
                        "confusion": confusion(calls, gap=gap, families=families, published=published),
                    }
                )
    except Exception as exc:  # noqa: BLE001 - a census prints the failure's type and SQLSTATE only
        print(failure_line("tool-call census", exc), file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()
    if args.markdown:
        sys.stdout.write(markdown_report(out))
    else:
        print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
