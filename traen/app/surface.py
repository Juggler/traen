"""Which surface made a tool call, and so who authored its write.

A tool call names its calling surface — the athlete's own Claude on /mcp (``mcp``), the
in-app coach chat (``coach``, ``traen.chat``) or the reader that checks its weekly review
(``check``, ``traen.chat.check``, which is given no tool that writes) — and every tool write
takes its author from it (``write_author``, ``write-authors``). The handler
(``traen.app.mcp.toolspec``) captures the surface in its closure, like the subject
(``traen.db.tenancy``), and sets it with ``use_tool_caller``. A surface whose athlete can stop
a reply says so with ``use_given_up``.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar

from traen.refusal import Refused


class NoSurfaceError(Refused):
    """A tool call that names no calling surface: nothing was written.

    Every tool call names its surface — the athlete's own Claude on /mcp (``mcp``)
    (``traen.app.mcp.toolspec.build_specs``), so a call without one has no author and no
    rights."""

    code = "NO_SURFACE_ERROR"

    def __init__(self, what: str) -> None:
        super().__init__(
            f"{what} refused: this tool call names no calling surface. Every tool call names one — the "
            "athlete's own Claude on /mcp (mcp). Nothing was written."
        )


# Which SURFACE is calling a tool (step 7): "mcp" for the athlete's own Claude through the
# traen plugin, "coach" for the in-app coach chat (traen.chat.tools), and for a reader that writes
# nothing its own name: "check", of the weekly review (traen.chat.check), "opinion" (traen.opinion)
# and "subagent", which the coach starts (traen.chat.subagent). None off a tool call (the
# dashboard's own routes, the CLI), where no tool write is made. Captured in the tool handler's
# closure (like the subject), because contextvars set around a call do not reliably reach a
# callback the server schedules.
_current_tool_caller: ContextVar[str | None] = ContextVar("current_tool_caller", default=None)


def current_tool_caller() -> str | None:
    """The calling surface for this tool call, or None off a tool call."""
    return _current_tool_caller.get()


# Whether the caller still wants the answer: the coach chat sets it to its Stop (traen.chat.runtime). A tool call
# runs to its end whatever it says, so that what is recorded and what the history holds agree; only a wait that
# has not begun its work asks (traen.analytics.training_query.service).
_given_up: ContextVar[Callable[[], bool] | None] = ContextVar("given_up", default=None)


def given_up() -> bool:
    """Whether this tool call's caller has stopped waiting for its answer."""
    asked = _given_up.get()
    return asked is not None and asked()


@contextmanager
def use_given_up(asked: Callable[[], bool]):
    """Scope a block to a caller that ``asked`` says has given up or not (read from the tool's worker thread)."""
    token = _given_up.set(asked)
    try:
        yield
    finally:
        _given_up.reset(token)


def write_author() -> str:
    """Who made this write, as every tool records it: the calling surface, ``mcp`` (the
    athlete's own Claude on /mcp, ``traen.app.mcp``) or ``coach`` (the in-app coach chat,
    ``traen.chat``) — "every write names its real author".

    The one place a tool write learns its author: ``write-authors`` fails a tool module
    that spells an author itself. A call with no surface has no author, and is refused
    (:class:`NoSurfaceError`) rather than given one."""
    caller = current_tool_caller()
    if caller is None:
        raise NoSurfaceError("this write")
    return caller


#: The coarse channel each surface's records carry where a closed ``source`` list names it:
#: the in-app coach chat is the ``chat`` channel those lists already hold (session reports,
#: manual activities); every other surface is its own name.
_CHANNELS = {"coach": "chat"}


def channel_of(author: str) -> str:
    """The ``source`` on the records of the athlete's words that ``author`` enters (:data:`_CHANNELS`)."""
    return _CHANNELS.get(author, author)


def write_channel() -> str:
    """The coarse ``source`` a record of the athlete's words carries: ``mcp`` for the athlete's
    own Claude, ``chat`` for the in-app coach chat. The dashboard's own routes pass
    ``dashboard`` themselves; a tool never does. A call with no surface is refused
    (:class:`NoSurfaceError`)."""
    return channel_of(write_author())


@contextmanager
def use_tool_caller(caller: str | None):
    """Scope a block to a calling surface (the tool handler's wrapper)."""
    token = _current_tool_caller.set(caller)
    try:
        yield
    finally:
        _current_tool_caller.reset(token)
