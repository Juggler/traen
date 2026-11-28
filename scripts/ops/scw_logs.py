"""Read traen's production logs from Scaleway Cockpit (milestone m002, ARCH-010).

    python scripts/ops/scw_logs.py --container --since 2h          # the app
    python scripts/ops/scw_logs.py --job mirror-sync --since 1d     # one Job's runs
    python scripts/ops/scw_logs.py '{resource_type="rdb_instance_postgresql"}' --since 30m
    python scripts/ops/scw_logs.py --labels --since 1d              # what can be queried
    python scripts/ops/scw_logs.py --container --since 2h --text    # for a person

It queries Cockpit's Loki over HTTPS, pages forward until the window or `--limit` is
exhausted, and prints the entries oldest first.

**One JSON object per entry, in the shape `scripts/perf/` already reads.** The entry's
own time comes first, as ISO-8601 UTC (`timestamp`), then the stream's resource labels,
then Cockpit's envelope. For a container or Job that envelope is
`{"stream", "resource_instance", "message"}`, where `message` is the process's own line;
a line that is not JSON is wrapped as `{"message": ...}`. `parse_sample` unwraps
`message`, and `sanitize_capture` takes the first ISO timestamp on a line, so a capture
made here sanitizes and checks exactly as a `fly logs --json` one did:

    python scripts/ops/scw_logs.py --container --since 1h > raw.log
    python scripts/perf/sanitize_capture.py raw.log > window.jsonl

**The token** is a Cockpit token scoped `read_only_logs`. `SCW_COCKPIT_TOKEN` supplies a
standing one. Otherwise the script mints a temporary token with the `scw` CLI's profile
and deletes it in `finally`, so no key outlives the read. The token is never printed.
`SCW_COCKPIT_LOGS_URL` names the Loki endpoint; without it, the project's Scaleway logs
data source is looked up.

Raw lines carry personal data (client IPs, request paths), as `fly logs` did. Read them,
and retain only what `sanitize_capture.py` keeps.

Tests: `tests/traen/scripts/test_scw_logs.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.infra.scw_cli import ScwError, json_out  # noqa: E402

TOKEN_ENV = "SCW_COCKPIT_TOKEN"
LOGS_URL_ENV = "SCW_COCKPIT_LOGS_URL"
#: Entries per request; Loki refuses more than its `max_entries_limit_per_query` (5000).
PAGE = 1000
#: The stream labels each entry carries in its output, and that `--labels` lists.
LABELS = ("resource_type", "resource_name", "job_definition_name")
_SINCE = re.compile(r"(\d+)([mhd])")
_UNIT_S = {"m": 60, "h": 3600, "d": 86400}

Entry = tuple[int, dict[str, str], str]


def since_ns(text: str, now_ns: int) -> int:
    """The start of a `30m` / `2h` / `7d` window ending at `now_ns`."""
    match = _SINCE.fullmatch(text)
    if not match:
        raise argparse.ArgumentTypeError(f"--since takes <n>m, <n>h or <n>d, not {text!r}")
    return now_ns - int(match[1]) * _UNIT_S[match[2]] * 10**9


def query_for(args: argparse.Namespace) -> str:
    if args.container:
        return '{resource_type="serverless_container"}'
    if args.job:
        return '{resource_type="serverless_job", job_definition_name="%s"}' % args.job.replace('"', "")
    return args.query


def iso(ts_ns: int) -> str:
    seconds, nanos = divmod(ts_ns, 10**9)
    return dt.datetime.fromtimestamp(seconds, dt.UTC).strftime("%Y-%m-%dT%H:%M:%S") + f".{nanos:09d}Z"


def render(entry: Entry, *, text: bool = False) -> str:
    """One output line for one Loki entry."""
    ts_ns, labels, line = entry
    try:
        body = json.loads(line)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {"message": line}
    if text:
        # A container's stream names its resource; a Job's names its definition instead.
        source = labels.get("resource_name") or labels.get("job_definition_name") or "-"
        return f"{iso(ts_ns)} {source} {body.get('message', line)}"
    row: dict[str, object] = {"timestamp": iso(ts_ns)}
    row.update((key, labels[key]) for key in LABELS if key in labels)
    for key, value in body.items():  # a line's own field never displaces the entry's
        row[f"line_{key}" if key in row else key] = value
    return json.dumps(row, ensure_ascii=False)


def _identity(entry: Entry) -> tuple[int, str, str]:
    """A sortable, hashable key: time, then the stream's labels, then the line."""
    ts_ns, labels, line = entry
    return ts_ns, json.dumps(labels, sort_keys=True), line


def loki(client: httpx.Client, path: str, **params: object) -> object:
    """GET one Loki API path and return its `data`. A refusal stops with Loki's own reason.

    `data` is None when Loki leaves it out, as it does for a label with no values in the window.
    """
    response = client.get(path, params=params)
    if response.status_code != 200:
        raise SystemExit(f"scw_logs: Loki answered {response.status_code}: {response.text[:300]}")
    return response.json().get("data")


def entries(client: httpx.Client, query: str, start_ns: int, end_ns: int, limit: int) -> Iterator[Entry]:
    """Every entry of `query` in [start, end], oldest first, at most `limit`.

    Each page starts AT the previous page's last timestamp, not after it, so entries that
    share that nanosecond are not lost at a page boundary. The ones already yielded are
    skipped by identity. (A page made only of those would mean more than PAGE entries in
    one nanosecond; the read ends there.)
    """
    seen_at_boundary: set[tuple[int, str, str]] = set()
    yielded = 0
    while yielded < limit:
        data = loki(client, "/loki/api/v1/query_range", query=query, start=start_ns, end=end_ns, limit=PAGE,
                    direction="forward")
        page = sorted(
            ((int(ts), stream["stream"], line) for stream in data["result"] for ts, line in stream["values"]),
            key=_identity,
        )
        fresh = [e for e in page if _identity(e) not in seen_at_boundary]
        for entry in fresh[: limit - yielded]:
            yield entry
        yielded += len(fresh)
        if len(page) < PAGE or not fresh:
            return
        start_ns = page[-1][0]
        seen_at_boundary = {_identity(e) for e in page if e[0] == start_ns}


def logs_url() -> str:
    if os.environ.get(LOGS_URL_ENV):
        return os.environ[LOGS_URL_ENV]
    sources = json_out("cockpit", "data-source", "list")
    if isinstance(sources, dict):
        sources = sources.get("data_sources", [])
    for source in sources:
        if source.get("type") == "logs" and source.get("origin") == "scaleway":
            return source["url"]
    raise SystemExit("scw_logs: this project's Cockpit has no Scaleway logs data source")


@contextmanager
def read_token() -> Iterator[str]:
    """`SCW_COCKPIT_TOKEN`, else a temporary `read_only_logs` token, deleted on the way out."""
    standing = os.environ.get(TOKEN_ENV)
    if standing:
        yield standing
        return
    token = json_out("cockpit", "token", "create", f"name=scw-logs-{int(time.time())}", "token-scopes.0=read_only_logs")
    try:
        yield token["secret_key"]
    finally:
        try:
            json_out("cockpit", "token", "delete", token["id"])
        except ScwError:
            print(f"scw_logs: WARNING the temporary token {token['id']} was not deleted; delete it by hand",
                  file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Read traen's logs from Scaleway Cockpit (Loki).")
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("query", nargs="?", help="a LogQL query")
    what.add_argument("--container", action="store_true", help="the app container's lines")
    what.add_argument("--job", metavar="NAME", help="one Job definition's lines, e.g. mirror-sync")
    what.add_argument("--labels", action="store_true", help="list the queryable label values")
    ap.add_argument("--since", default="1h", help="window length: <n>m, <n>h or <n>d (default 1h)")
    ap.add_argument("--limit", type=int, default=5000, help="at most this many entries (default 5000)")
    ap.add_argument("--text", action="store_true", help="print '<time> <resource> <line>' for a person")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # a redirect on Windows would default to cp1252
    end_ns = time.time_ns()
    try:
        start_ns = since_ns(args.since, end_ns)
    except argparse.ArgumentTypeError as exc:
        ap.error(str(exc))
    try:
        url = logs_url()
        with read_token() as token, httpx.Client(
            base_url=url.rstrip("/"), headers={"Authorization": f"Bearer {token}"}, timeout=60
        ) as client:
            if args.labels:
                for label in LABELS:
                    values = loki(client, f"/loki/api/v1/label/{label}/values", start=start_ns, end=end_ns) or []
                    print(f"{label}: {', '.join(values) or '(none in the window)'}")
                return 0
            count = 0
            for entry in entries(client, query_for(args), start_ns, end_ns, args.limit):
                print(render(entry, text=args.text))
                count += 1
    except ScwError as exc:
        print(f"scw_logs: {exc}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"scw_logs: {type(exc).__name__} talking to Cockpit", file=sys.stderr)
        return 1
    print(f"scw_logs: {count} entries", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
