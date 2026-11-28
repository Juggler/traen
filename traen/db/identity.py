"""Identity + the athlete-scoping building blocks (step 2b).

Every athlete-owned table carries an ``athlete_id`` FK to ``athletes``. Its value
defaults from the ``app.athlete_id`` Postgres session variable the session layer
stamps (see ``db.session.session_scope``), and Postgres RLS policies (added in the
2b migration) restrict every row to the athlete on the connection — so the
application never writes per-query ``WHERE athlete_id = …`` filters.

Two shapes of scoped table:

- **Simple-scoped** (surrogate/opaque PK): mix in ``AthleteScopedMixin`` — it adds
  ``athlete_id`` as an indexed non-PK column.
- **Natural-key / singleton**: call ``athlete_id_column(primary_key=True)`` in the
  table body so ``athlete_id`` is part of the composite primary key (two athletes
  can share the same ``iso_week`` / ``slug``).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime

# Fills athlete_id from the connection's app.athlete_id on insert (see session_scope).
ATHLETE_ID_DEFAULT = text("current_setting('app.athlete_id')::uuid")


def athlete_id_column(*, primary_key: bool = False) -> Mapped[uuid.UUID]:
    """A tenant-key column: FK to athletes, defaulted from the session variable.

    ``primary_key=True`` makes it part of a composite PK (natural-key/singleton
    tables); otherwise it is an indexed non-PK column (surrogate-PK tables).
    """
    return mapped_column(
        ForeignKey("athletes.id", ondelete="CASCADE"),
        nullable=False,
        server_default=ATHLETE_ID_DEFAULT,
        primary_key=primary_key,
        index=not primary_key,  # a PK column is already indexed by the PK
    )


#: The name ``seed_athlete`` gives an athlete row it creates; ``provision_user`` overwrites it
#: only when given a name. A reader that shows the name (the Profile) treats it as no name.
SEED_ATHLETE_NAME = "default"


class Athlete(Base):
    """A tenant. One per person, made by ``provision_user``; the CLI without
    ``TRAEN_SUBJECT`` uses the placeholder default (``traen.db.context``)."""

    __tablename__ = "athletes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # The athlete's calendar zone, an IANA name (``Europe/Copenhagen``). NULL means
    # the process zone the deployment pins (``TZ`` in the Dockerfile) — the
    # behaviour every athlete had before the column existed. Validated at the
    # write path (``traen.timezone.zone_from_name``: `traen athlete set-timezone`,
    # the `set_athlete_timezone` tool) and resolved ONCE per scope entry by
    # ``traen.db.context.use_athlete`` into ``traen.timezone.athlete_zone``, which
    # every day-keyed read converts through (audit §2.14).
    timezone: Mapped[str | None] = mapped_column(Text)
    # The athlete's sex, as recorded (the MCP pivot's D2): ONE input of ONE load formula,
    # the weighting of Banister's TRIMP in the HR load, on the sync transform and on the
    # forecast of an HR-only bout (``traen.transformers.garmin.hr_load_model``), and a row
    # on the dashboard Profile — nothing else (the harness's ``life-stage-boundary`` guard).
    # Migration ``fbecbbc02c79`` copied it verbatim from the season plan's
    # ``athlete_profile.sex``; since then only ``traen athlete set-sex`` writes it. NULL,
    # and any value but a female one, take the men's weighting, as they always have.
    sex: Mapped[str | None] = mapped_column(Text)


class User(Base):
    """An authenticated identity, mapped 1:1 to the athlete it acts as (step 3).

    ``subject`` is the OAuth subject (e.g. ``github|12345``). The app resolves the
    authenticated subject to ``athlete_id`` and runs the whole request inside
    ``use_athlete`` — so this table is the *only* place identity meets tenancy, and
    it is operator-scoped (no RLS), like the ``athletes`` registry.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    subject: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(Text)
    athlete_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("athletes.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # When this person last actually USED the app — engagement telemetry, read by
    # the operator (``traen users list``). It gates nothing. Stamped, throttled, by
    # ``traen.db.tenancy.record_seen`` from the human-driven surfaces only (the dashboard
    # beacon, non-GET REST, a tool call on /mcp). The server default makes provisioning
    # count as first sight, never NULL.
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # Set = this athlete's feed alarm is muted (`traen users pause`; only
    # `traen users resume` clears it): `traen doctor` does not fail on their dead
    # feed. The column keeps the name of what it first paused, the routines (WORKLOG D7).
    routines_paused_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AthleteScopedMixin:
    """Adds the tenant key to a surrogate-PK table (RLS enforces the scoping)."""

    athlete_id: Mapped[uuid.UUID] = athlete_id_column()
