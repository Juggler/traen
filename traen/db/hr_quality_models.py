"""Findings: what the heart-rate detector notes about a recording (WP47 PR 1, migration ``b8d2f4a6c913``).

One athlete-scoped table (row-level security forced, with the page-version trigger), keyed like
``activity_flags``, by the provider's activity (``provider`` + ``provider_activity_id``) with no foreign key to
a row, so a retransform (which re-mints every result row) and a resync that drops and brings back a raw both
find its findings again. The rule that writes it is ``traen.hr_quality``; this module only stores. A finding is
the detector's output, rewritten by nothing (a run whose heart rate the transform has since discarded in part keeps only
what the detector raises on the rest).

The correction layer that answered a finding and its evaluation job were removed on the owner's word of
2026-11-29 (``wiki/decisions.md`` D197); migration ``8f11c162d9eb`` dropped its ``corrections`` table.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin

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
        Index(
            "uq_finding_stretch",
            "athlete_id", "provider", "provider_activity_id", "finding_type", "shape", "start_s", "end_s",
            "detector_version",
            unique=True,
        ),
    )

