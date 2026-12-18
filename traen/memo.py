"""Request-scoped memo for the dashboard's builds.

One ``GET /api/snapshot`` recomputes the same pure reads many times: four
builders load the plan weeks (several inside per-week loops), the strength
overlay re-derives its inputs four times, and the threshold pipeline re-runs
its 90-day workout scan once per consumer. Within a single request none of
those inputs can change, so a page build enters ``analytics_memo()`` and
the chokepoints below cache through :func:`memoized`.

This is deliberately NOT a cross-request cache: the store lives in a ContextVar
entered and reset per build, and outside an active memo every call computes
exactly as before. What a build produces is kept across requests elsewhere, by
the page cache (``traen.pages.cache``), which knows when a write makes it stale;
a memoised read here knows nothing of writes, so it never outlives its build.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_MEMO: ContextVar[dict[tuple, Any] | None] = ContextVar("analytics_memo", default=None)
_BOUNDED_READS: ContextVar[bool] = ContextVar("bounded_analytics_reads", default=False)


@contextmanager
def bounded_reads():
    """Use memoized targeted SQL for a bounded screen, without truncating analytics.

    Each reader still receives its own complete requested window. In particular,
    threshold and wellness lookbacks are independent of the displayed plan week.
    Full-history consumers retain the existing bulk-read strategy outside this scope.

    A tool that reads a few days, a week or one session enters it with its memo: on years of
    history a whole-table read costs it more than every windowed read it repeats (measured on
    ``scripts/perf/tool_bench.py``'s athlete, the speed piece, WORKLOG D179). ``session_context``
    and ``training_load`` read across the history, so they keep the bulk reads.
    """
    token = _BOUNDED_READS.set(True)
    try:
        yield
    finally:
        _BOUNDED_READS.reset(token)


def bulk_memo_reads() -> bool:
    """Whether whole-table batching is appropriate for this computation."""
    return memo_active() and not _BOUNDED_READS.get()


@contextmanager
def analytics_memo():
    """Activate a fresh memo for the duration of one request/computation."""
    token = _MEMO.set({})
    try:
        yield
    finally:
        _MEMO.reset(token)


@contextmanager
def memo_suspended():
    """Compute without the memo for the duration, then restore it.

    For a write that changes what a memoised read would answer and then reads again in the same
    computation: ``traen flag`` reads the thresholds, writes the flag into the recording and
    retransforms it, and reads them again, and no answer cached before the write may serve a read
    after it.
    """
    token = _MEMO.set(None)
    try:
        yield
    finally:
        _MEMO.reset(token)


def memo_active() -> bool:
    """True while inside :func:`analytics_memo` — for chokepoints that pick a
    different (batch) read strategy when a whole-request memo will absorb it."""
    return _MEMO.get() is not None


def memoized(key: tuple, compute: Callable[[], Any]) -> Any:
    """Return ``compute()`` cached under ``key`` while a memo is active.

    With no active memo this is a plain call — chokepoints stay correct for
    CLI/one-shot callers that never enter :func:`analytics_memo`.
    """
    cache = _MEMO.get()
    if cache is None:
        return compute()
    if key not in cache:
        cache[key] = compute()
    return cache[key]


def carried(key: tuple, compute: Callable[[], Any]) -> Any:
    """:func:`memoized`, for a value that holds no database row (numbers, frozen models): one that may be
    computed under one session's memo and carried into another's (:func:`carry_out`, :func:`carry_in`).
    A row stays bound to the session that read it, so it is never carried."""
    return memoized((_CARRIED, *key), compute)


def carry_out() -> dict[tuple, Any]:
    """The active memo's :func:`carried` values, for :func:`carry_in` to add to another memo."""
    return {key: value for key, value in (_MEMO.get() or {}).items() if key[:1] == (_CARRIED,)}


def carry_in(values: dict[tuple, Any]) -> None:
    """Add :func:`carry_out`'s values to the active memo; nothing without one."""
    cache = _MEMO.get()
    if cache is not None:
        cache.update(values)


_CARRIED = "carried"


def tenant_key() -> str:
    """The ambient athlete stamp, for keys of WHOLE-TABLE caches.

    A memo is normally entered per request inside one athlete's scope, so most
    keys need no tenant half. A whole-table cache ("every activity", "every
    wellness row") is different: a surface that computes under another — or
    no — athlete scope within the same request (the retired inbox's ``system``
    section did), and a table cache keyed only by table name would then serve one
    athlete's rows to another's computation. Imported lazily so this module
    stays a leaf.
    """
    from traen.db.context import athlete_id_for_stamp

    return athlete_id_for_stamp()
