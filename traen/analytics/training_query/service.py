"""One call of ``query_training_data``: the snapshot, the query, the answer.

**One query at a time per process.** A snapshot build and a query each hold memory and a core for
up to seconds, so a module lock serializes calls. A call that finds another running waits its turn
rather than cost Claude a second call: up to ``LOCK_WAIT_SECONDS``, and at most ``WAITING_MAX``
calls at once; past either, or once its caller has given up (the coach chat's Stop), it is refused as
``BUSY``. It waits before its session first reads, so a waiting call holds a worker thread and no
database connection.

**The answer** is ``{"note", "columns", "rows"}``, rows as lists in the column order. The note
opens with the athlete's today and zone, when the snapshot read the data and the last sync, and
how many rows came back; when one more row existed past ``max_rows`` it says more exist (it never
counts them) and, below ``MAX_ROWS``, that max_rows may be raised. The whole answer, as ``/mcp``
serves it (JSON, characters as written), is at most ``MAX_ANSWER_CHARS``: past that the rows are cut
at a row boundary and the note says so (rows past the limit are never fetched). An answer with no
rows adds every table's date span (``spans``) and the columns of the tables whose columns it read
(``QueryRows.read``; ``tables``).

**A refusal** (``CodedRefused``) is ``SQL_REFUSED`` (an operation the lockdown denies),
``SQL_ERROR`` (SQLite's own message, or the query's process dying without one), ``SQL_TIMEOUT``,
``SQL_MEMORY`` or ``BUSY``; the first four carry the columns of the tables the query named outside
its string literals and comments, or the table list when it named none.

**Logging**: one ``training_query`` line per call, with the tables whose columns it read, rows, characters,
milliseconds, how many of them it waited its turn (``waited_ms``) and the refusal code; on a failure
the SQL's length and the first 12 hex digits of its SHA-256, never its text (a query can carry the
athlete's words, and the app log keeps none).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable

import structlog
from sqlalchemy.orm import Session

from traen.analytics.training_query.dictionary import TABLES, column_names
from traen.analytics.training_query.snapshot import ILLNESS_NOT_READ_NOTE, Snapshot, current_snapshot
from traen.analytics.training_query.sqlite_run import MAX_ROWS, QueryFailure, row_chars, run_isolated
from traen.refusal import CodedRefused

logger = structlog.get_logger(__name__)

MAX_ANSWER_CHARS = 40_000
#: How long a call waits its turn, so that queries sent together are answered and not sent again. The
#: one running holds the lock for a snapshot build and a query's process (at most
#: ``sqlite_run.PROCESS_SECONDS``). Measured on the benchmark athlete (``scripts/perf/bench_athlete.py``)
#: on one core: 3.7 s with the snapshot to build, 0.9 s with it cached, and 12 calls sent at once were
#: all answered in 13.1 s.
LOCK_WAIT_SECONDS = 30.0
#: How often a waiting call looks whether its caller has given up.
LOOK_EVERY_SECONDS = 0.5
#: How many calls may wait at once. Each holds one of the app's 40 worker threads, which the dashboard's
#: routes share: past this many a call is refused at once, so queries never hold more than a third of them.
WAITING_MAX = 12

_LOCK = threading.Lock()
_PLACES = threading.BoundedSemaphore(WAITING_MAX)
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: A string literal (``''`` escapes a quote) or a comment, which name no table.
_NOT_A_NAME = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?(?:\*/|\Z)", re.DOTALL)
#: What the cut sentence costs the note at most, kept free when rows are cut.
_CUT_NOTE_ROOM = 160


def named_tables(sql: str) -> list[str]:
    """The snapshot tables the query's text names outside its string literals and comments, in the
    dictionary's order."""
    words = {word.lower() for word in _WORD.findall(_NOT_A_NAME.sub(" ", sql))}
    return [t.name for t in TABLES if t.name in words]


def _columns_of(names: list[str]) -> dict[str, list[str]]:
    return {name: column_names(name) for name in names}


def _served_chars(value: dict) -> int:
    """The answer's length as ``/mcp`` serves it (``toolspec.served_json``'s form, for the JSON
    values an answer holds)."""
    return len(json.dumps(value, ensure_ascii=False))


def _take_turn(given_up: Callable[[], bool]) -> bool:
    """Take the lock, in one of the waiting places while another query holds it; False when none is
    free, the wait ran out or the caller gave up."""
    if not _PLACES.acquire(blocking=False):
        return False
    try:
        until = time.monotonic() + LOCK_WAIT_SECONDS
        while (left := until - time.monotonic()) > 0 and not given_up():
            if _LOCK.acquire(timeout=min(left, LOOK_EVERY_SECONDS)):
                return True
        return False
    finally:
        _PLACES.release()


def query_training_data(session: Session, sql: str, max_rows: int, *, given_up: Callable[[], bool]) -> dict:
    """Answer one query over the athlete in scope's snapshot (the module docstring). ``given_up`` says whether
    the caller still wants the answer, and is asked only while the call waits its turn."""
    started = time.perf_counter()
    taken = _take_turn(given_up)
    waited = time.perf_counter() - started
    if not taken:
        _log(started, waited, code="BUSY", sql=None)
        raise CodedRefused("BUSY", "another data query is running in this process; ask again in a moment")
    try:
        snapshot = current_snapshot(session)
        try:
            result = run_isolated(snapshot.data, sql, max_rows, MAX_ANSWER_CHARS)
        except QueryFailure as failure:
            _log(started, waited, code=failure.code, sql=sql)
            raise CodedRefused(failure.code, _refusal_text(failure, sql)) from None
    finally:
        _LOCK.release()
    answer = _answer(snapshot, result.read, result.columns, result.rows, more=result.more, max_rows=max_rows)
    _log(started, waited, code=None, sql=None, tables=sorted(result.read), rows=len(answer["rows"]),
         chars=_served_chars(answer))
    return answer


def _refusal_text(failure: QueryFailure, sql: str) -> str:
    names = named_tables(sql)
    if names:
        columns = "; ".join(f"{name}: {', '.join(cols)}" for name, cols in _columns_of(names).items())
        return f"{failure.detail}. Columns — {columns}"
    pointer = "" if "data_dictionary" in failure.detail else " (data_dictionary describes each)"
    return f"{failure.detail}. Tables: {', '.join(t.name for t in TABLES)}{pointer}"


def _answer(snapshot: Snapshot, read: frozenset[str], columns: list[str], rows: list[list], *, more: bool,
            max_rows: int) -> dict:
    head = (
        f"today {snapshot.today.isoformat()} ({snapshot.zone}); data read {snapshot.read_at:%Y-%m-%d %H:%M}, "
        + (f"last sync {snapshot.last_sync:%Y-%m-%d %H:%M}" if snapshot.last_sync else "no sync on record")
        + (f"; {ILLNESS_NOT_READ_NOTE}" if snapshot.illness == "not_read" else "")
    )
    answer: dict = {"note": "", "columns": columns, "rows": rows}
    if not rows:
        answer["note"] = f"{head}; 0 rows."
        answer["spans"] = snapshot.spans
        answer["tables"] = _columns_of([t.name for t in TABLES if t.name in read])
        return answer
    tail = ""
    if more:
        raised = f", or raise max_rows (at most {MAX_ROWS:,}; it is {max_rows:,})" if max_rows < MAX_ROWS else ""
        tail = f" More rows exist: aggregate in SQL{raised}."
    answer["note"] = f"{head}; {len(rows):,} rows.{tail}"
    if _served_chars(answer) <= MAX_ANSWER_CHARS:
        return answer
    # Cut at a row boundary: each row costs its JSON and the separator before it.
    budget = MAX_ANSWER_CHARS - _served_chars({**answer, "rows": []}) - _CUT_NOTE_ROOM
    kept = 0
    for row in rows:
        budget -= row_chars(row)
        if budget < 0:
            break
        kept += 1
    answer["rows"] = rows[:kept]
    answer["note"] = (
        f"{head}; {kept:,} rows, cut at the {MAX_ANSWER_CHARS:,}-character limit of an answer (more rows "
        f"exist): select fewer columns or aggregate."
    )
    return answer


def _log(started: float, waited: float, *, code: str | None, sql: str | None, tables: list[str] | None = None,
         rows: int | None = None, chars: int | None = None) -> None:
    fields: dict = {"ms": round((time.perf_counter() - started) * 1000), "waited_ms": round(waited * 1000),
                    "error": code}
    if tables is not None:
        fields |= {"tables": tables, "rows": rows, "chars": chars}
    if sql is not None:
        # surrogatepass: a statement holding a lone surrogate is refused, and still logged by its digest.
        digest = hashlib.sha256(sql.encode("utf-8", "surrogatepass")).hexdigest()[:12]
        fields |= {"sql_chars": len(sql), "sql_sha": digest}
    logger.info("training_query", **fields)

