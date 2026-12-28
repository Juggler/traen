"""The athlete's calendar — one definition of "which day", importable from any tier.

``ActivityResult.started_at`` is a UTC instant; the plan, the wellness rows, the
check-in answers and the ISO weeks are all on the ATHLETE'S calendar. Every
reader that keys an instant to a day must convert through here, never through
``started_at.date()``, which is the UTC calendar: a 00:30 Monday session in
Copenhagen is 22:30 Sunday in UTC and lands in the wrong week, the wrong load
day and the wrong plan match (agent-data-pipeline audit §2.14).

Two zones, one answer:

- :func:`local_zone` — the PROCESS zone, ``TZ=Europe/Copenhagen`` pinned by the
  Dockerfile and infra/scaleway/app.tf. The fallback for an athlete with no stored zone, for
  the CLI's implicit default tenant, and for process-level "today" (the cron
  schedule, the sync windows of an unscoped run).
- :func:`athlete_zone` — the zone of the athlete the current scope belongs to.
  ``traen.db.context.use_athlete`` resolves ``athletes.timezone`` ONCE on scope
  entry and installs it here (a ContextVar), so a pure function deep in
  analytics reads a contextvar, never the database, and a sync run never asks
  per activity. An explicit :func:`use_athlete_zone` (tests, one-off callers)
  wins over the scope; nothing set falls through to :func:`local_zone` — the
  NULL-timezone athlete behaves exactly as the pinned deployment always did.

This module is a stdlib-only leaf, like ``traen.enums``: ``traen.schemas``,
``traen.db`` and ``traen.analytics`` all need the same answer, and two copies of
it disagreed once already (a fixed offset of "now" against a ZoneInfo).
"""

from __future__ import annotations

import datetime as dt
import functools
import os
import zoneinfo
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from traen.refusal import Refused

# The zone of the athlete the current tenancy scope is entered for, or a
# zero-argument PROVIDER that will read it on first use (``use_athlete`` installs
# the provider; None = nothing stored). A provider keeps this module stdlib-only
# — the caller owns the registry read — and keeps a scope that never asks for a
# day free of it: entering ``use_athlete`` for a request that computes no
# day key must not cost a query (the read round-trip ceilings).
_SCOPE_ZONE: ContextVar = ContextVar("athlete_scope_zone", default=None)
# An explicit override — ``use_athlete_zone`` — that beats the scope. Tests pin
# a zone through it; a scope entered INSIDE the override does not undo it.
_OVERRIDE_ZONE: ContextVar[dt.tzinfo | None] = ContextVar("athlete_zone_override", default=None)

# A zero-argument reader of the stored zone, installed by ``use_athlete``.
_ZoneProvider = Callable[[], "dt.tzinfo | None"]

# What a provider that found nothing stored leaves behind. "Already asked,
# nothing there" has to be distinguishable from "not asked yet" (None) or the
# provider would run again on every day key — and it must not be a real zone,
# because nothing-stored means the PROCESS zone, not UTC.
_NOTHING_STORED = object()


def local_zone() -> dt.tzinfo:
    """The process zone, which the deployment pins (``TZ=Europe/Copenhagen``).

    A ``ZoneInfo`` of ``TZ`` when it names an IANA zone, so a clock time on ANY
    date converts with that date's own DST offset; otherwise the platform's
    current offset (a developer box, a UTC CI runner) — never ``None``. A named
    seam so tests can pin a non-UTC zone on a host that cannot vary its own:
    callers look the name up at call time in their own module (``from
    traen.timezone import local_zone`` binds it there), so a monkeypatch on the
    importing module works exactly as it did when each module owned a copy.
    """
    name = os.environ.get("TZ")
    if name:
        try:
            return zoneinfo.ZoneInfo(name)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            pass
    return dt.datetime.now().astimezone().tzinfo or dt.timezone.utc


@functools.cache
def _iana_keys() -> frozenset[str]:
    """Every key ``tzdata`` lists, read once a process: ``available_timezones`` scans the tz database
    on disk (about 6 ms a call), and the database cannot change under a running process."""
    return frozenset(zoneinfo.available_timezones())


def zone_from_name(name: str) -> zoneinfo.ZoneInfo:
    """The ``ZoneInfo`` for an IANA name, or ``ValueError`` — the ONE validation
    every write path (``traen athlete set-timezone``, ``set_athlete_timezone``)
    and every read of the stored column goes through.

    Strict on purpose: ``zoneinfo`` accepts a few non-IANA spellings on some
    platforms (a bare ``EST``, or a lowercase key on a case-insensitive
    filesystem), and a stored name must resolve identically on the deployed image,
    a developer box and CI. Only a key ``tzdata`` itself lists is accepted.
    """
    cleaned = (name or "").strip()
    if not cleaned:
        raise Refused("a timezone must be an IANA name such as 'Europe/Copenhagen'")
    if cleaned not in _iana_keys():
        raise Refused(
            f"{cleaned!r} is not an IANA timezone name (expected something like "
            "'Europe/Copenhagen', 'America/New_York' or 'UTC')"
        )
    return zoneinfo.ZoneInfo(cleaned)


def zone_label(zone: dt.tzinfo) -> str:
    """A stable, human-readable name for a zone: the IANA key when it has one,
    else the zone's own name (a fixed offset's ``UTC+02:00``)."""
    key = getattr(zone, "key", None)
    if key:
        return str(key)
    return zone.tzname(None) or str(zone)


def athlete_zone() -> dt.tzinfo:
    """The zone the current athlete's calendar runs on.

    Resolution order: an explicit :func:`use_athlete_zone` override; the zone
    ``use_athlete`` installed for the scope (the stored ``athletes.timezone``);
    the process zone. So a scope entered for an athlete with no stored zone, or
    no scope at all (the CLI's implicit default tenant), reads exactly what the
    pinned deployment has always read.

    The scope's zone may be a PROVIDER — resolved here, on the first day key the
    block actually computes, and then cached in the ContextVar for the rest of
    the scope. A block that never asks which day it is never pays for the
    lookup; one that asks a thousand times pays once.
    """
    override = _OVERRIDE_ZONE.get()
    if override is not None:
        return override
    scoped = _SCOPE_ZONE.get()
    if callable(scoped):
        found = scoped()
        # Cache the answer — "nothing stored" included — so a provider runs at
        # most once per scope, whatever it returned.
        scoped = found if found is not None else _NOTHING_STORED
        _SCOPE_ZONE.set(scoped)
    if scoped is None or scoped is _NOTHING_STORED:
        return local_zone()
    return scoped


@contextmanager
def athlete_zone_scope(zone: "dt.tzinfo | str | _ZoneProvider | None") -> Iterator[None]:
    """Install ``zone`` as the current scope's athlete zone (``use_athlete``'s half).

    A name is validated through :func:`zone_from_name`; ``None`` means "nothing
    stored" and the scope falls through to the process zone; a CALLABLE is a
    provider :func:`athlete_zone` resolves on first use (see there). Reset on
    exit so a scope never leaks its zone into the next one — an
    ``--all-athletes`` loop switches calendars with the athlete, and a provider
    resolved inside the block does not outlive it.
    """
    resolved = zone_from_name(zone) if isinstance(zone, str) else zone
    token = _SCOPE_ZONE.set(resolved)
    try:
        yield
    finally:
        _SCOPE_ZONE.reset(token)


def scope_zone_installed() -> bool:
    """True when the current scope already carries a zone (resolved or pending).

    ``use_athlete`` asks before re-installing: re-entering the SAME athlete's
    scope must not queue a second registry read behind the one already there.
    """
    return _SCOPE_ZONE.get() is not None


def set_scope_zone(zone: dt.tzinfo | None) -> None:
    """Replace the current scope's zone in place — the write path calls this after
    storing a new ``athletes.timezone`` so the SAME scope reads the new calendar
    at once, without re-entering ``use_athlete``.

    A no-op when NO scope is installed, and that is the whole point: this is a
    bare ``ContextVar.set`` with no token, so outside a scope there is nothing to
    reset it and the value would outlive the caller — process-wide, for good.
    `traen athlete set-timezone` without ``--athlete`` runs exactly there (the
    CLI's implicit default tenant enters no scope), and it moved every later
    day-keyed read in the process onto that athlete's calendar. In one pytest
    process that leaked one file's zone into every file after it: a UTC CI runner
    at 23:21Z then read Copenhagen's next-day date and eight sync/manual
    assertions failed, none of them about timezones. The unscoped CLI reads the
    process zone, which is what its own ``--help`` promises.
    """
    if _SCOPE_ZONE.get() is None:
        return
    _SCOPE_ZONE.set(zone)


@contextmanager
def use_athlete_zone(zone: dt.tzinfo | str | None) -> Iterator[None]:
    """Pin the athlete zone explicitly for a block, over any scope inside it.

    The test seam: CI runs UTC and structurally cannot see a boundary defect
    without one. ``None`` clears an outer override (so a block can assert the
    fall-through path).
    """
    resolved = zone_from_name(zone) if isinstance(zone, str) else zone
    token = _OVERRIDE_ZONE.set(resolved)
    try:
        yield
    finally:
        _OVERRIDE_ZONE.reset(token)


def naive_utc(value: dt.datetime) -> dt.datetime:
    """``value`` as a stored instant reads back (``UTCDateTime``): naive UTC. An aware value is
    converted to UTC; a naive one is UTC already, by that convention."""
    return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo is not None else value


def _aware_utc(value: dt.datetime) -> dt.datetime:
    """Stored datetimes read back naive-UTC (``UTCDateTime``): an absent tzinfo is
    STAMPED as UTC, never guessed as local — ``astimezone`` on a naive value
    assumes the process zone, which made the conversion an identity under the
    pinned deployment (the 2026-08-19 commute mispairing)."""
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def athlete_local(started_at: dt.datetime, tz: dt.tzinfo | None = None) -> dt.datetime:
    """A stored instant on the ATHLETE'S CLOCK — the one way to print a start time.

    ``started_at.astimezone(zone)`` on the naive UTC value a stored column reads
    back is read as the PROCESS's local time: under a Copenhagen-zoned process (the
    laptop runner, the deployment) it converts nothing, and every start time printed
    two hours early in summer, while a UTC test runner saw nothing wrong.
    """
    return _aware_utc(started_at).astimezone(tz or athlete_zone())


def athlete_day(started_at: dt.datetime, tz: dt.tzinfo | None = None) -> dt.date:
    """The activity's day on the ATHLETE'S CALENDAR, not the UTC instant's.

    Both halves of every day-keyed read have to agree about what "the same day"
    means, and they did not: ``Answer.answer_date`` and the plan's session days
    are calendar dates, while ``ActivityResult.started_at`` is UTC. A session at
    22:30 UTC on 2 August happened on local 3 August, so its 3 August symptom
    answer was labelled NEXT-day, its load fell on the wrong day and its plan
    match looked one day back (audit §2.14).

    ``tz`` defaults to :func:`athlete_zone`; pass it explicitly when converting
    many instants in one loop.
    """
    return _aware_utc(started_at).astimezone(tz or athlete_zone()).date()


def utc_stamp(at: dt.datetime | None = None) -> str:
    """Now, or ``at``, as the ISO-8601 TEXT stamp the text-stamp columns hold (``created_at``,
    ``updated_at``, ``answered_at``, ``ts`` and the rest): UTC, with its offset. The one
    writer of that shape, which :func:`athlete_day_of_stamp` dates and the reads of what is
    new since an instant compare as text (``traen.coach.items.brief``, ``traen.plan.changes``)."""
    return (dt.datetime.now(dt.timezone.utc) if at is None else _aware_utc(at)).astimezone(dt.timezone.utc).isoformat()


def athlete_day_of_stamp(stamp: str | None, tz: dt.tzinfo | None = None) -> dt.date | None:
    """The day on the ATHLETE'S CALENDAR of an ISO-8601 TEXT stamp: the ``created_at``,
    ``updated_at``, ``answered_at`` and ``ts`` columns some tables keep as text, written by
    :func:`utc_stamp`.

    The stamp's own first ten characters are UTC's date — the day before for a write in the
    first local hours of a Copenhagen day, the next day for a New York evening one — so a
    reader dates it here, as :func:`athlete_day` dates a stored instant. A stamp without an
    offset is UTC, the way those writers stamp it; a bare date is a day already, never
    UTC's midnight. ``None`` for no stamp, or for text that is not ISO-8601.
    """
    if not stamp:
        return None
    try:
        return dt.date.fromisoformat(stamp)
    except ValueError:
        pass
    try:
        moment = dt.datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return athlete_day(moment, tz)


def athlete_today(tz: dt.tzinfo | None = None) -> dt.date:
    """Today on the athlete's calendar — the only valid anchor for a window of
    athlete-local days, and the replacement for a bare ``date.today()``.

    Between 22:00 and 00:00 UTC in +02:00 the athlete's CURRENT local day sat
    entirely outside a window anchored at the UTC date: a check-in answered just
    after local midnight counted for nothing until UTC caught up two hours later.
    """
    return athlete_day(dt.datetime.now(dt.timezone.utc), tz)


def utc_bounds_for_local_days(
    start: dt.date, end: dt.date, tz: dt.tzinfo | None = None
) -> tuple[dt.datetime, dt.datetime]:
    """The aware-UTC ``[from, to]`` instants covering the athlete-local days
    ``start``..``end`` inclusive — what a ``started_at`` window query must bind.

    ``to`` is the last microsecond before the local midnight that ends ``end``,
    so the pair slots into the inclusive ``from <= started_at <= to`` the
    activity reads use. Each boundary converts with its OWN date's offset, so a
    window that straddles a DST change is still exactly the local days asked
    for.
    """
    zone = tz or athlete_zone()
    lower = dt.datetime.combine(start, dt.time.min, tzinfo=zone).astimezone(dt.timezone.utc)
    after = dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min, tzinfo=zone)
    upper = after.astimezone(dt.timezone.utc) - dt.timedelta(microseconds=1)
    return lower, upper
