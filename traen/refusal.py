"""The named refusal: what a tool raises when it deliberately refuses what its caller sent.

A ``ValueError``, so every ``except ValueError`` and the text the caller reads
(``ERROR: <message>``, ``traen.app.mcp.toolspec.tool_error_text``) are as a bare one gives:
raising it in place of ``ValueError(...)`` changes nothing the athlete's Claude sees. What it
adds is the intent, for the call recorder (``traen.app.mcp.calls.outcome_of``): a ``Refused``
is ``refused`` wherever it was raised, while a bare ``ValueError`` is a refusal only when
traen's own code raised it.
"""

from __future__ import annotations


class Refused(ValueError):
    """A deliberate refusal of a value the caller sent; the message is the whole answer."""


class CodedRefused(Refused):
    """A refusal with a stable code in front (``NO_BRIEF``, ``STALE_ITEM``, …): the plan store's
    tools and the brief gate raise it. The code is what a log keeps and what the call recorder
    tells two of them apart by; the message may quote the caller and is never logged."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
