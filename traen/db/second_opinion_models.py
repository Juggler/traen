"""Second opinions on a training decision (idea 22): what a coach asked, what the reader said, what the coach did.

One row per question a coach asked before it wrote a block, a taper or a return to the plan (``traen.opinion``). The
row is also the job: queued by the tool, worked by the app's runner through ``traen.job_queue`` (``status``,
``attempts``, ``claim_token``, ``heartbeat_at``), and settled once, ``done`` or ``failed`` with a code.

``asked``, ``report`` and ``answers`` hold text about the athlete, so the read-only role reads this table by column
(``traen.db.readonly_grants.COLUMN_FENCED_TABLES``): the decision, the dates, how it ended and the counts, never a
word. A row is kept: the app role cannot delete one (``NO_DELETE_TABLES``), and nothing changes a settled report. No
stored page reads it (``traen.pages.cache.UNREAD_TABLES``): the athlete sees it under Memory, read as it is served.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSONB, UTCDateTime
from traen.db.identity import AthleteScopedMixin

#: The decisions that take one (``ck_second_opinion_decision``): a closed list, a convention (E-S335).
OPINION_DECISIONS = ("block", "taper", "return")
#: The coaches that ask: the in-app coach, and the athlete's own Claude at ``/mcp``.
OPINION_CALLERS = ("coach", "mcp")
#: The reader itself, as its own tool calls are recorded (``tool_calls.caller``).
OPINION_READER = "opinion"
OPINION_STATUSES = ("queued", "running", "done", "failed")
OPEN_OPINION_STATUSES = ("queued", "running")
#: What a coach did with a point.
OPINION_ANSWERS = ("changed", "partly", "kept")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SecondOpinion(AthleteScopedMixin, Base):
    """One second opinion.

    ``asked`` is ``{draft, told, reasons}``, as the coach sent them; ``report`` the reader's answer as code kept it
    (``traen.opinion.report.Report``), None until it is ``done``. ``answers`` is a list that only grows, each entry
    ``{point, did, why, at, by}``: the latest for a point counts, and ``changed``, ``partly`` and ``kept`` count those.
    ``material``, ``choices`` and ``withdrawn`` count the report's points.
    """

    __tablename__ = "second_opinions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # o_<hex>
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    caller: Mapped[str] = mapped_column(String(10), nullable=False)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    asked: Mapped[dict] = mapped_column(JSONB, nullable=False)

    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="queued")
    error: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    claim_token: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    report: Mapped[dict | None] = mapped_column(NullableJSONB, nullable=True)
    material: Mapped[int | None] = mapped_column(Integer, nullable=True)
    choices: Mapped[int | None] = mapped_column(Integer, nullable=True)
    withdrawn: Mapped[int | None] = mapped_column(Integer, nullable=True)

    answers: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    changed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    partly: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    kept: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    __table_args__ = (
        CheckConstraint(_in("caller", OPINION_CALLERS), name="ck_second_opinion_caller"),
        CheckConstraint(_in("decision", OPINION_DECISIONS), name="ck_second_opinion_decision"),
        CheckConstraint(_in("status", OPINION_STATUSES), name="ck_second_opinion_status"),
        CheckConstraint("ends_on >= starts_on", name="ck_second_opinion_dates"),
        CheckConstraint("(status = 'done') = (report IS NOT NULL)", name="ck_second_opinion_report"),
        Index("ix_second_opinions_created", "athlete_id", "created_at"),
        # One at a time: the tool says so with a code; this holds it when two calls race.
        Index("uq_second_opinion_open", "athlete_id", unique=True, postgresql_where=text(
            _in("status", OPEN_OPINION_STATUSES))),
    )
