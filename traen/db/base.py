import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, TypeDecorator, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


#: The JSON types for NULLABLE columns: a Python ``None`` persists as SQL NULL.
#:
#: SQLAlchemy's default (``none_as_null=False``) stores an explicitly assigned
#: ``None`` as the JSON scalar ``null`` — a value, not a NULL — so ``col IS NULL``,
#: ``count(col)`` and ``is_not(None)`` all lie and a census needs ``json_typeof``.
#: Every writer here assigns its columns explicitly (``sync.transform.write_result``
#: builds the whole ``ActivityResult`` row), which is how production accumulated
#: thousands of JSON ``null`` rows before 2026-09-02 (agent-data-pipeline audit
#: §2.11; migration d65e554ba82c converted the live rows). Reads never told the two
#: apart — both come back as ``None`` — so Python guards such as
#: ``activity.strength_sets or []`` stay correct and stay.
#:
#: Use these for every nullable JSON/JSONB column; the guard in
#: ``tests/traen/db/test_json_none_as_null.py`` fails a nullable column declared
#: with the bare type. NOT NULL JSON columns keep the bare ``JSON``: with
#: ``none_as_null=True`` an assigned ``None`` becomes a NOT NULL violation at flush
#: instead of a stored JSON ``null``, a change their writers have not been audited
#: for. (One shared instance per type is fine: SQLAlchemy types are stateless.)
NullableJSON = JSON(none_as_null=True)
NullableJSONB = JSONB(none_as_null=True)


class UTCDateTime(TypeDecorator):
    """A Postgres ``timestamptz`` the application sees as **naive UTC**.

    The whole codebase treats DB datetimes as naive UTC (the convention inherited
    from SQLite, which strips tzinfo on read — see `analytics/zones_view` and the
    stripping in `normalise_as_of`). Storage stays tz-aware (correct and
    unambiguous), but values are normalised to UTC and stripped of tzinfo on read
    so that convention holds unchanged on Postgres.

    The contract, enforced here in both directions so no caller has to know it:

    * **bind** — a NAIVE datetime *is* UTC and is stamped ``timezone.utc``; an
      AWARE one keeps its instant and is converted to UTC. Either way the driver
      sends an explicit offset, so the value no longer depends on the database
      session's ``TimeZone``.
    * **read** — always naive UTC, whatever zone the session renders in.

    Bind normalisation is not cosmetic. psycopg sends a naive ``datetime`` as an
    untyped ``timestamp``, which Postgres resolves against the SESSION ``TimeZone``
    on the way into a ``timestamptz`` column. Under a non-UTC session that silently
    moved the instant — a naive ``2026-06-15 00:00`` written with ``TimeZone``
    ``Europe/Copenhagen`` read back as ``2026-06-14 22:00``, changing the activity's
    day and its ISO week (#209).

    No stored row was ever shifted, and none needs repairing: nothing in this
    repository has ever set a session zone, and the deployment's zone was Neon's
    untouched default (``GMT``; ``pg_settings.source = 'default'``,
    ``pg_db_role_setting`` empty — checked read-only 2026-09-05). The process ``TZ``
    the image sets (``Europe/Copenhagen``) is the athlete-calendar zone and does NOT
    reach libpq — only ``PGTZ`` would, and it is set nowhere. So the shift has always
    been exactly zero in production. This removes the dependency rather than
    continuing to rely on a default nobody here controls; the rule is in
    ``wiki/data-pipeline.md`` ("The athlete's calendar").

    Anything that is not a ``datetime`` is refused rather than coerced: a bare
    ``date`` bound to a ``timestamptz`` is the same session-zone-dependent
    conversion in another costume.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(
                f"UTCDateTime takes a datetime (naive = UTC, or aware), not {type(value).__name__}: "
                f"{value!r}"
            )
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value


class TimestampMixin:
    # Stored tz-aware; read back as naive UTC (see UTCDateTime).
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
