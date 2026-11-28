"""The session toolkit's segment-id grammar (#320), at the bottom of the stack.

``warmup | cooldown | steady | rep:N | rest:N | work:N | recovery:N |
unmatched:N | t:START-END`` — every toolkit read takes these ids. The tool module
that publishes the grammar and the toolkit's result models share this one
definition; ``session_analysis.py`` re-exports the matcher and the span and
validation helpers (import from either).

**One pattern, two readers** (the toolkit evaluation's item 5, 2026-10-17):
:data:`SEGMENT_ID_PATTERN` is the text :func:`validate_segment_id` full-matches and
the pattern ``session_stats`` publishes for each segment it takes
(:data:`SegmentId`), so the grammar a caller is shown and the one a call is held
to cannot differ. It is written to read the same in Python and in ECMA-262 (a
JSON Schema pattern's dialect): ``[0-9]``, not ``\\d`` (which matches other
scripts' digits in Python), anchored and full-matched (Python's ``$`` also
matches before a trailing newline).
"""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import AfterValidator, WithJsonSchema

SEGMENT_ID_PATTERN = r"^(?:warmup|cooldown|steady|(?:rep|rest|work|recovery|unmatched):[1-9][0-9]*|t:[0-9]+-[0-9]+)$"
SEGMENT_ID_RE = re.compile(SEGMENT_ID_PATTERN)

#: The explicit-span form: ``t:START-END``, seconds from the stream's start,
#: END exclusive.
SPAN_PREFIX = "t:"

#: What a refusal names: every form the grammar takes.
SEGMENT_ID_FORMS = "warmup | cooldown | steady | rep:N | rest:N | work:N | recovery:N | unmatched:N | t:START-END"


def is_span_id(segment_id: str) -> bool:
    return segment_id.startswith(SPAN_PREFIX)


def parse_span_id(segment_id: str) -> tuple[int, int]:
    """``t:START-END`` → ``(start_s, end_s)``; ``ValueError`` for anything else."""
    if not is_span_id(segment_id) or not SEGMENT_ID_RE.fullmatch(segment_id):
        raise ValueError(f"{segment_id!r} is not a t:START-END span")
    start, end = segment_id[len(SPAN_PREFIX):].split("-")
    start_s, end_s = int(start), int(end)
    if end_s <= start_s:
        raise ValueError(f"{segment_id!r}: END must be after START")
    return start_s, end_s


def validate_segment_id(segment_id: str) -> str:
    if not SEGMENT_ID_RE.fullmatch(segment_id or ""):
        raise ValueError(f"{segment_id!r} is not a segment id — expected {SEGMENT_ID_FORMS}")
    if is_span_id(segment_id):
        parse_span_id(segment_id)
    return segment_id


#: A segment id as a tool takes it: validated by :func:`validate_segment_id` before the tool
#: runs, and published with the grammar as its pattern.
SegmentId = Annotated[
    str, AfterValidator(validate_segment_id), WithJsonSchema({"type": "string", "pattern": SEGMENT_ID_PATTERN}),
]
