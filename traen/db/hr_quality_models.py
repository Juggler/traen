"""Findings: what the heart-rate detector notes about a recording (WP47 PR 1, migration ``b8d2f4a6c913``).

One athlete-scoped table (row-level security forced, with the page-version trigger), keyed like
``activity_flags``, by the provider's activity (``provider`` + ``provider_activity_id``) with no foreign key to
a row, so a retransform (which re-mints every result row) and a resync that drops and brings back a raw both
find its findings again. The rule that writes it is ``traen.hr_quality``; this module only stores. A finding is
the detector's output, rewritten by nothing.

The correction layer that answered a finding, its evaluation job and its ``corrections`` table were dropped on
the owner's word of 2026-11-29 (``wiki/decisions.md`` D197): the table stays in the schema, named by nothing but
:data:`_CORRECTIONS`, until the next release's migration drops it.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSON, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import ATHLETE_ID_DEFAULT, AthleteScopedMixin

#: The one finding type (``traen.hr_quality.service``).
FINDING_TYPE_NAMES = ("hr_stretch",)
#: A finding's states as the constraint holds them. Every finding is ``open``: ``corrected`` (answered by a
#: standing correction) is no longer reachable, since the corrections were dropped (owner, 2026-11-29).
FINDING_STATUSES = ("open", "corrected")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Finding(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """What the detector found on one recording: its type and shape, the stretch ``[start_s, end_s)`` in elapsed
    seconds, the detector's version and the numbers that triggered it. Written at the transform and by
    ``traen findings scan``, once per shape, stretch and version (``uq_finding_stretch``), always ``open``
    (:data:`FINDING_STATUSES` says why)."""

    __tablename__ = "findings"

    finding_type: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_activity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    shape: Mapped[str] = mapped_column(String(30), nullable=False)
    start_s: Mapped[int] = mapped_column(Integer, nullable=False)
    end_s: Mapped[int] = mapped_column(Integer, nullable=False)
    detector_version: Mapped[int] = mapped_column(Integer, nullable=False)
    numbers: Mapped[dict] = mapped_column(JSON, nullable=False)
    #: The output channel the detector read (``power``), or None.
    output_channel: Mapped[str | None] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    found_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    status_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(_in("finding_type", FINDING_TYPE_NAMES), name="ck_finding_type"),
        CheckConstraint(_in("status", FINDING_STATUSES), name="ck_finding_status"),
        CheckConstraint("start_s >= 0 AND end_s > start_s", name="ck_finding_stretch"),
        # The key the dropped corrections' ``fk_correction_finding`` names; it leaves with that table.
        UniqueConstraint("athlete_id", "id", name="uq_finding_athlete_id"),
        Index(
            "uq_finding_stretch",
            "athlete_id", "provider", "provider_activity_id", "finding_type", "shape", "start_s", "end_s",
            "detector_version",
            unique=True,
        ),
    )


#: The ``corrections`` table, which nothing reads or writes: kept in the metadata, as the migrations left it, only
#: so the models still state the schema (``tests/traen/db/test_head_schema.py``), and it leaves with the next
#: release's migration (the two-release rule, ``wiki/operations.md``).
_CORRECTIONS = Table(
    "corrections",
    Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("athlete_id", Uuid, nullable=False, server_default=ATHLETE_ID_DEFAULT, index=True),
    Column("provider", String(50), nullable=False),
    Column("provider_activity_id", String(255), nullable=False),
    Column("channel", String(20), nullable=False),
    Column("start_s", Integer, nullable=False),
    Column("end_s", Integer, nullable=False),
    Column("method", String(30), nullable=False),
    Column("params", NullableJSON),
    Column("made_by", String(20), nullable=False),
    Column("finding_id", Uuid),
    Column("made_at", UTCDateTime, server_default=func.now(), nullable=False),
    Column("withdrawn_at", UTCDateTime),
    Column("withdraw_reason", Text),
    CheckConstraint(_in("channel", ("heart_rate",)), name="ck_correction_channel"),
    CheckConstraint(
        _in("method", ("estimate_same_output", "estimate_drift_aware", "no_reading")), name="ck_correction_method"
    ),
    CheckConstraint(_in("made_by", ("job", "athlete", "operator")), name="ck_correction_made_by"),
    CheckConstraint("start_s >= 0 AND end_s > start_s", name="ck_correction_stretch"),
    CheckConstraint(
        f"({_in('method', ('estimate_same_output', 'estimate_drift_aware'))}) = (params IS NOT NULL)",
        name="ck_correction_params",
    ),
    CheckConstraint(
        "(withdrawn_at IS NULL) = (withdraw_reason IS NULL) "
        "AND (withdraw_reason IS NULL OR withdraw_reason ~ '[^[:space:]]')",
        name="ck_correction_withdrawn",
    ),
    ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
    ForeignKeyConstraint(
        ["athlete_id", "finding_id"], ["findings.athlete_id", "findings.id"], name="fk_correction_finding",
    ),
    Index("ix_corrections_activity", "athlete_id", "provider", "provider_activity_id"),
)
