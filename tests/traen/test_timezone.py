"""The athlete calendar leaf (``traen.timezone``) and its tenancy hook (audit §2.14).

Every day-keyed read converts through ``athlete_day`` / ``athlete_zone``; the
zone is installed by ``use_athlete`` from ``athletes.timezone``, lazily and at
most once per athlete per request.
CI runs UTC and structurally cannot see a boundary defect without pinning a
zone, so every case here names its zone explicitly.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
import time_machine
from sqlalchemy import event

import traen.db.context as context_mod
import traen.timezone as tz
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete
from traen.db.session import get_engine, session_scope

_CPH = ZoneInfo("Europe/Copenhagen")
_HNL = ZoneInfo("Pacific/Honolulu")
OTHER = uuid.UUID("00000000-0000-0000-0000-0000000000cc")


def _store(engine, athlete_id: uuid.UUID, name: str | None) -> None:
    with session_scope(engine) as s:
        athlete = s.get(Athlete, athlete_id)
        if athlete is None:
            athlete = Athlete(id=athlete_id, name="tz")
            s.add(athlete)
        athlete.timezone = name


# ── validation ───────────────────────────────────────────────────────────────


def test_zone_from_name_accepts_iana_keys_only():
    assert tz.zone_from_name("Europe/Copenhagen").key == "Europe/Copenhagen"
    assert tz.zone_from_name(" UTC ").key == "UTC"
    # Only a key tzdata itself lists: no offsets, no city-only guesses, and the
    # exact case (a case-insensitive filesystem would otherwise accept a name
    # the Linux image refuses).
    for bad in ("", "   ", "Copenhagen", "Europe/Kopenhagen", "+02:00", "UTC+2", "europe/copenhagen"):
        with pytest.raises(ValueError):
            tz.zone_from_name(bad)


def test_zone_from_name_reads_the_tz_database_listing_once(monkeypatch):
    """Every scope that asks a day and every self-report's zone validate a name: the listing of the tz
    database, a scan of the disk, is read at most once a process, never once a call."""
    import zoneinfo

    scans: list[int] = []
    listing = zoneinfo.available_timezones

    def scan() -> set[str]:
        scans.append(1)
        return listing()

    monkeypatch.setattr(zoneinfo, "available_timezones", scan)
    for name in ("Europe/Copenhagen", "UTC", "Pacific/Honolulu"):
        assert tz.zone_from_name(name).key == name
    with pytest.raises(ValueError):
        tz.zone_from_name("Europe/Kopenhagen")
    assert len(scans) <= 1


def test_zone_label_names_a_zone_stably():
    assert tz.zone_label(_CPH) == "Europe/Copenhagen"
    assert tz.zone_label(dt.timezone.utc) == "UTC"
    assert tz.zone_label(dt.timezone(dt.timedelta(hours=2))) == "UTC+02:00"


# ── resolution order ─────────────────────────────────────────────────────────


def test_nothing_stored_and_no_scope_reads_the_process_zone(monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: _HNL)
    assert tz.athlete_zone() is _HNL
    with use_athlete(DEFAULT_ATHLETE_ID):  # NULL timezone on the seeded default
        assert tz.athlete_zone() is _HNL


def _statement_spy():
    """(statements, stop) — every SQL statement the pooled engine issues."""
    statements: list[str] = []
    pooled = get_engine()

    def _count(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    event.listen(pooled, "before_cursor_execute", _count)
    return statements, lambda: event.remove(pooled, "before_cursor_execute", _count)


def test_use_athlete_reads_the_stored_zone_lazily_and_once(engine, monkeypatch):
    """The zone comes from the tenancy context, but the read is DEFERRED to the
    first day key the block actually computes: entering the scope costs nothing,
    the first ``athlete_zone()`` pays the one registry read, and a sync run over
    2 000 activities pays no more."""
    monkeypatch.setattr(tz, "local_zone", lambda: _HNL)
    _store(engine, OTHER, "Europe/Copenhagen")

    statements, stop = _statement_spy()
    try:
        with use_athlete(OTHER):
            assert statements == []  # entering the scope reads nothing
            assert tz.athlete_zone().key == "Europe/Copenhagen"
            first_read = len(statements)
            assert first_read >= 1  # the one registry read, on first use
            for _ in range(5):
                assert tz.athlete_zone().key == "Europe/Copenhagen"
                assert tz.athlete_day(dt.datetime(2026, 6, 10, 22, 30)) == dt.date(2026, 6, 11)
            assert len(statements) == first_read  # no query per read
    finally:
        stop()
    # Outside the scope the zone is gone — nothing leaks into the next athlete.
    assert tz.athlete_zone() is _HNL


def test_a_scope_that_never_asks_for_a_day_never_reads_the_registry(engine, monkeypatch):
    """The lazy half on its own, and the reason it exists: `/api/inbox` (since retired) entered the
    scope twice and computed no day key, so those two reads (four statements with
    the tenant stamp) sat on a 22-statement round-trip budget for nothing."""
    monkeypatch.setattr(tz, "local_zone", lambda: _HNL)
    _store(engine, OTHER, "Europe/Copenhagen")

    statements, stop = _statement_spy()
    try:
        with use_athlete(OTHER):
            pass
        with use_athlete(OTHER):
            pass
        assert statements == []
    finally:
        stop()


def test_the_registry_is_read_once_per_athlete_per_request(engine, monkeypatch):
    """A request enters the scope more than once. Under the request memo the
    later entries reuse the first answer; re-entering the SAME athlete's scope
    while one is open reads nothing at all, memo or no memo."""
    from traen.memo import analytics_memo

    monkeypatch.setattr(tz, "local_zone", lambda: _HNL)
    reads: list[str] = []

    def _fake_read(athlete_id):
        reads.append(str(athlete_id))
        return _CPH

    monkeypatch.setattr(context_mod, "_read_stored_zone", _fake_read)

    with analytics_memo():
        for _ in range(3):  # three sequential scopes inside one request
            with use_athlete(OTHER):
                assert tz.athlete_zone() is _CPH
    assert reads == [str(OTHER)]

    # Nested re-entry of the same athlete: no second read, with no memo at all.
    reads.clear()
    with use_athlete(OTHER):
        assert tz.athlete_zone() is _CPH
        with use_athlete(OTHER):
            assert tz.athlete_zone() is _CPH
    assert reads == [str(OTHER)]

    # ... but a DIFFERENT athlete nested inside still resolves their own.
    reads.clear()
    with use_athlete(OTHER):
        assert tz.athlete_zone() is _CPH
        with use_athlete(DEFAULT_ATHLETE_ID):
            assert tz.athlete_zone() is _CPH  # the stub answers for both
    assert reads == [str(OTHER), str(DEFAULT_ATHLETE_ID)]


def test_scopes_switch_calendars_with_the_athlete(engine, monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    _store(engine, OTHER, "Pacific/Honolulu")
    with use_athlete(DEFAULT_ATHLETE_ID):
        assert tz.athlete_zone() is dt.timezone.utc
        with use_athlete(OTHER):
            assert tz.athlete_zone().key == "Pacific/Honolulu"
        assert tz.athlete_zone() is dt.timezone.utc


def test_an_explicit_override_wins_over_the_scope(engine, monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    _store(engine, OTHER, "Europe/Copenhagen")
    with tz.use_athlete_zone(_HNL):
        with use_athlete(OTHER):
            assert tz.athlete_zone() is _HNL
        with tz.use_athlete_zone(None):  # an inner block can assert the fall-through
            assert tz.athlete_zone() is dt.timezone.utc
    with tz.use_athlete_zone("Europe/Copenhagen"):
        assert tz.athlete_zone().key == "Europe/Copenhagen"
    with pytest.raises(ValueError):
        with tz.use_athlete_zone("Mars/Olympus"):
            pass


def test_set_scope_zone_takes_effect_in_the_same_scope(engine, monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    with use_athlete(OTHER):
        assert tz.athlete_zone() is dt.timezone.utc
        tz.set_scope_zone(_CPH)
        assert tz.athlete_zone() is _CPH
    assert tz.athlete_zone() is dt.timezone.utc  # the scope's reset still wins on exit


def test_set_scope_zone_outside_a_scope_does_not_leak(engine, monkeypatch):
    """The write path calls ``set_scope_zone`` after storing a new zone. Outside a
    tenancy scope there is no token to reset it, so a bare set would outlive the
    caller — for the whole process.

    `traen athlete set-timezone` without ``--athlete`` runs exactly there. The
    leak moved every later day-keyed read in the process onto that athlete's
    calendar, which inside one pytest process meant one file's zone reached every
    file after it: on a UTC CI runner at 23:21Z the sync window's "today" became
    Copenhagen's next-day date and eight assertions failed in files that never
    mentioned a timezone."""
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    assert tz.athlete_zone() is dt.timezone.utc

    tz.set_scope_zone(_CPH)  # no scope open

    assert tz.athlete_zone() is dt.timezone.utc  # nothing was installed
    with use_athlete(DEFAULT_ATHLETE_ID):  # ... and the next scope is unaffected
        assert tz.athlete_zone() is dt.timezone.utc


def test_the_cli_write_path_does_not_move_the_process_calendar(engine, monkeypatch):
    """The same thing end to end, at the seam that caused it: storing a zone for
    the ambient athlete reports that athlete's calendar, and leaves the process
    reading its own."""
    from traen.coach.athlete import set_athlete_timezone
    from traen.db.session import session_scope as _scope

    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    _store(engine, DEFAULT_ATHLETE_ID, None)  # the ambient tenant, nothing stored
    with _scope(engine) as session:
        result = set_athlete_timezone(session, "Europe/Copenhagen")
    assert (result.timezone, result.effective_zone, result.source) == (
        "Europe/Copenhagen", "Europe/Copenhagen", "athlete",
    )
    assert tz.athlete_zone() is dt.timezone.utc  # the process calendar stands


def test_a_stored_name_tzdata_does_not_know_falls_back_without_raising(engine, monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)
    _store(engine, OTHER, "Atlantis/Lost")  # written past the validator, e.g. by hand
    with use_athlete(OTHER):
        assert tz.athlete_zone() is dt.timezone.utc


def test_use_athlete_survives_a_registry_read_failure(monkeypatch):
    """Provisioning scopes BEFORE the schema exists; the lookup must fail open."""
    import traen.db.session as session_mod

    def _boom():
        raise RuntimeError("no database")

    monkeypatch.setattr(session_mod, "open_session", _boom)
    monkeypatch.setattr(tz, "local_zone", lambda: _HNL)
    with use_athlete(OTHER):
        assert tz.athlete_zone() is _HNL


# ── the day conversions ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "zone, stored_utc, expected",
    [
        ("Europe/Copenhagen", dt.datetime(2026, 6, 10, 22, 30), dt.date(2026, 6, 11)),
        ("Pacific/Honolulu", dt.datetime(2026, 6, 11, 1, 30), dt.date(2026, 6, 10)),
        ("Europe/Copenhagen", dt.datetime(2026, 6, 10, 12, 0), dt.date(2026, 6, 10)),
        # Winter: +01:00, so 23:30Z is still the same day in Copenhagen.
        ("Europe/Copenhagen", dt.datetime(2026, 1, 10, 22, 30), dt.date(2026, 1, 10)),
    ],
)
def test_athlete_day_stamps_naive_as_utc_and_converts(zone, stored_utc, expected):
    z = ZoneInfo(zone)
    assert tz.athlete_day(stored_utc, z) == expected
    assert tz.athlete_day(stored_utc.replace(tzinfo=dt.timezone.utc), z) == expected
    with tz.use_athlete_zone(z):
        assert tz.athlete_day(stored_utc) == expected


@pytest.mark.parametrize(
    "zone, stamp, expected",
    [
        # `datetime.now(timezone.utc).isoformat()`: 00:30 on a Copenhagen Monday is UTC's Sunday.
        ("Europe/Copenhagen", "2026-10-11T22:30:00.250000+00:00", dt.date(2026, 10, 12)),
        # West of UTC the date moves every evening: 21:00 on a New York Sunday is UTC's Monday.
        ("America/New_York", "2026-10-12T01:00:00+00:00", dt.date(2026, 10, 11)),
        # A stamp written without an offset is UTC, as the writers stamp it.
        ("Europe/Copenhagen", "2026-10-11T22:30:00", dt.date(2026, 10, 12)),
        # A bare date is a day already, never UTC's midnight (which is the day before in New York).
        ("America/New_York", "2026-10-14", dt.date(2026, 10, 14)),
        ("Europe/Copenhagen", None, None),
        ("Europe/Copenhagen", "", None),
        ("Europe/Copenhagen", "last week", None),
    ],
)
def test_athlete_day_of_stamp_dates_utc_text_on_the_athletes_calendar(zone, stamp, expected):
    z = ZoneInfo(zone)
    assert tz.athlete_day_of_stamp(stamp, z) == expected
    with tz.use_athlete_zone(z):
        assert tz.athlete_day_of_stamp(stamp) == expected


@pytest.mark.parametrize(
    "zone, frozen_utc, expected",
    [
        ("Europe/Copenhagen", dt.datetime(2026, 6, 10, 23, 30), dt.date(2026, 6, 11)),
        ("UTC", dt.datetime(2026, 6, 10, 23, 30), dt.date(2026, 6, 10)),
        ("Pacific/Honolulu", dt.datetime(2026, 6, 11, 1, 30), dt.date(2026, 6, 10)),
    ],
)
def test_athlete_today_is_on_the_athletes_calendar(zone, frozen_utc, expected):
    with tz.use_athlete_zone(zone), time_machine.travel(frozen_utc.replace(tzinfo=dt.timezone.utc), tick=False):
        assert tz.athlete_today() == expected


def test_utc_bounds_cover_exactly_the_local_days_across_a_dst_change():
    # DST starts 2026-03-29 in Europe: the window's two ends convert with
    # different offsets (+01:00 before, +02:00 after).
    lower, upper = tz.utc_bounds_for_local_days(dt.date(2026, 3, 28), dt.date(2026, 3, 30), _CPH)
    assert lower == dt.datetime(2026, 3, 27, 23, 0, tzinfo=dt.timezone.utc)
    assert upper == dt.datetime(2026, 3, 30, 21, 59, 59, 999999, tzinfo=dt.timezone.utc)
    # One local day, west of UTC.
    lower, upper = tz.utc_bounds_for_local_days(dt.date(2026, 7, 5), dt.date(2026, 7, 5), _HNL)
    assert lower == dt.datetime(2026, 7, 5, 10, 0, tzinfo=dt.timezone.utc)
    assert upper == dt.datetime(2026, 7, 6, 9, 59, 59, 999999, tzinfo=dt.timezone.utc)
    with tz.use_athlete_zone(dt.timezone.utc):
        lower, upper = tz.utc_bounds_for_local_days(dt.date(2026, 7, 5), dt.date(2026, 7, 5))
        assert (lower.date(), upper.date()) == (dt.date(2026, 7, 5), dt.date(2026, 7, 5))
