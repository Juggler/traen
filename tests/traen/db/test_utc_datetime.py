"""``UTCDateTime`` stores the instant the writer meant, whatever zone the session renders in (#209).

The type documents that writers may pass naive UTC *or* aware datetimes, but it
used to normalise only on READ. psycopg sends a naive ``datetime`` as an untyped
``timestamp``, which Postgres resolves against the SESSION ``TimeZone`` on the way
into a ``timestamptz`` column — so under a non-UTC session every naive write moved
by the session's offset. A naive ``2026-06-15 00:00`` (a Monday) written with
``TimeZone`` ``Europe/Copenhagen`` came back ``2026-06-14 22:00``: a different day
AND a different ISO week, which is a different training week for every day-keyed
read in the app.

Two things are proven here: the literal round trip from the issue, and the same
property on a PERSISTED ``ActivityResult``, because the ORM write path is what
production actually uses.

**Why POSIX zone specs instead of IANA names.** ``CET-1CEST,M3.5.0,M10.5.0/3`` is
Europe/Copenhagen's rule (CET/CEST, last Sunday in March / October) and
``PST8PDT`` is America/Los_Angeles's; Postgres resolves both from its built-in
POSIX parser, with no IANA database on disk. CI runs the ``postgres:16`` image,
which HAS that database, but a Postgres built without it (the ``pgserver`` wheel,
say) rejects every named zone — and this test has to be
able to fail on the developer's machine, not only in CI. The named zones the
issue's acceptance list names are exercised too, in
``test_named_iana_zones_round_trip``, wherever the server can resolve them.
"""

from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import bindparam, cast, extract, select
from sqlalchemy import text as sa_text

from tests.traen.activity_fixtures import add_activity
from traen.db.base import UTCDateTime
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete, User
from traen.db.models import ActivityResult
from traen.db.session import session_scope

UTC = dt.timezone.utc

#: Session zones every round trip is driven at (see the module docstring).
UTC_ZONE = "GMT"  # zero offset, no DST — what production actually runs
COPENHAGEN = "CET-1CEST,M3.5.0,M10.5.0/3"  # +01 winter, +02 summer
LOS_ANGELES = "PST8PDT"  # -08 winter, -07 summer — the NEGATIVE offset
SESSION_ZONES = (UTC_ZONE, COPENHAGEN, LOS_ANGELES)

#: The same three zones by IANA name, for the server that can resolve them.
IANA_ZONES = ("UTC", "Europe/Copenhagen", "America/Los_Angeles")

OTHER_ATHLETE = uuid.UUID("00000000-0000-0000-0000-000000000209")


def _set_zone(conn_or_session, zone: str) -> None:
    """Pin this transaction's ``TimeZone``.

    ``SET LOCAL`` (not ``SET``) so the zone dies with the transaction and cannot
    ride a pooled connection into the next test. The value is interpolated because
    ``SET TIME ZONE`` is a utility statement and takes no bind parameter; every
    value here is a module constant.
    """
    conn_or_session.execute(sa_text(f"SET LOCAL TIME ZONE '{zone}'"))
    assert conn_or_session.execute(sa_text("SHOW TimeZone")).scalar_one() == zone


@contextmanager
def _session_at(engine, zone: str):
    """A committing ORM session whose Postgres ``TimeZone`` is ``zone`` throughout."""
    with session_scope(engine) as session:
        _set_zone(session, zone)
        yield session


def _round_trip(engine, zone: str, value: dt.datetime | None) -> dt.datetime | None:
    """The issue's reproduction: bind through ``UTCDateTime``, read back through it."""
    with engine.begin() as conn:
        _set_zone(conn, zone)
        return conn.execute(
            select(cast(bindparam("stamp", type_=UTCDateTime()), UTCDateTime())),
            {"stamp": value},
        ).scalar_one()


def _iana_zones_available(engine) -> bool:
    try:
        with engine.begin() as conn:
            conn.execute(sa_text("SET LOCAL TIME ZONE 'Europe/Copenhagen'"))
    except Exception:  # noqa: BLE001 — a Postgres built without the IANA database
        return False
    return True


def _activity(session, *, started_at, key: str) -> uuid.UUID:
    return add_activity(session, started_at, minutes=45, key=key, provider="manual").id


# ── the literal round trip ──────────────────────────────────────────────────

#: (label, bound value, the naive-UTC instant it must read back as).
#: Winter and summer for both the naive and the aware form, an aware value at a
#: POSITIVE and a NEGATIVE offset (its instant must survive, not its wall clock),
#: and ``None``.
ROUND_TRIPS = [
    ("naive winter", dt.datetime(2026, 1, 15), dt.datetime(2026, 1, 15)),
    ("naive summer", dt.datetime(2026, 6, 15), dt.datetime(2026, 6, 15)),
    ("naive midyear noon", dt.datetime(2026, 6, 15, 12, 34, 56), dt.datetime(2026, 6, 15, 12, 34, 56)),
    ("aware utc winter", dt.datetime(2026, 1, 15, tzinfo=UTC), dt.datetime(2026, 1, 15)),
    ("aware utc summer", dt.datetime(2026, 6, 15, tzinfo=UTC), dt.datetime(2026, 6, 15)),
    (
        "aware +02:00 summer",
        dt.datetime(2026, 6, 15, 2, tzinfo=dt.timezone(dt.timedelta(hours=2))),
        dt.datetime(2026, 6, 15),
    ),
    (
        "aware -07:00 summer",
        dt.datetime(2026, 6, 14, 17, tzinfo=dt.timezone(dt.timedelta(hours=-7))),
        dt.datetime(2026, 6, 15),
    ),
    ("none", None, None),
]


@pytest.mark.parametrize("zone", SESSION_ZONES)
@pytest.mark.parametrize("label,value,expected", ROUND_TRIPS, ids=[case[0] for case in ROUND_TRIPS])
def test_round_trip_keeps_the_intended_instant_at_every_session_zone(engine, zone, label, value, expected):
    got = _round_trip(engine, zone, value)
    assert got == expected, f"{label} at TimeZone {zone}"
    # The read convention is unchanged: naive UTC out, at every session zone.
    assert got is None or got.tzinfo is None


def test_named_iana_zones_round_trip(engine):
    """The acceptance list's own zones, on a server that carries the IANA database.

    Skipped rather than adapted where Postgres has no ``share/timezone`` directory:
    the POSIX specs above already cover the behaviour on such a server, and pinning
    the named zones is what proves the two spellings agree.
    """
    if not _iana_zones_available(engine):
        pytest.skip("this Postgres has no IANA timezone database; POSIX specs cover it")
    for zone in IANA_ZONES:
        for label, value, expected in ROUND_TRIPS:
            assert _round_trip(engine, zone, value) == expected, f"{label} at TimeZone {zone}"


def test_a_non_datetime_is_refused_rather_than_silently_localised():
    """A bare ``date`` on a ``timestamptz`` is the same session-zone conversion in
    another costume — midnight in whatever zone the session happens to be in."""
    type_ = UTCDateTime()
    for bad in (dt.date(2026, 6, 15), "2026-06-15T00:00:00Z", 1781568000):
        with pytest.raises(TypeError, match="UTCDateTime takes a datetime"):
            type_.process_bind_param(bad, None)
    assert type_.process_bind_param(None, None) is None


# ── the persisted row ───────────────────────────────────────────────────────

#: (write zone, read zone, naive instant written, calendar day, ISO year+week).
#: Each case is a day AND an ISO-week flip at the baseline: the summer and winter
#: rows land on a Monday, so a positive-offset session pushed them back into the
#: previous Sunday and the previous training week; the third is a Sunday late
#: enough that a negative-offset session pushed it forward into the next Monday.
PERSISTED_CASES = [
    ("summer monday midnight", COPENHAGEN, LOS_ANGELES, dt.datetime(2026, 6, 15), dt.date(2026, 6, 15), (2026, 25)),
    ("winter monday midnight", COPENHAGEN, UTC_ZONE, dt.datetime(2026, 1, 5), dt.date(2026, 1, 5), (2026, 2)),
    (
        "sunday late, negative offset",
        LOS_ANGELES,
        COPENHAGEN,
        dt.datetime(2026, 6, 14, 23, 30),
        dt.date(2026, 6, 14),
        (2026, 24),
    ),
]


@pytest.mark.parametrize(
    "label,write_zone,read_zone,written,day,iso",
    PERSISTED_CASES,
    ids=[case[0] for case in PERSISTED_CASES],
)
def test_persisted_activity_keeps_its_day_and_iso_week(engine, label, write_zone, read_zone, written, day, iso):
    with _session_at(engine, write_zone) as session:
        activity_id = _activity(session, started_at=written, key=f"i209-{uuid.uuid4().hex[:8]}")

    # A DIFFERENT session zone on the way back out: the stored instant must not
    # depend on either end's rendering zone.
    with _session_at(engine, read_zone) as session:
        row = session.get(ActivityResult, activity_id)
        assert row.started_at == written, label
        assert row.started_at.tzinfo is None, "the read convention is naive UTC"
        assert row.started_at.date() == day, label
        assert row.started_at.isocalendar()[:2] == iso, label

        # …and the stored value itself, asked for in a way no session zone can
        # colour: seconds since the epoch is the same number in every zone.
        epoch = session.execute(
            select(extract("epoch", ActivityResult.started_at)).where(ActivityResult.id == activity_id)
        ).scalar_one()
        assert float(epoch) == written.replace(tzinfo=UTC).timestamp(), label


def test_a_naive_window_bound_selects_the_same_rows_at_any_session_zone(engine):
    """The other half of the blast radius: comparison bounds, not just writes.

    Every analytics window (`activity_history`, the dose slices, the threshold
    candidate reads) compares a naive-UTC bound against ``started_at``. The bound
    is bound through this very type, so at the baseline a non-UTC session widened
    the window by the session's offset and pulled in the previous evening's rows.
    """
    with _session_at(engine, UTC_ZONE) as session:
        for hour, key in ((dt.datetime(2026, 6, 14, 22), "a"), (dt.datetime(2026, 6, 14, 23, 30), "b")):
            _activity(session, started_at=hour, key=f"i209-w-{key}")
        wanted = _activity(session, started_at=dt.datetime(2026, 6, 15, 0, 30), key="i209-w-c")

    with _session_at(engine, COPENHAGEN) as session:
        found = (
            session.execute(
                select(ActivityResult.id).where(ActivityResult.started_at >= dt.datetime(2026, 6, 15))
            )
            .scalars()
            .all()
        )
    assert found == [wanted], "a naive bound must mean the UTC instant, not local midnight"


def test_a_nullable_column_still_stores_none_at_a_non_utc_session(engine):
    """``None`` where nullable stays SQL NULL — the bind hook must not touch it."""
    with _session_at(engine, COPENHAGEN) as session:
        session.add(
            User(subject="issue-209@example.com", email=None, athlete_id=DEFAULT_ATHLETE_ID, routines_paused_at=None)
        )
        session.flush()

    with _session_at(engine, LOS_ANGELES) as session:
        row = session.execute(select(User).where(User.subject == "issue-209@example.com")).scalar_one()
        assert row.routines_paused_at is None
        # The NOT NULL server defaults (func.now()) are untouched by the bind hook
        # and still read back in the naive-UTC convention.
        assert row.created_at.tzinfo is None and row.last_seen_at.tzinfo is None


def test_rls_still_scopes_a_row_written_under_a_non_utc_session(engine):
    """Setting the session zone must not disturb the per-transaction tenant stamp.

    ``SET LOCAL TIME ZONE`` runs inside the same transaction as the ``begin``-event
    ``set_config('app.athlete_id', …)``; if it reset or preceded that stamp the row
    would land unscoped. It does not — the row is the default athlete's, and the
    other athlete cannot see it.
    """
    with use_athlete(OTHER_ATHLETE), session_scope(engine) as session:
        if session.get(Athlete, OTHER_ATHLETE) is None:
            session.add(Athlete(id=OTHER_ATHLETE, name="issue-209 other"))

    with use_athlete(DEFAULT_ATHLETE_ID), _session_at(engine, COPENHAGEN) as session:
        activity_id = _activity(session, started_at=dt.datetime(2026, 6, 15), key="i209-rls")

    with use_athlete(OTHER_ATHLETE), _session_at(engine, COPENHAGEN) as session:
        assert session.get(ActivityResult, activity_id) is None

    with use_athlete(DEFAULT_ATHLETE_ID), _session_at(engine, LOS_ANGELES) as session:
        row = session.get(ActivityResult, activity_id)
        assert row is not None and row.athlete_id == DEFAULT_ATHLETE_ID
        assert row.started_at == dt.datetime(2026, 6, 15)
