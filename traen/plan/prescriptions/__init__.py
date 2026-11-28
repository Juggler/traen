"""traen.plan.prescriptions — per-sport session prescription models.

Ported from app/schemas/sessions/* (near-verbatim). One key design change
from the source:

SERIALIZATION CONVENTION — SNAKE_CASE THROUGHOUT
=================================================
The source models used camelCase aliases (AliasGenerator + to_camel) because
they were consumed as LLM structured-output JSON where OpenAI requires
camelCase field names. Here the models serve a DIFFERENT purpose: hand-edited
YAML plan sessions that the athlete's Claude authors and humans read.

Decision: DROP the camelCase alias_generator entirely.
  - Python field names stay snake_case (e.g. time_minutes, open_instruction).
  - YAML files use the same snake_case keys — natural to write and read.
  - model_dump() returns snake_case by default, so YAML round-trips cleanly
    without any by_alias=True dance.
  - extra="forbid" is kept: typos in YAML must fail loudly at load time.
  - populate_by_name=True is kept for forward compatibility if aliases are
    ever added in the future.
  - Field names themselves are NOT renamed; only the alias machinery is removed.
    This means the Task 3 exporter can map from the same Python attribute names
    it would have used against the original camelCase models.

What this means for Task 3 (exporters):
  - Garmin/Zwift exporters consume Python attributes (.time_minutes, etc.) —
    they never needed to touch aliases. The port is transparent.
  - model_dump() will return snake_case keys; if exporters call model_dump()
    they'll get snake_case dicts (which is fine and expected).
"""

from traen.plan.prescriptions.bike import BikeSession
from traen.plan.prescriptions.other import OtherSession
from traen.plan.prescriptions.run import RunSession
from traen.plan.prescriptions.strength import StrengthSession
from traen.plan.prescriptions.swim import SwimSession

__all__ = [
    "BikeSession",
    "OtherSession",
    "RunSession",
    "StrengthSession",
    "SwimSession",
]
