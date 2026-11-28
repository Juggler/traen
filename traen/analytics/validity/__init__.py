"""Sensor validity — whether the number that IS present is a real reading (gap 8).

Coverage (gap 3) counts presence, detectability (gap 6) counts resolution,
conditions (gap 13) record context. None of them asks whether the reading is a
reading. This package does, per activity, on read, and publishes its answer
BESIDE the value rather than inside it — the instruction gaps 6 and 13 each
left here independently.

Ships no numeric constant that scores a device, and no suppression: a flagged
reading is still served. The models it returns, and the sources behind both
refusals, are ``traen/schemas/validity.py`` (#386): the dashboard's payload schema
serves them, and a schema may not import analytics.
"""

from traen.analytics.validity.dropout import hr_dropout
from traen.analytics.validity.grade import grade_context
from traen.analytics.validity.hr import hr_provenance, hr_source_mix
from traen.analytics.validity.technical import technical_read_context

__all__ = [
    "grade_context",
    "hr_dropout",
    "hr_provenance",
    "hr_source_mix",
    "technical_read_context",
]
