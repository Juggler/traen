"""Athlete feedback table — the "submit a suggestion" channel.

A single free-text box on the dashboard (under Profile) where an athlete reports
a bug or suggests an improvement. Like the rest of the interactive layer this is
one Postgres table, athlete-scoped by RLS: written from the browser
(``POST /api/suggestions``) and read back by the same athlete. There is no length
cap on ``body`` (Text) and no attachments — plain text only.
"""

from __future__ import annotations

from sqlalchemy import Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base
from traen.db.identity import AthleteScopedMixin


class Suggestion(AthleteScopedMixin, Base):
    """One athlete-submitted suggestion or bug report (append-only)."""

    __tablename__ = "suggestions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)  # no length cap
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="idea")  # idea | bug | other
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="athlete")
    created_at: Mapped[str] = mapped_column(Text, nullable=False, index=True)  # ISO-8601

    # Dead columns, kept for the schema package (WP32): the GitHub issue mirror wrote
    # them until WP30 step 5 removed it. Nothing reads or writes them now, so every new
    # row keeps the server default `issue_status = 'pending'` and NULLs in the other
    # three. Older rows hold the mirror's last outcome (pending | created | failed |
    # skipped | unknown). Dropping them is a stacked migration, not an edit here.
    issue_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    issue_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    issue_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue_error: Mapped[str | None] = mapped_column(Text, nullable=True)  # truncated diagnostic
