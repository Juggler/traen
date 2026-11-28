"""Pydantic models for swimming session prescriptions in plan files.

Ported from app/schemas/sessions/swim.py. Serialization is snake_case
throughout (no camelCase alias_generator) — see prescriptions/__init__.py
for the full design rationale.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.plan.test_protocols import SwimTestProtocolId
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


class SwimPrescription(BaseModel):
    model_config = _PLAN_CONFIG

    mode: Literal["distance", "time", "open"]
    distance_meters: float | None = None
    time_minutes: float | None = None
    time_seconds: float | None = None
    open_instruction: str | None = None


class SwimIntensityTarget(BaseModel):
    """Relative intensity prescription for a swim step.

    Exactly one of zone, percent, or offset must be set; `of` names the
    threshold reference (always required). An intensity target with none of
    the three is meaningless; setting two at once is ambiguous. For swim,
    `offset` is the primary mode for pace-band prescriptions (e.g. +5s/100m
    off CSS); `zone` and `percent` are also accepted.

    `percent` is a WHOLE-NUMBER percent of the `of` threshold — 100 means
    CSS pace, never the fraction 1.0. Bounds are physiological: below ~20
    it can only be a fraction typo; ~150% of CSS bounds all-out sprint speed.
    """

    model_config = _PLAN_CONFIG

    zone: str | None = None
    percent: float | None = None
    of: Literal["ftp", "lthr_bike", "lthr_run", "threshold_pace", "css"]
    offset: str | None = None

    @model_validator(mode="after")
    def _exactly_one_mode(self) -> "SwimIntensityTarget":
        modes = sum(1 for v in [self.zone, self.percent, self.offset] if v is not None)
        if modes != 1:
            raise ValueError(
                f"SwimIntensityTarget: exactly one of zone, percent, or offset must be set (got {modes} set)"
            )
        if self.percent is not None and not 20.0 <= self.percent <= 150.0:
            hint = f" (a fraction? did you mean {self.percent * 100:g}?)" if self.percent < 4 else ""
            raise ValueError(
                f"SwimIntensityTarget: percent {self.percent:g} is outside the plausible 20-150 "
                f"band — percent is a whole-number percent of {self.of} (100 = CSS pace){hint}"
            )
        return self


class SwimRpeTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: int | None = None
    max: int | None = None


class SwimStrokeRateTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: float | None = None
    max: float | None = None


class SwimStrokeCountTarget(BaseModel):
    model_config = _PLAN_CONFIG

    min: int | None = None
    max: int | None = None


class SwimTargets(BaseModel):
    model_config = _PLAN_CONFIG

    intensity: SwimIntensityTarget | None = None
    rpe: SwimRpeTarget | None = None
    stroke_rate: SwimStrokeRateTarget | None = None
    stroke_count: SwimStrokeCountTarget | None = None


class SwimRecovery(BaseModel):
    model_config = _PLAN_CONFIG

    style: Literal["wall_rest", "easy_swim", "backstroke", "kick", "choice"]
    guidance: str | None = None


class SwimDrillInfo(BaseModel):
    model_config = _PLAN_CONFIG

    drill_name: str
    focus_cue: str
    drill_family: (
        Literal[
            "body_position_and_balance",
            "catch_and_water_feel",
            "rotation_and_timing",
            "breathing_and_rhythm",
            "stroke_rate_and_length_control",
        ]
        | None
    ) = None


class SwimRepeat(BaseModel):
    model_config = _PLAN_CONFIG

    count: int | None = None
    label: str | None = None
    send_off_seconds: float | None = None


class SwimProgression(BaseModel):
    model_config = _PLAN_CONFIG

    variable: (
        Literal[
            "pace",
            "distance",
            "rest",
            "stroke_rate",
            "stroke_count",
            "effort",
        ]
        | None
    ) = None
    pattern: (
        Literal[
            "descend",
            "ascend",
            "build",
            "alternate",
            "negative_split",
        ]
        | None
    ) = None
    instruction: str | None = None


class SwimStep(BaseModel):
    model_config = _PLAN_CONFIG

    type: Literal["segment", "block", "repeat"]
    name: str
    description: str | None = None
    activity: (
        Literal[
            "swim",
            "kick",
            "pull",
            "drill",
            "easy_swim",
            "backstroke",
            "scull",
            "rest",
            "build",
        ]
        | None
    ) = None
    intent: (
        Literal[
            "warmup",
            "work",
            "recovery",
            "cooldown",
            "technique",
            "activation",
        ]
        | None
    ) = None
    stroke: (
        Literal[
            "freestyle",
            "backstroke",
            "breaststroke",
            "butterfly",
            "im",
            "choice",
        ]
        | None
    ) = None
    equipment: (
        list[
            Literal[
                "pull_buoy",
                "paddles",
                "fins",
                "kickboard",
                "snorkel",
                "tempo_trainer",
                "band",
            ]
        ]
        | None
    ) = None
    prescription: SwimPrescription | None = None
    targets: SwimTargets | None = None
    drill_info: SwimDrillInfo | None = None
    recovery: SwimRecovery | None = None
    children: list["SwimStep"] | None = None
    repeat: SwimRepeat | None = None
    progression: SwimProgression | None = None
    block_summary: str | None = None


class SwimGeneralInfo(BaseModel):
    model_config = _PLAN_CONFIG

    title: str
    purpose: str
    workout_type: Literal[
        "aerobic_endurance",
        "threshold_css",
        "vo2_aerobic_power",
        "sprint_speed",
        "race_pace",
        "recovery",
        "drill",
        "open_water",
        "test",
        "mixed",
    ]
    estimated_duration_minutes: float | None = None  # derived from session_structure at write time
    estimated_distance_meters: float | None = None
    pool_length: Literal["25m", "50m", "25y", "open_water"] | None = None
    difficulty: int = Field(ge=1, le=10)
    test_protocol_id: SwimTestProtocolId | None = Field(
        default=None,
        description="Structured protocol marker for test workouts; enforced on new plan writes.",
    )
    key_session: KeySessionLink | None = Field(default=None, description=KEY_SESSION_LINK_DESC)
    effective_intensity: EffectiveIntensity | None = Field(default=None, description=EFFECTIVE_INTENSITY_DESC)


class SwimSession(BaseModel):
    model_config = _PLAN_CONFIG

    description: str
    general_info: SwimGeneralInfo
    session_structure: list[SwimStep]
    #: Structured fuelling dose (gap 12). Quantified rates live HERE, never in a
    #: description — a quantified dose in prose is FUELLING_IN_PROSE and new
    #: writes are refused. Session-level: the record half is a session total.
    fuelling: FuellingPlan | None = None


SwimStep.model_rebuild()
