"""Time the plugin's tools in-process against the benchmark athlete (``bench_athlete.py``): the
code-quality project's speed piece (WORKLOG D179) measures every speed claim here, before and
after, on the same data and in the same conditions.

A call is timed as the call record times it on production (``traen.app.mcp.toolspec``'s
handler): the arguments validated against the tool's contract, the tool run as the athlete
under the ``mcp`` surface, its value serialised to JSON. Not timed: the bearer check, the
last-seen stamp and the record's own insert, which happen around it. The clock stands at noon
of the seed day on the athlete's calendar (:func:`clock`), so two runs of one tree print the
same JSON, and a change that should not move a tool's output can be held to that
(``--dump DIR`` writes each output, ``--compare DIR`` fails on any difference).

- **warm**: the median of ``--repeat`` calls in one process, after one untimed call;
- **cold**: the first call in a fresh process that has imported the app as ``traen serve``
  boots it (the call a conversation makes first after a deploy), median over ``--cold`` processes;
- **statements**: the SQL statements a warm call sends, counted on both engines.

``--profile TOOL`` prints where a warm call's time goes (cProfile, the top functions by
cumulative and by own time). Every tool timed is a read, so a run leaves the athlete as it was,
but ``--write``: it times ``put_plan_items`` as the athlete's Claude makes it after a brief (one
rule rewritten, a revision each call, :data:`WRITE_ITEM`), which changes the athlete's items, so
it runs only on a copy whose name ends ``_write`` (``createdb -T traen_bench traen_bench_write``), and two
runs' outputs compare (``--dump``, ``--compare``) when each ran on a fresh copy: the last write's
answer, with the write's own id left out.

Run (TZ pinned as in the deployment; the database is the benchmark's, ``bench_athlete.py``):
  TZ=Europe/Copenhagen DATABASE_URL=... APP_DATABASE_URL=... python scripts/perf/tool_bench.py \\
    [--tools a,b] [--repeat 5] [--cold 5] [--dump DIR | --compare DIR] [--profile TOOL] [--write]
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))  # the checkout: `scripts` is a package

from scripts.perf.bench_athlete import EMAIL, ZONE, require_local_bench_database  # noqa: E402

#: The tools timed by default, the opening read first, then by production's median.
DEFAULT_TOOLS = (
    "plan_brief", "athlete_overview", "list_interactions",
    "training_forecast", "thresholds", "session_context", "session_structure", "training_load", "week_review",
    "session_stats", "zone_distribution", "plan_audit",
    "plan_items", "plan_session", "plan_history", "recent_activities", "activity_detail", "plan_week", "wellness",
)

#: The item ``--write`` rewrites: the board's run restriction, whose text has numbers in it (so
#: the write prints the anchors a restated threshold is checked against), its ``limit`` turned
#: between two wordings so that every call lands a revision.
WRITE_ITEM = "i_galrulerest1"
WRITE_LIMITS = ("Flat or uphill only, no repeat over 3 minutes.", "Flat or uphill only.")


class Context:
    """What a call's arguments name: the benchmark athlete's latest planned sweet-spot ride."""

    def __init__(self) -> None:
        from sqlalchemy import select

        from traen.db.context import use_athlete
        from traen.db.models import ActivityResult, RawActivity, SportType
        from traen.db.session import open_session
        from traen.db.tenancy import resolve_athlete_id

        with use_athlete(resolve_athlete_id(EMAIL)), open_session() as s:
            self.ride_key = s.execute(
                select(RawActivity.provider_activity_id)
                .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
                .where(ActivityResult.sport_type == SportType.BIKE, ActivityResult.planned_session_id.is_not(None),
                       ActivityResult.session_intent["structure"].as_string() == "long_intervals")
                .order_by(ActivityResult.started_at.desc()).limit(1)
            ).scalar_one()


def calls(ctx: Context) -> dict[str, dict]:
    """Each tool's arguments, as the athlete's Claude would send them."""
    from tests.traen.e2e.gallery_seed import TODAY_RUN

    return {
        "plan_brief": {}, "athlete_overview": {}, "list_interactions": {}, "training_forecast": {},
        "thresholds": {}, "training_load": {}, "week_review": {}, "zone_distribution": {}, "plan_audit": {},
        "session_context": {"activity_key": ctx.ride_key},
        "session_structure": {"activity_key": ctx.ride_key},
        "session_stats": {"activity_key": ctx.ride_key, "segments": ["rep:1", "rep:2", "rep:3"],
                          "channels": ["power", "hr"], "stats": ["mean", "sd", "slope_per_min", "time_in_band"]},
        "activity_detail": {"activity_key": ctx.ride_key},
        "plan_items": {"kind": "rule"}, "plan_session": {"session_id": TODAY_RUN},
        "plan_history": {"session_id": TODAY_RUN},
        "recent_activities": {}, "plan_week": {}, "wellness": {}, "sync_status": {},
    }


def seed_day() -> dt.date:
    """The day the athlete was seeded: the board's "today" run is dated on it."""
    from tests.traen.e2e.gallery_seed import TODAY_RUN
    from traen.db.context import use_athlete
    from traen.db.scoped import get_plan_session
    from traen.db.session import open_session
    from traen.db.tenancy import resolve_athlete_id
    from traen.plan.dates import session_date

    with use_athlete(resolve_athlete_id(EMAIL)), open_session() as s:
        row = get_plan_session(s, TODAY_RUN)
        return session_date(row.iso_week, row.day)


@contextlib.contextmanager
def clock(day: dt.date):
    """The wall clock held at noon of ``day`` on the athlete's calendar (``perf_counter`` runs on)."""
    import time_machine

    from traen.timezone import zone_from_name

    noon = dt.datetime.combine(day, dt.time(12), tzinfo=zone_from_name(ZONE))
    with time_machine.travel(noon, tick=False):
        yield


class Counter:
    """The SQL statements sent on the app's two engines."""

    def __init__(self) -> None:
        from sqlalchemy import event

        from traen.db.session import get_engine, get_side_engine

        self.n = 0
        for engine in (get_engine(), get_side_engine()):
            event.listen(engine, "before_cursor_execute", self._count)

    def _count(self, *_args) -> None:
        self.n += 1


def run_one(name: str, args: dict) -> str:
    """One call as the handler runs it: validated, scoped, serialised; a refusal is its text."""
    from traen.app.mcp.toolspec import served_json, tool_error_text, validated_arguments
    from traen.app.surface import use_tool_caller
    from traen.db.tenancy import use_subject

    fn = _tool(name)
    kwargs = validated_arguments(fn, args)
    try:
        with use_subject(EMAIL), use_tool_caller("mcp"):
            value = fn(**kwargs)
    except Exception as exc:  # noqa: BLE001 - as the handler answers it
        return json.dumps(tool_error_text(name, exc))
    return served_json(value)


def _tool(name: str):
    from traen.app import tools

    found = dict(tools.iter_tools()) | dict(tools.iter_optional_tools())
    return found[name]


def write_args(n: int) -> dict:
    """The ``n``-th rewrite of :data:`WRITE_ITEM`: its brief and its read first, as the athlete's
    Claude makes them (untimed)."""
    import yaml

    from traen.app import tools
    from traen.app.surface import use_tool_caller
    from traen.db.tenancy import use_subject

    with use_subject(EMAIL), use_tool_caller("mcp"):
        token = tools.plan_brief()["brief_token"]
        (item,) = tools.plan_items(ids=[WRITE_ITEM])["items"]
    content = yaml.safe_load(item["item_yaml"]) | {"limit": WRITE_LIMITS[n % 2]}
    return {"items": [{"item_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": item["base_revision"]}],
            "brief": token, "reason": "Benchmark rewrite."}


def write(repeat: int, day: dt.date) -> dict[str, dict]:
    """``put_plan_items`` timed as :func:`warm` times a read: one untimed write, then ``repeat``."""
    counter = Counter()
    times, statements, output = [], 0, ""
    with clock(day):
        for n in range(repeat + 1):
            args = write_args(n)
            before = counter.n
            started = time.perf_counter()
            output = run_one("put_plan_items", args)
            elapsed = (time.perf_counter() - started) * 1000
            statements = counter.n - before
            if json.loads(output)["items"][0]["status"] != "updated":
                raise SystemExit(f"the benchmark write landed nothing: {output}")
            if n:
                times.append(elapsed)
    held = json.loads(output) | {"write_id": "<write_id>"}
    return {"put_plan_items": {"warm_ms": statistics.median(times), "warm_min_ms": min(times), "statements": statements,
                               "samples_ms": [round(t, 1) for t in times], "output": json.dumps(held)}}


def boot() -> None:
    """What a fresh process holds before its first tool call: the app ``traen serve`` builds."""
    from traen.app.server import build_app

    build_app()


def warm(names: list[str], repeat: int, day: dt.date) -> dict[str, dict]:
    ctx = Context()
    args = calls(ctx)
    counter = Counter()
    out: dict[str, dict] = {}
    with clock(day):
        for name in names:
            run_one(name, args[name])  # untimed: the process is warm for this tool
            times = []
            output = ""
            for _ in range(repeat):
                before = counter.n
                started = time.perf_counter()
                output = run_one(name, args[name])
                times.append((time.perf_counter() - started) * 1000)
                statements = counter.n - before
            out[name] = {"warm_ms": statistics.median(times), "warm_min_ms": min(times), "statements": statements,
                         "samples_ms": [round(t, 1) for t in times], "output": output}
    return out


def cold_child(name: str, day: dt.date) -> None:
    """In a fresh process: boot, then time the first call (printed as JSON for the parent)."""
    boot()
    ctx = Context()
    args = calls(ctx)[name]
    with clock(day):
        started = time.perf_counter()
        run_one(name, args)
        print(json.dumps({"cold_ms": (time.perf_counter() - started) * 1000}))


def cold(names: list[str], processes: int, day: dt.date) -> dict[str, list[float]]:
    """Each tool's first call in ``processes`` fresh processes, one sample each."""
    out = {}
    for name in names:
        samples = []
        for _ in range(processes):
            done = subprocess.run(
                [sys.executable, __file__, "--cold-child", name, "--day", day.isoformat()],
                capture_output=True, text=True, check=True, env=os.environ | {"TRAEN_LOG_LEVEL": "WARNING"},
            )
            samples.append(round(json.loads(done.stdout.strip().splitlines()[-1])["cold_ms"], 1))
        out[name] = samples
    return out


def profile(name: str, day: dt.date, repeat: int, top: int) -> None:
    import cProfile
    import pstats

    ctx = Context()
    args = calls(ctx)[name]
    with clock(day):
        run_one(name, args)
        profiler = cProfile.Profile()
        profiler.enable()
        for _ in range(repeat):
            run_one(name, args)
        profiler.disable()
    stats = pstats.Stats(profiler)
    stats.sort_stats("cumulative").print_stats(top)
    stats.sort_stats("tottime").print_stats(top)


def compare(results: dict[str, dict], baseline: Path) -> list[str]:
    """The tools whose output differs from the one stored in ``baseline``."""
    differ = []
    for name, result in results.items():
        stored = baseline / f"{name}.json"
        if not stored.exists():
            differ.append(f"{name}: no baseline")
        elif json.loads(stored.read_text()) != json.loads(result["output"]):
            differ.append(name)
    return differ


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tools", default=",".join(DEFAULT_TOOLS), help="comma-separated tool names")
    parser.add_argument("--repeat", type=int, default=5, help="warm calls per tool (default 5)")
    parser.add_argument("--cold", type=int, default=0, help="fresh processes per tool for the cold call (default 0)")
    parser.add_argument("--cold-tools", help="the tools the cold call is timed for (default: every tool timed)")
    parser.add_argument("--dump", type=Path, help="write each tool's output to DIR/<tool>.json")
    parser.add_argument("--compare", type=Path, help="fail if an output differs from DIR/<tool>.json")
    parser.add_argument("--profile", help="profile this tool's warm calls instead")
    parser.add_argument("--write", action="store_true", help="time put_plan_items instead (on a copy: it writes)")
    parser.add_argument("--top", type=int, default=40, help="functions the profile prints (default 40)")
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    parser.add_argument("--cold-child", help=argparse.SUPPRESS)
    parser.add_argument("--day", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    require_local_bench_database(throwaway=args.write)
    if args.cold_child:
        cold_child(args.cold_child, dt.date.fromisoformat(args.day))
        return 0
    boot()
    day = seed_day()
    if args.profile:
        profile(args.profile, day, args.repeat, args.top)
        return 0
    if args.write and args.cold:
        parser.error("--write times warm calls only")
    names = [name.strip() for name in args.tools.split(",") if name.strip()]
    results = write(args.repeat, day) if args.write else warm(names, args.repeat, day)
    if args.cold:
        cold_names = [n.strip() for n in args.cold_tools.split(",")] if args.cold_tools else names
        for name, samples in cold(cold_names, args.cold, day).items():
            results[name] |= {"cold_ms": statistics.median(samples), "cold_samples_ms": samples}
    if args.dump:
        args.dump.mkdir(parents=True, exist_ok=True)
        for name, result in results.items():
            (args.dump / f"{name}.json").write_text(json.dumps(json.loads(result["output"]), indent=1, sort_keys=True))
    table = {name: {k: round(v, 1) if isinstance(v, float) else v for k, v in r.items() if k != "output"}
             for name, r in results.items()}
    if args.json:
        print(json.dumps({"seed_day": day.isoformat(), "repeat": args.repeat, "tools": table}, indent=1))
    else:
        print(f"seed day {day}, {args.repeat} warm calls each" + (f", {args.cold} cold processes" if args.cold else ""))
        print(f"{'tool':22} {'warm ms':>9} {'min ms':>8} {'cold ms':>9} {'statements':>11}")
        for name, r in table.items():
            print(f"{name:22} {r['warm_ms']:>9} {r['warm_min_ms']:>8} {r.get('cold_ms', ''):>9} {r['statements']:>11}")
    if args.compare:
        differ = compare(results, args.compare)
        if differ:
            print("output differs: " + ", ".join(differ), file=sys.stderr)
            return 1
        print(f"every output equals {args.compare}'s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
