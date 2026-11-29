"""A current brief token for a test whose subject is what a plan write does after the gate.

The token is a real one, signed as ``plan_brief`` signs it (the athlete, their item revision count
and input mark, the clock now), without the cost of building the brief's text. Take it under the clock the write
runs at: the token ages by that clock.
"""

from __future__ import annotations

from contextlib import nullcontext

from traen.app.mcp.brief_token import sign
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, use_subject
from traen.interactions.input_log import input_mark
from traen.plan.items_read import revision_count


def current_brief(subject: str | None = None) -> str:
    """The token for ``subject``, or for the subject in scope when none is named."""
    with use_subject(subject) if subject else nullcontext():
        with athlete_context() as athlete_id, open_session() as session:
            return sign(athlete_id, revision_count(session), input_mark(session))


def with_brief(name: str, args: dict, subject: str | None = None) -> dict:
    """A tool call's arguments, a current ``brief`` added when the tool is gated and none is given."""
    if name in ("put_sessions", "put_plan_items") and "brief" not in args:
        return {**args, "brief": current_brief(subject)}
    return args
