"""Pydantic models for running session prescriptions in plan files.

Ported from app/schemas/sessions/run.py. Serialization is snake_case
throughout (no camelCase alias_generator) — see prescriptions/__init__.py
for the full design rationale.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.plan.test_protocols import RunTestProtocolId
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


class RunPrescription(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["time", "distance", "open"]
    time_minutes: float | None = None
    distance_meters: float | None = None
    open_instruction: str | None = None


class RunIntensityTarget(BaseModel):
    """Relative intensity prescription for a run step.

    Exactly one of zone, percent, or offset must be set; `of` names the
    threshold reference (always required). An intensity target with none of
    the three is meaningless; setting two at once is ambiguous.

    `percent` is a WHOLE-NUMBER percent of the `of` threshold — 95 means 95%
    of threshold pace, never the fraction 0.95. Bounds are physiological:
    below ~20 it can only be a fraction typo; above ~170% of threshold speed
    no run interval is prescribable.
    """

    model_config = _PLAN_CONFIG

    zone: str | None = None
    percent: float | None = None
    of: Literal["ftp", "lthr_bike", "lthr_run", "threshold_pace", "css"]
    offset: str | None = None

    @model_validator(mode="after")
    def _exactly_one_mode(self) -> "RunIntensityTarget":
        modes = sum(1 for v in [self.zone, self.percent, self.offset] if v is not None)
        if modes != 1:
            raise ValueError(
                f"RunIntensityTarget: exactly one of zone, percent, or offset must be set (got {modes} set)"
            )
        if self.percent is not None and not 20.0 <= self.percent <= 170.0:
            hint = f" (a fraction? did you mean {self.percent * 100:g}?)" if self.percent < 4 else ""
            raise ValueError(
                f"RunIntensityTarget: percent {self.percent:g} is outside the plausible 20-170 "
                f"band — percent is a whole-number percent of {self.of} (95 = 95%){hint}"
            )
        return self


class RunRpeTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: int | None = None
    max: int | None = None


class RunCadenceTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: float | None = None
    max: float | None = None


class RunTargets(BaseModel):
    model_config = _PLAN_CONFIG

    intensity: RunIntensityTarget | None = None
    rpe: RunRpeTarget | None = None
    cadence_spm: RunCadenceTarget | None = None


class RunRecovery(BaseModel):
    model_config = _PLAN_CONFIG

    style: Literal["standing", "walk", "jog"]
    guidance: str | None = None


class RunRepeat(BaseModel):
    model_config = _PLAN_CONFIG

    count: int | None = None
    label: str | None = None


class RunProgression(BaseModel):
    model_config = _PLAN_CONFIG

    variable: Literal["pace", "time", "distance", "recovery"] | None = None
    pattern: Literal["increase", "decrease", "alternate"] | None = None
    instruction: str | None = None


class RunStep(BaseModel):
    model_config = _PLAN_CONFIG

    type: Literal["segment", "block", "repeat"]
    name: str
    description: str | None = None
    activity: (
        Literal[
            "run",
            "jog",
            "walk",
            "rest",
            "drill",
            "strides",
            "hill_rep",
            "mobility",
        ]
        | None
    ) = None
    intent: Literal["warmup", "work", "recovery", "cooldown", "technique"] | None = None
    prescription: RunPrescription | None = None
    targets: RunTargets | None = None
    recovery: RunRecovery | None = None
    children: list["RunStep"] | None = None
    repeat: RunRepeat | None = None
    progression: RunProgression | None = None
    block_summary: str | None = None


class RunGeneralInfo(BaseModel):
    model_config = _PLAN_CONFIG

    title: str
    purpose: str
    workout_type: Literal[
        "easy",
        "long",
        "tempo",
        "threshold",
        "vo2max",
        "speed",
        "hills",
        "fartlek",
        "recovery",
        "race_prep",
        "test",
        "mixed",
    ]
    estimated_duration_minutes: float | None = None  # derived from session_structure at write time
    estimated_distance_km: float | None = None
    difficulty: int = Field(ge=1, le=10)
    test_protocol_id: RunTestProtocolId | None = Field(
        default=None,
        description="Structured protocol marker for test workouts; enforced on new plan writes.",
    )
    key_session: KeySessionLink | None = Field(default=None, description=KEY_SESSION_LINK_DESC)
    effective_intensity: EffectiveIntensity | None = Field(default=None, description=EFFECTIVE_INTENSITY_DESC)


class RunSession(BaseModel):
    model_config = _PLAN_CONFIG

    description: str
    general_info: RunGeneralInfo
    session_structure: list[RunStep]
    #: Structured fuelling dose (gap 12). Quantified rates live HERE, never in a
    #: description — a quantified dose in prose is FUELLING_IN_PROSE and new
    #: writes are refused. Session-level: the record half is a session total.
    fuelling: FuellingPlan | None = None


RunStep.model_rebuild()
