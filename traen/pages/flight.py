"""One build per page key at a time, in this process: a second asker waits for the first (WP22).

A page key (the athlete and ``cache._Key``) is built by one thread at a time. Whoever asks while
it is being built, a request or a background rebuild, waits for that build instead of starting a
second beside it on the one vCPU, and takes its result when the result is good for it:

- **built from the same data or newer.** Each build names the data version it read before
  building. A waiter that read version ``v`` takes a result built at ``v`` or later; a build at an
  older version (a write landed between the two reads) is not what it asked for, so the waiter
  claims the key in turn and builds itself, still one at a time.
- **whole.** A build the database failed during (the cache's build watch) or that raised hands
  nothing on: the waiter builds itself, as it would have without the flight.

A waiter gives up after ``WAIT_LIMIT_S`` and builds alongside, so a stuck build never holds a
request for good. Process-local by design: the Job is another process on another machine, kept
off the web's builds by the athlete's batch lock (``traen.pages.rebuild``).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable
from typing import Any, Literal, TypeVar

#: How long a waiter waits for another thread's build before building itself.
WAIT_LIMIT_S = 60.0

T = TypeVar("T")


class _Flight:
    """One build in progress: the version it read and, once done, what it produced."""

    __slots__ = ("version", "done", "result", "whole", "waiters")

    def __init__(self, version: int) -> None:
        self.version = version
        self.done = threading.Event()
        self.result: Any = None
        self.whole = False
        self.waiters = 0


class Flights:
    """The page builds in progress in this process, by key."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._flights: dict[Hashable, _Flight] = {}

    def waiting(self) -> int:
        """How many threads are waiting on another's build now (what the tests synchronise on)."""
        with self._lock:
            return sum(flight.waiters for flight in self._flights.values())

    def run(
        self, key: Hashable, version: int, build: Callable[[], tuple[T, bool]],
    ) -> tuple[T, Literal["built", "waited"]]:
        """``build()`` under ``key``, unless a build of ``key`` is in progress: then wait for it,
        and take its result if it is good for ``version`` (the module docstring), else build next.

        ``build`` returns its result and whether it is whole (a waiter may take it). Returns the
        result and whether this thread built it or waited for it. An exception from ``build``
        reaches its own caller only; its waiters build themselves.
        """
        while True:
            with self._lock:
                flight = self._flights.get(key)
                mine = flight is None
                if mine:
                    flight = self._flights[key] = _Flight(version)
                else:
                    flight.waiters += 1
            if not mine:
                finished = flight.done.wait(WAIT_LIMIT_S)
                with self._lock:
                    flight.waiters -= 1
                if not finished:
                    return build()[0], "built"  # a build past the limit: build alongside it
                if flight.whole and flight.version >= version:
                    return flight.result, "waited"
                continue  # an older or broken build: claim the key in turn
            try:
                result, whole = build()
                flight.result, flight.whole = result, whole
                return result, "built"
            finally:
                with self._lock:
                    self._flights.pop(key, None)
                flight.done.set()


#: The process's flights: every page build, served or rebuilt, goes through them.
FLIGHTS = Flights()
