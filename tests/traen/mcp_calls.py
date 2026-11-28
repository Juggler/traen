"""A tool call exactly as ``/mcp`` makes it, for the tests that drive a tool through its handler.

``build_specs(subject, caller="mcp", allow={name})`` is the one published spec, scoped to the
athlete the token would name; its handler validates the arguments against the tool's contract and
runs the tool. ``clock`` freezes the process clock around the call (``tick=False``); ``None`` keeps
the test's own. A gated write (``put_sessions``, ``put_plan_items``) without a ``brief`` gets a
current one, taken under that clock (``plan_brief_token.with_brief``); ``fill_brief=False`` sends
the arguments as given, for a test of the gate itself.
"""

from __future__ import annotations

import datetime as dt
import json
from contextlib import nullcontext

import anyio
import time_machine

from tests.traen.plan_brief_token import with_brief
from traen.app.mcp.toolspec import ToolExecutionResult, build_specs


class ToolError(Exception):
    """A refused call; its message is the text the athlete's Claude reads."""


def mcp_result(subject: str, name: str, args: dict | None = None, *, clock: dt.datetime | None = None,
               caller: str = "mcp", fill_brief: bool = True) -> ToolExecutionResult:
    """The handler's answer, refused or not."""
    (spec,) = build_specs(subject, caller=caller, allow={name})
    with time_machine.travel(clock, tick=False) if clock is not None else nullcontext():
        args = with_brief(name, args or {}, subject) if fill_brief else args or {}
        return anyio.run(spec.handler, args)


def mcp_call(subject: str, name: str, args: dict | None = None, *, clock: dt.datetime | None = None,
             fill_brief: bool = True) -> dict:
    """The answer's JSON; a refusal raises :class:`ToolError`."""
    result = mcp_result(subject, name, args, clock=clock, fill_brief=fill_brief)
    if result.is_error:
        raise ToolError(result.output)
    return json.loads(result.output)
