"""Findings and corrections: code notes that something is off, and a correction lies over the recording
(WP47 PR 1, migration ``b8d2f4a6c913``).

Two athlete-scoped tables (row-level security forced, with the page-version trigger). Both are keyed like
``activity_flags``, by the provider's activity (``provider`` + ``provider_activity_id``) with no foreign
key to a row, so a retransform (which re-mints every result row) and a resync that drops and brings back a
raw both find them again. The rules that write and read them are ``traen.hr_quality``; this module only
stores.

**A correction is never deleted, only withdrawn** (``corrections-kept``): ``withdrawn_at`` with its
``withdraw_reason``, and a downgrade refuses while one exists. A finding is the detector's output, rewritten by
nothing but its status.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSON, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin

#: The one finding type this PR registers (``traen.hr_quality.registry``).
FINDING_TYPE_NAMES = ("hr_stretch",)
#: A finding's states: raised and unanswered, or answered by a standing correction.
FINDING_STATUSES = ("open", "corrected")
CORRECTION_CHANNELS = ("heart_rate",)
CORRECTION_METHODS = ("estimate_same_output", "estimate_drift_aware", "no_reading")
#: The methods that carry their parameters (``ck_correction_params``; migration ``d5a1c7e3f962``).
ESTIMATE_METHODS = ("estimate_same_output", "estimate_drift_aware")
CORRECTION_AUTHORS = ("job", "athlete", "operator")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Finding(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """What the detector found on one recording: its type and shape, the stretch ``[start_s, end_s)`` in elapsed
    seconds, the detector's version and the numbers that triggered it. Written at the transform and by
    ``traen findings scan``, once per shape, stretch and version (``uq_finding_stretch``)."""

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
        # The key a correction's finding carries the athlete through (a foreign-key check bypasses RLS).
        UniqueConstraint("athlete_id", "id", name="uq_finding_athlete_id"),
        Index(
            "uq_finding_stretch",
            "athlete_id", "provider", "provider_activity_id", "finding_type", "shape", "start_s", "end_s",
            "detector_version",
            unique=True,
        ),
    )


class Correction(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """A correction of one channel over a stretch ``[start_s, end_s)`` of one recording: a layer the transform
    lays over the device's reading (``traen.hr_quality.layer``), never a change to the recording.

    ``method`` is ``estimate_same_output`` or ``estimate_drift_aware`` (``params`` holds that estimate's
    parameters; the second since migration ``d5a1c7e3f962``) or ``no_reading``;
    ``made_by`` is the job, the athlete or the operator; ``finding_id`` the finding it answers, if any. Two
    standing corrections of one channel never overlap (``traen.hr_quality.service`` refuses under the raw's
    lock). **Never deleted** (``corrections-kept``): undo stamps ``withdrawn_at`` with its reason.
    """

    __tablename__ = "corrections"

    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_activity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    start_s: Mapped[int] = mapped_column(Integer, nullable=False)
    end_s: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(String(30), nullable=False)
    params: Mapped[dict | None] = mapped_column(NullableJSON)
    made_by: Mapped[str] = mapped_column(String(20), nullable=False)
    finding_id: Mapped[uuid.UUID | None] = mapped_column()
    made_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    withdraw_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(_in("channel", CORRECTION_CHANNELS), name="ck_correction_channel"),
        CheckConstraint(_in("method", CORRECTION_METHODS), name="ck_correction_method"),
        CheckConstraint(_in("made_by", CORRECTION_AUTHORS), name="ck_correction_made_by"),
        CheckConstraint("start_s >= 0 AND end_s > start_s", name="ck_correction_stretch"),
        CheckConstraint(f"({_in('method', ESTIMATE_METHODS)}) = (params IS NOT NULL)", name="ck_correction_params"),
        CheckConstraint(
            "(withdrawn_at IS NULL) = (withdraw_reason IS NULL) "
            "AND (withdraw_reason IS NULL OR withdraw_reason ~ '[^[:space:]]')",
            name="ck_correction_withdrawn",
        ),
        ForeignKeyConstraint(
            ["athlete_id", "finding_id"], ["findings.athlete_id", "findings.id"], name="fk_correction_finding",
        ),
        Index("ix_corrections_activity", "athlete_id", "provider", "provider_activity_id"),
    )
