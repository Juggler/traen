"""The maxes the athlete typed in on the Strength screen (WORKLOG D317)."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, Float, Index, SmallInteger, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin

#: The most reps a typed max may have: more say too little of one rep to be called a max.
MOST_MAX_REPS = 5


class StrengthMax(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The most the athlete lifted for ``reps`` reps, with none left, on ``lifted_on``: their own word beside the
    logged sets, and read with them (``traen.analytics.strength_history``). One rep is a test; two to five are read
    through the curve.

    ``exercise_key`` is ``strength_history.exercise_key``. A row is never changed or deleted: taken back or typed
    again for the same day and reps, it is withdrawn (``withdrawn_at``) and counts for nothing. It is not counted
    as input for the plan brief (``traen.interactions.input_log``): a plan write reads the rep max where it sets a
    weight, in the query table ``strength_exercises``.
    """

    __tablename__ = "strength_maxes"

    exercise_key: Mapped[str] = mapped_column(Text, nullable=False)
    reps: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    load: Mapped[float] = mapped_column(Float, nullable=False)
    load_unit: Mapped[str] = mapped_column(Text, nullable=False)
    lifted_on: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(f"reps BETWEEN 1 AND {MOST_MAX_REPS}", name="ck_strength_max_reps"),
        CheckConstraint("load BETWEEN 0.5 AND 1000", name="ck_strength_max_load"),
        CheckConstraint("load_unit IN ('kg', 'lb')", name="ck_strength_max_unit"),
        Index("ix_strength_maxes_live", "athlete_id", "lifted_on", postgresql_where=text("withdrawn_at IS NULL")),
    )
