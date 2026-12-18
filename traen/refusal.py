"""The named refusal: what traen raises when it deliberately refuses what its caller sent.

Every deliberate refusal is a :class:`Refused` (``tests/traen/test_refusal_classes.py`` holds the
tools and the plan writers to it); anything else raised is an error. Each carries a stable
``code``: its class's own, unless the raise names a more specific one. The code is what is kept and
read: the call recorder classifies by the class and keeps the code (``traen.app.mcp.calls``), the
app gives a REST answer its status by the code and puts the code in the body
(``traen.app.refusals``), and the dashboard reads the code, never the words. The message is the
whole answer for the caller, may quote what the caller sent, and is never logged.

A ``ValueError``, so every ``except ValueError`` and the text the caller reads (``ERROR: <message>``,
``traen.app.mcp.toolspec.tool_error_text``) are as a bare one gives.
"""

from __future__ import annotations


class Refused(ValueError):
    """A deliberate refusal of what the caller sent; the message is the whole answer. ``code`` is the
    class's own (a subclass sets its own), or the one the raise names."""

    code: str = "REFUSED"

    def __init__(self, *args: object, code: str | None = None) -> None:
        super().__init__(*args)
        if code is not None:
            self.code = code


class CodedRefused(Refused):
    """A refusal whose message opens with its code (``NO_BRIEF: …``, ``STALE_ITEM: …``): the plan
    store's tools and the brief gate raise it, so the caller reads the code too. ``message`` is the
    text after it."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}", code=code)
        self.message = message
