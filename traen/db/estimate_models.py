"""What AI agents estimate the athlete could do now (WORKLOG D318)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin


class AiEstimate(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One agent's estimate of one sport on one day: the whole curve and the four limits between the five zones.

    Read and written through ``traen.analytics.ai_estimates`` alone, which holds the points and the checks. Never
    evidence for a threshold, a zone, a target or a load (``confined-names``). The same agent, sport and day again
    replaces the row: no revision is kept, since the next week's estimate is the revision.
    """

    __tablename__ = "ai_estimates"

    sport: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_on: Mapped[date] = mapped_column(Date, nullable=False)
    #: The agent, as it names itself: ``opus-1``.
    source: Mapped[str] = mapped_column(Text, nullable=False)
    #: Point -> watts, or seconds per km for a run.
    curve: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    #: ``Z1/Z2`` … ``Z4/Z5`` -> watts, or seconds per km for a run.
    zones: Mapped[dict[str, float]] = mapped_column(JSONB, nullable=False)
    #: The agent's own words on the sessions that counted most.
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint("sport IN ('bike', 'run')", name="ck_ai_estimate_sport"),
        CheckConstraint("source ~ '^[a-z0-9-]{1,40}$'", name="ck_ai_estimate_source"),
        CheckConstraint("char_length(evidence) BETWEEN 1 AND 600", name="ck_ai_estimate_evidence"),
        UniqueConstraint("athlete_id", "sport", "estimated_on", "source", name="uq_ai_estimates_one_a_day"),
    )
