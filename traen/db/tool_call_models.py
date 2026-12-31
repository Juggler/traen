"""The tool-call record: one row per call of a traen tool (migration ``8f75de16fc5b``).

Athlete-scoped (row-level security forced, the tenant policy) with no data-version trigger: no page
reads it, so it is in ``traen.pages.cache.UNREAD_TABLES`` (were it triggered, every call would empty
the page cache).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin

#: A tool's name as the database checks it (``ck_tool_call_tool``): a registered name, never free text.
TOOL_NAME_PATTERN = "^[a-z][a-z0-9_]{0,79}$"
#: How a call ended (``ck_tool_call_outcome``). ``refused_no_brief`` and ``refused_stale_brief`` are the
#: read-before-write gate's (``traen.app.tools.plan_gate``; ``traen.app.mcp.calls.outcome_of``).
TOOL_CALL_OUTCOMES = ("ok", "refused", "refused_no_brief", "refused_stale_brief", "error")
#: Who called (``ck_tool_call_caller``): the plugin at ``/mcp``, ``traen tool`` on the command line, the in-app
#: coach (``traen.chat``), the reader that checks its weekly review (``traen.chat.check``), the reader that gives a
#: second opinion (``traen.opinion``), or a subagent the coach started (``traen.chat.subagent``).
TOOL_CALL_CALLERS = ("mcp", "cli", "coach", "check", "opinion", "subagent")
#: The client, from a closed list derived from its User-Agent (``ck_tool_call_client_family``;
#: the mapping is ``traen.app.mcp.calls._FAMILY_MARKERS``).
TOOL_CALL_CLIENT_FAMILIES = ("claude-ai", "claude-code", "chatgpt", "other")
#: Which refusal, as the database checks it (``ck_tool_call_refusal_code``): a short stable code from
#: traen's own code, never text. Which code a call gets is ``traen.app.mcp.calls.refusal_code_of``;
#: the harness check ``refusal-codes`` holds every code traen raises to a literal that fits. The CHECK
#: is frozen in migration ``a7d3f9c2e614``: changing this needs a new migration
#: (``test_plan_change_log_schema`` reads the live CHECK against it).
REFUSAL_CODE_PATTERN = "^[A-Z][A-Z0-9_]{0,39}$"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ToolCall(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One call of a traen tool: which tool, when, how long, how it ended, who called.

    Never an argument, a result, a text or a raw client string: ``client_ref`` is the access token's
    ``c`` claim (``traen.app.mcp.oauth.client_ref``, 32 hex), ``client_family`` a closed list, both
    NULL from the command line. ``refusal_code`` says which refusal a refused call met (``BUSY``,
    ``STALE_BRIEF``, ``STRUCTURE_IN_PROSE``, ``PAST_OR_DONE_REFUSED``, ``INVALID_ARGUMENTS``, …): a
    code from traen's own code, never a message or anything the caller sent; NULL on every other
    outcome, on a row stored before it (migration ``a7d3f9c2e614``) and for a code that does not fit
    the pattern. The database holds it to both (``ck_tool_call_refusal_code``). The call recorder
    (``traen.app.mcp.calls.record_call``) writes the row from where every call passes
    (``traen.app.mcp.toolspec._make_handler``), for every caller, failing open;
    ``calls.outcome_of`` says when a call is ``refused`` and when it is an ``error``, and
    ``calls.refusal_code_of`` which code a refusal carries. The brief reads its caller's last
    answered ``plan_brief`` call (``traen.coach.items.brief``).
    """

    __tablename__ = "tool_calls"

    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    called_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    caller: Mapped[str] = mapped_column(String(10), nullable=False)
    client_ref: Mapped[str | None] = mapped_column(String(32), nullable=True)
    client_family: Mapped[str | None] = mapped_column(String(20), nullable=True)
    refusal_code: Mapped[str | None] = mapped_column(String(40), nullable=True)

    __table_args__ = (
        CheckConstraint(f"tool ~ '{TOOL_NAME_PATTERN}'", name="ck_tool_call_tool"),
        CheckConstraint("duration_ms >= 0", name="ck_tool_call_duration"),
        CheckConstraint(_in("outcome", TOOL_CALL_OUTCOMES), name="ck_tool_call_outcome"),
        CheckConstraint(_in("caller", TOOL_CALL_CALLERS), name="ck_tool_call_caller"),
        CheckConstraint("client_ref IS NULL OR client_ref ~ '^[0-9a-f]{32}$'", name="ck_tool_call_client_ref"),
        CheckConstraint(
            f"client_family IS NULL OR {_in('client_family', TOOL_CALL_CLIENT_FAMILIES)}",
            name="ck_tool_call_client_family",
        ),
        CheckConstraint(
            f"refusal_code IS NULL OR (outcome LIKE 'refused%' AND refusal_code ~ '{REFUSAL_CODE_PATTERN}')",
            name="ck_tool_call_refusal_code",
        ),
        Index("ix_tool_calls_called", "athlete_id", "called_at"),
    )
