"""The finding types, each with its detector, its plan list, its apply and its undo (WP47 PR 1).

Kept small on purpose (the scout's report, section 4): ONE entry, the heart-rate stretch. Everything inside an
entry stays specific to its type; the shared parts are extracted once a second use exists. No language of
rules, no second type, no job queue yet: the evaluation job is PR 2.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from traen.hr_quality.detector import detect
from traen.hr_quality.layer import CorrectionMethod
from traen.hr_quality.service import apply_correction, withdraw_correction


class FindingType(StrEnum):
    HR_STRETCH = "hr_stretch"


class FindingTypeEntry(BaseModel):
    """One finding type: what finds it, the closed list of plans that may answer it, and how a plan is
    applied and undone."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    detect: Callable
    plans: tuple[CorrectionMethod, ...]
    apply: Callable
    undo: Callable


FINDING_TYPES: dict[FindingType, FindingTypeEntry] = {
    FindingType.HR_STRETCH: FindingTypeEntry(
        detect=detect,
        # Not ``estimate_drift_aware``: which estimate a plan may name follows the holdout's numbers (WP47 PR 2);
        # until then only the operator's command names it.
        plans=(CorrectionMethod.ESTIMATE_SAME_OUTPUT, CorrectionMethod.NO_READING),
        apply=apply_correction,
        undo=withdraw_correction,
    ),
}
