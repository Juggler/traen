"""The brief gate of the plan writes (package 4, A.2): read before write.

``put_sessions`` and ``put_plan_items`` take the ``brief_token`` a ``plan_brief`` returned. None is
``NO_BRIEF``; one that is stale, expired, forged or another athlete's is ``STALE_BRIEF``
(``traen.app.mcp.brief_token``). Both name ``plan_brief`` as the repair and write nothing. The gate is
the adapters': the core writes take no token, so the test seeds are untouched. ``plan_revert`` is not
gated, so it hands out no token either.

**Where the marks are compared.** The token signs two (``brief_token.BriefMarks``): the item stamp
and the athlete-input mark. Both writes compare both under the athlete's item lock, in their own
transaction, the stamp first, so an item change keeps its words and new input from the athlete says
so (``input_log.ATHLETE_WROTE``, the item write's words too). The item write does so in the core,
which raises ``input_log.InputMoved`` for its adapter to answer here. The session write's core may
not import the item store's write, so the comparison is handed to it (:func:`brief_check`) and runs
as that transaction's first statement; a first comparison here, before the write's own checks, only
answers early. A session write moves neither mark, so its token stays good. **When only the
athlete's input moved**, the refusal (:func:`input_moved`, for both writes) opens with
``ATHLETE_WROTE``, lists that input (``input_log.input_news``: as many of the latest inputs as the
mark moved by, at most ten lines, oldest first), and carries a fresh token signed with
the marks the write read under the item lock, then :data:`RETRY_WITH_TOKEN`: one informed retry
instead of a brief re-read after every input. The early comparison takes the item lock too. A moved
item stamp keeps its refusal and no token. **Lock order: the athlete's item lock, then the week
rows** (and then whatever a row's trigger takes). Nothing takes the item lock while holding a
week's, and no second connection holds it (WORKLOG D150). The wait is bounded
(``db.scoped.LOCK_WAIT``), on every plan write and its forms of ``plan_revert``: a write whose wait
runs out is ``BUSY``, a named retry (:func:`refused_when_busy`), and has written nothing.

A refusal is logged by its tool and code, never its message, which may quote what the caller sent
or, after the athlete's input, what the athlete wrote.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

import structlog
from pydantic import AfterValidator, Field
from sqlalchemy.exc import DBAPIError

from traen.db.errors import LOCK_NOT_AVAILABLE, error_fields
from traen.refusal import CodedRefused
from traen.schemas.plan_items import ID_MAX_CHARS
from traen.schemas.storable import CANNOT_BE_STORED, storable

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from traen.app.mcp.brief_token import BriefMarks
    from traen.interactions.input_log import InputMoved

logger = structlog.get_logger(__name__)

#: ``brief`` as both writes publish it. Optional in the schema on purpose: a missing one must reach
#: the named refusal, not a validation error that names no repair.
BriefToken = Annotated[
    str | None, Field(max_length=2_000, description="Required: the brief_token plan_brief returned.")
]


def _an_id(value: str) -> str:
    if len(value) > ID_MAX_CHARS:
        raise ValueError(f"an id is at most {ID_MAX_CHARS} characters")
    if not storable(value):
        raise ValueError(f"an id holds {CANNOT_BE_STORED}")
    return value


#: An id a plan tool takes. Checked where the arguments are validated and left out of the schema,
#: which every conversation pays for: no real id comes near the cap.
PlanId = Annotated[str, AfterValidator(_an_id)]


#: How a refusal for the athlete's new input ends, after its fresh token.
RETRY_WITH_TOKEN = ("Nothing was written. Send the same call again with this brief_token as brief; "
                    "list_interactions and recent_activities read more.")


def refused(tool: str, code: str, message: str) -> CodedRefused:
    """A plan tool's refusal with its stable code, logged by that code alone."""
    logger.info("plan_tool_refused", tool=tool, code=code)
    return CodedRefused(code, message)


@contextmanager
def refused_when_busy(tool: str) -> Iterator[None]:
    """A write whose wait for a lock ran out, as ``BUSY``: a plan write's, or a tool's that links an activity to
    its session (``traen.sync.plan_match.lock_plan_week``). Its one transaction rolled back, so nothing was
    written and the same call may be sent again."""
    try:
        yield
    except DBAPIError as exc:
        if error_fields(exc)[1] != LOCK_NOT_AVAILABLE:
            raise
        raise refused(tool, "BUSY", "another write of this athlete's is still running, and this one stopped waiting "
                                    "for it. Send the same call again. Nothing was written.") from None


def signed_marks(tool: str, brief: str | None, athlete_id: UUID) -> BriefMarks:
    """The marks of a brief token that is this athlete's and within its day; refused otherwise."""
    from traen.app.mcp.brief_token import BriefTokenRefused, marks_of

    try:
        return marks_of(brief, athlete_id)
    except BriefTokenRefused as exc:
        raise refused(tool, exc.code, exc.message) from None


def require_current_brief(tool: str, brief: str | None, athlete_id: UUID) -> BriefMarks:
    """The gate before a session write's own checks: the token, then its marks against the athlete's
    item revision count and input mark as they stand, under the item lock. Returns the marks, for
    :func:`brief_check` to compare again where it counts. Inside the athlete's scope."""
    from traen.coach.items.write import lock_items
    from traen.db.session import open_session

    expected = signed_marks(tool, brief, athlete_id)
    with refused_when_busy(tool), open_session() as session:
        lock_items(session)
        _compare(tool, session, expected, athlete_id)
    return expected


def brief_check(tool: str, expected: BriefMarks, athlete_id: UUID) -> Callable[[Session], None]:
    """What a session write runs as its transaction's first statement: the athlete's item lock, held
    until that transaction ends, then the marks' comparison."""

    def check(session: Session) -> None:
        from traen.coach.items.write import lock_items

        lock_items(session)
        _compare(tool, session, expected, athlete_id)

    return check


def input_moved(tool: str, athlete_id: UUID, moved: InputMoved) -> CodedRefused:
    """``STALE_BRIEF`` for new input from the athlete alone: ``ATHLETE_WROTE``, the input, a fresh
    token signed with the marks ``moved`` read under the item lock, then :data:`RETRY_WITH_TOKEN`.
    Logged by its code alone (:func:`refused`)."""
    from traen.app.mcp.brief_token import sign
    from traen.interactions.input_log import ATHLETE_WROTE

    token = sign(athlete_id, moved.stamp, moved.inputs)
    news = "\n".join(moved.news) if moved.news else "(none listed; list_interactions reads it)"
    return refused(tool, "STALE_BRIEF", f"{ATHLETE_WROTE}:\n{news}\nbrief_token: {token}\n{RETRY_WITH_TOKEN}")


def _compare(tool: str, session: Session, expected: BriefMarks, athlete_id: UUID) -> None:
    from traen.app.mcp.brief_token import BRIEF_REPAIR
    from traen.interactions.input_log import InputMoved, input_mark, input_news
    from traen.plan.items_read import revision_count

    stamp = revision_count(session)
    if stamp != expected.stamp:
        raise refused(tool, "STALE_BRIEF", f"the plan's items changed since the brief was built. {BRIEF_REPAIR}")
    inputs = input_mark(session)
    if inputs != expected.inputs:
        news = input_news(session, inputs - expected.inputs)
        raise input_moved(tool, athlete_id, InputMoved(stamp, inputs, news))
