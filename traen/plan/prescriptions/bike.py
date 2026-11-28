"""Pydantic models for cycling session prescriptions in plan files.

Ported from app/schemas/sessions/bike.py. Serialization is snake_case
throughout (no camelCase alias_generator) — see prescriptions/__init__.py
for the full design rationale.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.plan.test_protocols import BikeTestProtocolId
from traen.schemas.fuelling import FuellingPlan
from traen.schemas.plan_vocabulary import (
    EFFECTIVE_INTENSITY_DESC,
    KEY_SESSION_LINK_DESC,
    EffectiveIntensity,
    KeySessionLink,
)

_PLAN_CONFIG = ConfigDict(
    extra="forbid",
    populate_by_name=True,
)


class BikePrescription(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["time", "distance", "open"]
    time_minutes: float | None = None
    distance_meters: float | None = None
    open_instruction: str | None = None


class BikeIntensityTarget(BaseModel):
    """Relative intensity prescription for a bike step.

    Exactly one of zone, percent, or offset must be set; `of` names the
    threshold reference (always required). An intensity target with none of
    the three is meaningless; setting two at once is ambiguous.

    `percent` is a WHOLE-NUMBER percent of the `of` threshold — 106 means
    106% of FTP, never the fraction 1.06. Bounds are physiological: below
    ~20 it can only be a fraction typo; 300% of FTP covers even short
    neuromuscular sprints.
    """

    model_config = _PLAN_CONFIG

    zone: str | None = None
    percent: float | None = None
    of: Literal["ftp", "lthr_bike", "lthr_run", "threshold_pace", "css"]
    offset: str | None = None

    @model_validator(mode="after")
    def _exactly_one_mode(self) -> "BikeIntensityTarget":
        modes = sum(1 for v in [self.zone, self.percent, self.offset] if v is not None)
        if modes != 1:
            raise ValueError(
                f"BikeIntensityTarget: exactly one of zone, percent, or offset must be set (got {modes} set)"
            )
        if self.percent is not None and not 20.0 <= self.percent <= 300.0:
            hint = f" (a fraction? did you mean {self.percent * 100:g}?)" if self.percent < 4 else ""
            raise ValueError(
                f"BikeIntensityTarget: percent {self.percent:g} is outside the plausible 20-300 "
                f"band — percent is a whole-number percent of {self.of} (106 = 106%){hint}"
            )
        return self


class BikeRpeTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: int | None = None
    max: int | None = None


class BikeCadenceTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: float | None = None
    max: float | None = None


class BikeSpeedTarget(BaseModel):
    model_config = _PLAN_CONFIG

    unit: Literal["kmh", "mph"]
    min: float | None = None
    max: float | None = None


class BikePositionTarget(BaseModel):
    model_config = _PLAN_CONFIG

    value: Literal["aero", "hoods", "drops", "standing", "seated", "mixed"] | None = None
    notes: str | None = None


class BikeTargets(BaseModel):
    model_config = _PLAN_CONFIG

    intensity: BikeIntensityTarget | None = None
    rpe: BikeRpeTarget | None = None
    cadence_rpm: BikeCadenceTarget | None = None
    speed: BikeSpeedTarget | None = None
    position: BikePositionTarget | None = None


class BikeRecovery(BaseModel):
    model_config = _PLAN_CONFIG

    style: Literal["easy_spin", "coast", "full_stop"]
    guidance: str | None = None


class BikeRepeat(BaseModel):
    model_config = _PLAN_CONFIG

    count: int | None = None
    label: str | None = None


class BikeProgression(BaseModel):
    model_config = _PLAN_CONFIG

    variable: Literal["power", "time", "distance", "recovery", "cadence", "speed"] | None = None
    pattern: Literal["increase", "decrease", "alternate"] | None = None
    instruction: str | None = None


class BikeStep(BaseModel):
    model_config = _PLAN_CONFIG

    type: Literal["segment", "block", "repeat"]
    name: str
    description: str | None = None
    activity: (
        Literal[
            "ride",
            "easy_spin",
            "recovery_spin",
            "climb",
            "sprint",
            "coast",
            "rest",
            "drill",
        ]
        | None
    ) = None
    intent: Literal["warmup", "work", "recovery", "cooldown", "technique"] | None = None
    prescription: BikePrescription | None = None
    targets: BikeTargets | None = None
    recovery: BikeRecovery | None = None
    children: list["BikeStep"] | None = None
    repeat: BikeRepeat | None = None
    progression: BikeProgression | None = None
    block_summary: str | None = None


class BikeGeneralInfo(BaseModel):
    model_config = _PLAN_CONFIG

    title: str = Field(max_length=24)
    purpose: str
    workout_type: Literal[
        "endurance",
        "recovery",
        "tempo",
        "sweet_spot",
        "threshold",
        "vo2max",
        "anaerobic",
        "sprint",
        "over_under",
        "skills",
        "race_prep",
        "test",
        "mixed",
    ]
    estimated_duration_minutes: float | None = None  # derived from session_structure at write time
    difficulty: int = Field(ge=1, le=10)
    test_protocol_id: BikeTestProtocolId | None = Field(
        default=None,
        description="Structured protocol marker for test workouts; enforced on new plan writes.",
    )
    key_session: KeySessionLink | None = Field(default=None, description=KEY_SESSION_LINK_DESC)
    effective_intensity: EffectiveIntensity | None = Field(default=None, description=EFFECTIVE_INTENSITY_DESC)


class BikeSession(BaseModel):
    model_config = _PLAN_CONFIG

    description: str
    general_info: BikeGeneralInfo
    session_structure: list[BikeStep]
    #: Structured fuelling dose (gap 12). Quantified rates live HERE, never in a
    #: description — a quantified dose in prose is FUELLING_IN_PROSE and new
    #: writes are refused. Session-level: the record half is a session total.
    fuelling: FuellingPlan | None = None


BikeStep.model_rebuild()
