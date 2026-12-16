"""One read-only query over a snapshot, in a process of its own, on a fresh in-memory SQLite
connection, locked down.

**Its own process** (:func:`run_isolated`, what the tool calls): the query runs in a child Python
process that gets the snapshot on its stdin and nothing else (no database URL, no secret in its
environment), held to ``PROCESS_MEMORY_BYTES`` of address space and killed once
``PROCESS_SECONDS`` of wall clock have passed. SQLite can spend many seconds preparing a hostile
statement (chained self-joining CTEs) where no progress handler or interrupt reaches it; the kill
does, and the memory a query took leaves with its process, so the app keeps neither the CPU nor the
memory of one query.

Every call deserializes the snapshot into its own ``:memory:`` connection, so a query never sees
another call's connection, another athlete's snapshot or the disk, and nothing it does outlives it.
Before the query runs (:func:`run_query`):

- **Defensive** (``SQLITE_DBCONFIG_DEFENSIVE``), as SQLite advises for untrusted SQL.

- **Read-only.** ``PRAGMA query_only = ON``, and temporary storage stays in memory
  (``temp_store = MEMORY``).
- **Limits** (``setlimit``): no attached database (``ATTACHED`` 0), a statement of at most
  ``MAX_SQL_CHARS`` characters (``SQL_LENGTH`` counts bytes, so it is set to four per character),
  a string or blob of at most ``MAX_VALUE_BYTES`` (``LENGTH``; an answer never carries a longer
  one), at most ``MAX_COLUMNS`` result columns (``COLUMN``), short LIKE patterns and few function
  arguments, no worker threads. SQLite's heap is held to ``HEAP_LIMIT_BYTES`` (``hard_heap_limit``,
  process-wide and only ever lowered, so it is set in the query's own process), so a query that
  would sort or group past it fails with ``SQL_MEMORY``.
- **Rows stop at the answer's size.** Rows are fetched one at a time, and fetching stops once
  their JSON passes ``max_chars`` (the answer's limit), so Python never holds more than an answer
  can carry plus one row.
- **The authorizer** allows a SELECT, a READ of a snapshot table or view (``TABLE_NAMES``) or of
  a CTE's own rows (a READ with no database), a recursive CTE, and a FUNCTION on
  ``ALLOWED_FUNCTIONS``: SQLite's core scalar, date, aggregate and window functions and the two
  added aggregates. It denies everything else: ATTACH, DETACH, PRAGMA
  (the pragma table-valued functions too), CREATE, INSERT, UPDATE, DELETE, a transaction,
  ``sqlite_master``/``sqlite_schema``, and every function off the list (``randomblob``,
  ``zeroblob``, ``load_extension``, the JSON and full-text ones). Extension loading is never
  enabled. The authorizer sees only what a statement reads column by column: a ``count(*)`` of
  ``sqlite_master`` or of the ``sqlite_stmt`` and ``json_each`` virtual tables passes it unseen,
  and reaches no more than the snapshot's own schema, the connection's own statements and the
  query's own literals, which hold nothing of anyone's.
- **One statement** of valid text (a lone surrogate is refused), opening with SELECT or WITH (after
  any comment); ``sqlite3`` refuses a second statement itself.
- **A deadline**: a progress handler stops the query once ``QUERY_SECONDS`` have passed, fetching
  included, and ``median()``/``stdev()`` check it on every value they take or give, since the
  handler does not run inside them (``SQL_TIMEOUT``).
- **median() and stdev()**, added as aggregate window functions, take at most
  ``MAX_AGGREGATE_VALUES`` values each and refuse beyond.

A failure raises :class:`QueryFailure` with a stable code; ``service`` words the refusal.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import re
import signal
import sqlite3
import statistics
import subprocess
import sys
import time
from typing import NamedTuple

from traen.analytics.training_query.dictionary import MAX_AGGREGATE_VALUES, TABLE_NAMES
from traen.refusal import CodedRefused

#: The most rows one query answers (the tool's ``max_rows``, at most).
MAX_ROWS = 2_000
QUERY_SECONDS = 5.0
MAX_SQL_CHARS = 10_000
MAX_VALUE_BYTES = 50_000
MAX_COLUMNS = 100
HEAP_LIMIT_BYTES = 128 * 1024 * 1024
#: The query's process: its wall clock, start and the snapshot's load included, and its address space.
PROCESS_SECONDS = QUERY_SECONDS + 2.0
PROCESS_MEMORY_BYTES = 512 * 1024 * 1024
#: The environment the query's process gets: enough to start Python, nothing of the app's.
_CHILD_ENV = ("PATH", "PYTHONPATH", "VIRTUAL_ENV", "LANG", "LC_ALL", "SYSTEMROOT")
#: Virtual-machine steps between two looks at the clock.
_PROGRESS_STEPS = 10_000

#: The functions a query may call: SQLite's core scalar, math, date, aggregate and window
#: functions, and the two added here. Not ``random``/``randomblob``/``zeroblob`` (output nobody
#: asked the data for), ``load_extension``, the ``sqlite_*`` introspection, ``changes`` and kin,
#: or the JSON, full-text, R-tree and geopoly families (the snapshot holds none of their data).
ALLOWED_FUNCTIONS: frozenset[str] = frozenset({
    # scalar
    "abs", "char", "coalesce", "concat", "concat_ws", "format", "glob", "hex", "if", "ifnull", "iif",
    "instr", "length", "like", "likelihood", "likely", "lower", "ltrim", "max", "min", "nullif",
    "octet_length", "printf", "quote", "replace", "round", "rtrim", "sign", "substr", "substring",
    "trim", "typeof", "unicode", "unlikely", "upper",
    # math
    "acos", "acosh", "asin", "asinh", "atan", "atan2", "atanh", "ceil", "ceiling", "cos", "cosh",
    "degrees", "exp", "floor", "ln", "log", "log10", "log2", "mod", "pi", "pow", "power", "radians",
    "sin", "sinh", "sqrt", "tan", "tanh", "trunc",
    # date and time
    "date", "time", "datetime", "julianday", "unixepoch", "strftime", "timediff", "current_date",
    "current_time", "current_timestamp",
    # aggregate
    "avg", "count", "group_concat", "string_agg", "sum", "total", "median", "stdev",
    # window
    "row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile", "lag", "lead",
    "first_value", "last_value", "nth_value",
})

#: Every code a :class:`QueryFailure` carries: the query's process answers with one of them.
QUERY_CODES = ("SQL_REFUSED", "SQL_ERROR", "SQL_TIMEOUT", "SQL_MEMORY")
_OUT_OF_MEMORY = "the query needed more memory than a query may use; aggregate in smaller steps or select fewer rows"

_RECURSIVE = getattr(sqlite3, "SQLITE_RECURSIVE", 33)

#: What a denied authorizer action is called in a refusal.
_ACTIONS: dict[int, str] = {
    sqlite3.SQLITE_ATTACH: "ATTACH", sqlite3.SQLITE_DETACH: "DETACH", sqlite3.SQLITE_PRAGMA: "PRAGMA",
    sqlite3.SQLITE_INSERT: "INSERT", sqlite3.SQLITE_UPDATE: "UPDATE", sqlite3.SQLITE_DELETE: "DELETE",
    sqlite3.SQLITE_TRANSACTION: "a transaction", sqlite3.SQLITE_SAVEPOINT: "a savepoint",
    sqlite3.SQLITE_ANALYZE: "ANALYZE", sqlite3.SQLITE_REINDEX: "REINDEX",
    sqlite3.SQLITE_ALTER_TABLE: "ALTER TABLE",
}

_LEADING_COMMENTS = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*", re.DOTALL)
_OPENING = re.compile(r"(?:select|with)\b", re.IGNORECASE)


class QueryFailure(CodedRefused):
    """A query that did not run to its rows: ``code`` is stable, ``detail`` SQLite's or ours.
    ``service`` re-raises it with the columns of the tables the query named."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(code, detail)
        self.detail = detail


class QueryRows(NamedTuple):
    columns: list[str]
    #: At most ``max_rows`` rows, each value int, float, str or None.
    rows: list[list]
    #: Whether a row existed past ``max_rows`` (one more is fetched, never counted further).
    more: bool
    #: The snapshot tables and views whose columns the query read: the authorizer sees columns, so a
    #: table only counted or tested for rows (``count(*)``, ``SELECT 1 FROM t``) is not listed.
    read: frozenset[str]


def row_chars(row: list) -> int:
    """What one row adds to an answer's JSON: the row and the separator before it."""
    return len(json.dumps(row, ensure_ascii=False)) + 2


class _Aggregate:
    """The values a ``median()`` or ``stdev()`` holds, kept sorted, at most ``MAX_AGGREGATE_VALUES``.

    Registered as a window function, so it also serves as a plain aggregate. Only a number counts:
    NULL and text are skipped, as ``avg()`` skips NULL."""

    def __init__(self) -> None:
        self.values: list[float] = []

    def step(self, value) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return
        if len(self.values) >= MAX_AGGREGATE_VALUES:
            raise OverflowError(f"at most {MAX_AGGREGATE_VALUES:,} values")
        bisect.insort(self.values, float(value))

    def inverse(self, value) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return
        at = bisect.bisect_left(self.values, float(value))
        if at < len(self.values) and self.values[at] == float(value):
            del self.values[at]

    def value(self):
        raise NotImplementedError

    def finalize(self):
        return self.value()


class _Median(_Aggregate):
    def value(self):
        return statistics.median(self.values) if self.values else None


class _Stdev(_Aggregate):
    def value(self):
        return statistics.stdev(self.values) if len(self.values) >= 2 else None


def _action_name(action: int) -> str:
    """A denied authorizer action as a refusal names it: SQLite numbers its CREATE actions 1-8 and
    29 (a virtual table), its DROP actions 10-17 and 30."""
    if action in _ACTIONS:
        return _ACTIONS[action]
    if 1 <= action <= 8 or action == 29:
        return "CREATE"
    if 10 <= action <= 17 or action == 30:
        return "DROP"
    return f"authorizer action {action}"


def authorizer(read: set[str], denied: list[str]):
    """The authorizer callback of one query: it records each snapshot table read into ``read`` and
    each denied operation, worded for the refusal, into ``denied``."""

    def authorize(action: int, arg1, arg2, database, _inner) -> int:
        if action == sqlite3.SQLITE_SELECT or action == _RECURSIVE:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            if database is None:
                # A table read for no column (counted, or tested for rows) comes with no database and no
                # column, whatever it is: a snapshot table, a CTE, sqlite_master, json_each. It reads no value.
                return sqlite3.SQLITE_OK
            if database == "main" and arg1 in TABLE_NAMES:
                read.add(arg1)
                return sqlite3.SQLITE_OK
            denied.append(f"reading {arg1}")
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            if (arg2 or "").lower() in ALLOWED_FUNCTIONS:
                return sqlite3.SQLITE_OK
            denied.append(f"the function {arg2}()")
            return sqlite3.SQLITE_DENY
        denied.append(_action_name(action))
        return sqlite3.SQLITE_DENY

    return authorize


def opens_as_a_query(sql: str) -> bool:
    """Whether ``sql`` opens with SELECT or WITH, after any whitespace and comments."""
    return _OPENING.match(sql, _LEADING_COMMENTS.match(sql).end()) is not None


def _value(value):
    """A SQLite value as JSON carries it: a float rounded to 6 decimals (NULL when not finite), a
    blob as hex text."""
    if isinstance(value, float):
        return round(value, 6) if math.isfinite(value) else None
    if isinstance(value, bytes):
        return value.hex()
    return value


def run_query(snapshot: bytes, sql: str, max_rows: int, max_chars: int | None = None) -> QueryRows:
    """Run ``sql`` over ``snapshot`` (``Connection.serialize()`` bytes) under the lockdown above,
    returning at most ``max_rows`` rows, and no more once their JSON passes ``max_chars``. Raises
    :class:`QueryFailure`."""
    if len(sql) > MAX_SQL_CHARS:
        raise QueryFailure("SQL_REFUSED", f"the statement is longer than {MAX_SQL_CHARS:,} characters")
    if not opens_as_a_query(sql):
        raise QueryFailure("SQL_REFUSED", "the statement must be one SELECT (or WITH … SELECT)")
    try:
        sql.encode()
    except UnicodeEncodeError:
        raise QueryFailure("SQL_REFUSED", "the statement is not valid text: it holds a lone surrogate") from None

    read: set[str] = set()
    denied: list[str] = []
    overflow: list[str] = []
    late: list[str] = []

    authorize = authorizer(read, denied)
    deadline = time.monotonic() + QUERY_SECONDS

    def past_deadline() -> int:
        return 1 if time.monotonic() > deadline else 0

    def in_time() -> None:
        if time.monotonic() > deadline:
            late.append("late")
            raise TimeoutError

    def counted(kind: type[_Aggregate], name: str) -> type[_Aggregate]:
        class Counted(kind):
            def step(self, value) -> None:
                in_time()
                try:
                    super().step(value)
                except OverflowError:
                    overflow.append(name)
                    raise

            def inverse(self, value) -> None:
                in_time()
                super().inverse(value)

            def value(self):
                in_time()
                return super().value()

        return Counted

    conn = sqlite3.connect(":memory:", isolation_level=None)
    try:
        conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        conn.deserialize(snapshot)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute(f"PRAGMA hard_heap_limit = {HEAP_LIMIT_BYTES}")
        conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 4 * MAX_SQL_CHARS)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        conn.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, MAX_COLUMNS)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 1_000)
        conn.setlimit(sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 32)
        conn.setlimit(sqlite3.SQLITE_LIMIT_WORKER_THREADS, 0)
        conn.create_window_function("median", 1, counted(_Median, "median"))
        conn.create_window_function("stdev", 1, counted(_Stdev, "stdev"))
        conn.set_authorizer(authorize)
        conn.set_progress_handler(past_deadline, _PROGRESS_STEPS)
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description or ()]
        rows: list[list] = []
        more = False
        size = 0
        for row in cursor:
            if len(rows) == max_rows:
                more = True
                break
            values = [_value(v) for v in row]
            rows.append(values)
            size += row_chars(values)
            if max_chars is not None and size > max_chars:
                break
    except MemoryError as exc:
        raise QueryFailure("SQL_MEMORY", _OUT_OF_MEMORY) from exc
    except sqlite3.Error as exc:
        raise _failure(exc, denied, overflow, late) from exc
    finally:
        conn.close()
    return QueryRows(columns=columns, rows=rows, more=more, read=frozenset(read))


def _failure(exc: sqlite3.Error, denied: list[str], overflow: list[str], late: list[str]) -> QueryFailure:
    """The :class:`QueryFailure` a SQLite error stands for."""
    message = str(exc)
    if denied:
        # The quiz (12-02) saw Claude reach for sqlite_master or PRAGMA to learn the columns: say
        # where they are, to a schema reader only.
        schema = any(d.startswith(("reading sqlite_", "reading pragma_")) for d in denied)
        return QueryFailure(
            "SQL_REFUSED",
            f"{', '.join(dict.fromkeys(denied))} is not allowed: a query reads the snapshot's tables "
            "with SQLite's core functions only" + ("; each table's columns are in data_dictionary" if schema else ""),
        )
    if overflow:
        return QueryFailure("SQL_REFUSED", f"{overflow[0]}() takes at most {MAX_AGGREGATE_VALUES:,} values")
    if message == "interrupted" or late:
        return QueryFailure("SQL_TIMEOUT", f"the query ran past {QUERY_SECONDS:g} s and was stopped")
    if isinstance(exc, sqlite3.ProgrammingError) and "one statement" in message:
        return QueryFailure("SQL_REFUSED", "one statement only")
    if isinstance(exc, sqlite3.DataError) and "too big" in message:
        return QueryFailure("SQL_MEMORY", f"a value grew past {MAX_VALUE_BYTES:,} bytes, more than an answer carries")
    return QueryFailure("SQL_ERROR", message)


def run_isolated(snapshot: bytes, sql: str, max_rows: int, max_chars: int | None = None) -> QueryRows:
    """:func:`run_query` in a process of its own (the module docstring): the same rows or the same
    :class:`QueryFailure`; ``SQL_TIMEOUT`` when the process was killed at ``PROCESS_SECONDS`` or ran
    out of CPU (the soft limit's ``SIGXCPU``), ``SQL_MEMORY`` when the kernel killed it (``SIGKILL``:
    the out-of-memory killer, the CPU limit having already ended a runaway query), and ``SQL_ERROR``
    when it died otherwise. A death is logged with the exit status alone."""
    header = json.dumps({"sql": sql, "max_rows": max_rows, "max_chars": max_chars}).encode() + b"\n"
    env = {name: os.environ[name] for name in _CHILD_ENV if name in os.environ}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "traen.analytics.training_query.sqlite_run"], input=header + snapshot,
            capture_output=True, timeout=PROCESS_SECONDS, env=env, check=False,
        )
    except subprocess.TimeoutExpired:
        raise QueryFailure("SQL_TIMEOUT", f"the query ran past {QUERY_SECONDS:g} s and was stopped") from None
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        import structlog  # here, not at the top: the query's process never pays for it

        # Never its stderr: a traceback can quote the query.
        structlog.get_logger(__name__).warning("training_query.process_failed", returncode=done.returncode)
        signalled = -done.returncode  # on POSIX, the signal that killed it; neither signal exists on Windows
        if signalled == getattr(signal, "SIGXCPU", None):
            raise QueryFailure("SQL_TIMEOUT", f"the query ran past {QUERY_SECONDS:g} s and was stopped")
        if signalled == getattr(signal, "SIGKILL", None):
            raise QueryFailure("SQL_MEMORY", _OUT_OF_MEMORY)
        raise QueryFailure("SQL_ERROR", "the query's process ended without an answer")
    if "code" in answer:
        code = answer["code"] if answer["code"] in QUERY_CODES else "SQL_ERROR"
        raise QueryFailure(code, answer["detail"])
    return QueryRows(columns=answer["columns"], rows=answer["rows"], more=answer["more"],
                     read=frozenset(answer["read"]))


def _child() -> None:
    """The query's process: limits first, then one header line and the snapshot from stdin, one JSON
    answer to stdout. The address-space and CPU limits are POSIX (the app's image); on Windows, where
    the owner's evaluations run, the wall-clock kill and SQLite's heap limit hold alone."""
    try:
        import resource
    except ImportError:
        resource = None
    if resource is not None:
        resource.setrlimit(resource.RLIMIT_AS, (PROCESS_MEMORY_BYTES, PROCESS_MEMORY_BYTES))
        cpu = math.ceil(PROCESS_SECONDS)
        # Soft below hard: the soft limit sends SIGXCPU (read as a timeout); a soft limit equal to the hard one
        # would be a SIGKILL, read as the kernel's memory kill.
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    try:
        header = json.loads(sys.stdin.buffer.readline())
        rows = run_query(sys.stdin.buffer.read(), header["sql"], header["max_rows"], header["max_chars"])
        answer = {"columns": rows.columns, "rows": rows.rows, "more": rows.more, "read": sorted(rows.read)}
    except QueryFailure as failure:
        answer = {"code": failure.code, "detail": failure.detail}
    except MemoryError:  # past run_query's own catch: reading the snapshot, say
        answer = {"code": "SQL_MEMORY", "detail": _OUT_OF_MEMORY}
    sys.stdout.buffer.write(json.dumps(answer).encode())


if __name__ == "__main__":
    _child()
