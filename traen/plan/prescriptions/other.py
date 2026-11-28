"""Pydantic model for "other" session types in plan files.

Ported from app/schemas/sessions/other.py. Serialization is snake_case
throughout (no camelCase alias_generator) — see prescriptions/__init__.py
for the full design rationale.

Covers mobility, yoga, cross-training, rehab, and any session that does not
fit the swim/bike/run/strength categories.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

_PLAN_CONFIG = ConfigDict(
    extra="forbid",
    populate_by_name=True,
)


class OtherSession(BaseModel):
    model_config = _PLAN_CONFIG

    description: str
    duration_minutes: float
    effort: Literal["easy", "moderate", "hard"]
    activity_type: str
