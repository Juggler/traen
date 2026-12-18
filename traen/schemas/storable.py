"""What Postgres can store as text or inside jsonb: no NUL and no lone surrogate.

Both are refused before any SQL at every boundary athlete text enters by: the tool boundary
(``traen.app.mcp.toolspec``), the plan writes, and the dashboard's REST write bodies, each of which
is a ``StorableBody`` (a 422). A failed jsonb insert makes the server log the words beside the
character (``CONTEXT: JSON data…``), where athlete text must never go, and a failed text insert is a
500. ``tests/traen/app/test_rest_storable.py`` holds every ``/api`` write body to ``StorableBody``.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, model_validator

from traen.refusal import Refused

_CANNOT_STORE = re.compile(r"[\x00\U0000D800-\U0000DFFF]")

#: What a refusal says of such a text. It never quotes the text.
CANNOT_BE_STORED = "a character that cannot be stored (a NUL or a lone surrogate)"


def storable(text: str) -> bool:
    """Whether ``text`` can be stored as it is."""
    return _CANNOT_STORE.search(text) is None


def all_storable(value: object) -> bool:
    """Whether every string in a JSON value can be stored, a key at any depth included."""
    pending = [value]
    while pending:
        part = pending.pop()
        if isinstance(part, str):
            if not storable(part):
                return False
        elif isinstance(part, dict):
            pending += part.keys()
            pending += part.values()
        elif isinstance(part, list | tuple):
            pending += part
    return True


class StorableBody(BaseModel):
    """A dashboard REST write body: refused, as a 422 coded ``UNSTORABLE`` (``traen.app.refusals``), when
    any string in it (a key at any depth included) cannot be stored. Judged on the JSON as it arrives, so a
    field added later is covered without a word here.

    It runs before any field is read only while no subclass adds a ``mode="before"`` model validator
    of its own: pydantic (2.12) runs a subclass's before validator first, on the unchecked body. So a
    subclass must not add one that echoes a value (in its error or a log line); an ``after`` validator
    or a field validator runs after this check and is safe."""

    @model_validator(mode="before")
    @classmethod
    def _storable(cls, data: Any) -> Any:
        if not all_storable(data):
            raise Refused(f"the body holds {CANNOT_BE_STORED}", code="UNSTORABLE")
        return data
