"""One call of ``query_training_data``: the snapshot, the query, the answer.

**One query at a time per process.** A snapshot build and a query each hold memory and a core for
up to seconds, so a module lock serializes calls; a call that cannot take it within
``LOCK_WAIT_SECONDS`` is refused as ``BUSY`` rather than queued.

**The answer** is ``{"note", "columns", "rows"}``, rows as lists in the column order. The note
opens with the athlete's today and zone, when the snapshot read the data and the last sync, and
how many rows came back; when one more row existed past ``max_rows`` it says more exist (it never
counts them). The whole answer, as ``/mcp`` serves it (JSON, characters as written), is at most
``MAX_ANSWER_CHARS``: past that the rows are cut at a row boundary and the note says so (rows past
the limit are never fetched). An answer with no rows adds every table's date span (``spans``) and
the columns of the tables whose columns it read (``QueryRows.read``; ``tables``).

**A refusal** (``CodedRefused``) is ``SQL_REFUSED`` (an operation the lockdown denies),
``SQL_ERROR`` (SQLite's own message), ``SQL_TIMEOUT``, ``SQL_MEMORY`` or ``BUSY``; the first four
carry the columns of the tables the query named, or the table list when it named none.

**Logging**: one ``training_query`` line per call, with the tables whose columns it read, rows, characters,
milliseconds and the refusal code; on a failure the SQL's length and the first 12 hex digits of
its SHA-256, never its text (a query can carry the athlete's words, and the app log keeps none).
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time

import structlog
from sqlalchemy.orm import Session

from traen.analytics.training_query.dictionary import TABLES, column_names
from traen.analytics.training_query.snapshot import ILLNESS_NOT_READ_NOTE, Snapshot, current_snapshot
from traen.analytics.training_query.sqlite_run import QueryFailure, run_isolated
from traen.refusal import CodedRefused

logger = structlog.get_logger(__name__)

MAX_ANSWER_CHARS = 40_000
LOCK_WAIT_SECONDS = 3.0

_LOCK = threading.Lock()
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: What the cut sentence costs the note at most, kept free when rows are cut.
_CUT_NOTE_ROOM = 160


def named_tables(sql: str) -> list[str]:
    """The snapshot tables the query's text names, in the dictionary's order."""
    words = {word.lower() for word in _WORD.findall(sql)}
    return [t.name for t in TABLES if t.name in words]


def _columns_of(names: list[str]) -> dict[str, list[str]]:
    return {name: column_names(name) for name in names}


def _served_chars(value: dict) -> int:
    """The answer's length as ``/mcp`` serves it (``toolspec.served_json``'s form, for the JSON
    values an answer holds)."""
    return len(json.dumps(value, ensure_ascii=False))


def query_training_data(session: Session, sql: str, max_rows: int) -> dict:
    """Answer one query over the athlete in scope's snapshot (the module docstring)."""
    started = time.perf_counter()
    if not _LOCK.acquire(timeout=LOCK_WAIT_SECONDS):
        _log(started, code="BUSY", sql=None)
        raise CodedRefused("BUSY", "another data query is running in this process; ask again in a moment")
    try:
        snapshot = current_snapshot(session)
        try:
            result = run_isolated(snapshot.data, sql, max_rows, MAX_ANSWER_CHARS)
        except QueryFailure as failure:
            _log(started, code=failure.code, sql=sql)
            raise CodedRefused(failure.code, _refusal_text(failure, sql)) from None
    finally:
        _LOCK.release()
    answer = _answer(snapshot, result.read, result.columns, result.rows, more=result.more, max_rows=max_rows)
    _log(started, code=None, sql=None, tables=sorted(result.read), rows=len(answer["rows"]),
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
        tail = f" More rows exist: aggregate in SQL, or raise max_rows (at most 2,000; it is {max_rows:,})."
    answer["note"] = f"{head}; {len(rows):,} rows.{tail}"
    if _served_chars(answer) <= MAX_ANSWER_CHARS:
        return answer
    # Cut at a row boundary: each row costs its JSON and the separator before it.
    budget = MAX_ANSWER_CHARS - _served_chars({**answer, "rows": []}) - _CUT_NOTE_ROOM
    kept = 0
    for row in rows:
        budget -= len(json.dumps(row, ensure_ascii=False)) + 2
        if budget < 0:
            break
        kept += 1
    answer["rows"] = rows[:kept]
    answer["note"] = (
        f"{head}; {kept:,} rows, cut at the {MAX_ANSWER_CHARS:,}-character limit of an answer (more rows "
        f"exist): select fewer columns or aggregate."
    )
    return answer


def _log(started: float, *, code: str | None, sql: str | None, tables: list[str] | None = None,
         rows: int | None = None, chars: int | None = None) -> None:
    fields: dict = {"ms": round((time.perf_counter() - started) * 1000), "error": code}
    if tables is not None:
        fields |= {"tables": tables, "rows": rows, "chars": chars}
    if sql is not None:
        fields |= {"sql_chars": len(sql), "sql_sha": hashlib.sha256(sql.encode()).hexdigest()[:12]}
    logger.info("training_query", **fields)

