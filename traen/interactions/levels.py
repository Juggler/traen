"""The answer to a check-in that its coach wants to look at before the weekly review (``questions.look_when``).

A check-in may name one: ``>=N`` or ``<=N`` on a 0-10 check-in, ``yes`` or ``no`` on a yes/no one. An answer the
athlete gives in the app that reaches it is an event between two reviews (``traen.coach.events``). Its coach sets it
for this athlete and this question; traen ships none and suggests none, so a number without one waits for the weekly
review. A free-text check-in takes none: words are always looked at. A day with no answer never reaches one.
A wake-up that waits for an answer names one the same way (``traen.coach.wake_ups``).
"""

from __future__ import annotations

import re

from traen.refusal import Refused

_LEVEL_RE = re.compile(r"(>=|<=)\s*([0-9]|10)")


def parse_level(kind: str, value: str, field: str = "look_when") -> str:
    """``value`` as it is stored for a check-in of ``kind``; refused, naming the caller's ``field``, where the kind
    takes none or another form."""
    said = value.strip().casefold()
    if kind == "text":
        raise Refused(f"a text check-in takes no {field}: the coach always reads the athlete's words")
    if kind == "bool":
        if said not in ("yes", "no"):
            raise Refused(f"{field} of a yes/no check-in is yes or no, not {value!r}")
        return said
    match = _LEVEL_RE.fullmatch(said)
    if match is None:
        raise Refused(f"{field} of a 0-10 check-in is >=N or <=N with N from 0 to 10, not {value!r}")
    return match[1] + match[2]


def reaches(level: str | None, value: str) -> bool:
    """Whether a stored answer reaches its check-in's ``level``: never without one."""
    if level is None:
        return False
    if level in ("yes", "no"):
        return value == level
    if not value.isdecimal():
        return False
    figure, bound = int(value), int(level[2:])
    return figure >= bound if level.startswith(">=") else figure <= bound


def stays_at(level: str | None, before: str | None, value: str) -> bool:
    """Whether an answer that reaches ``level`` says nothing new: the one before it reached it too, and this one goes
    no further."""
    if before is None or not reaches(level, before):
        return False
    if level in ("yes", "no"):
        return True
    return int(value) <= int(before) if level.startswith(">=") else int(value) >= int(before)
