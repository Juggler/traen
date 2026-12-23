"""The athlete's own heart-rate line, one row each (WORKLOG D307)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime
from traen.db.identity import athlete_id_column


class OwnHrLine(Base):
    """The line the hourly sync last fitted (``traen.sync.own_hr``) and how it held on the athlete's own rides:
    personal coefficients, so here and never in the repository. Derived from the recordings: a row is replaced by the
    next fit and removed when there is no longer a line, and deleting one costs nothing but the hour to the next.

    ``fitted`` is ``traen.analytics.response.own_hr.OwnHr``, read by a plan write alone. No page reads it: what a
    page shows is the range recorded on the plan's revision (``traen.pages.cache``: the table still carries the
    version trigger, since the module that reads it is one the pages import; it is written when it changes, daily
    and after a ride).
    """

    __tablename__ = "own_hr_lines"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    fitted: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fitted_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
