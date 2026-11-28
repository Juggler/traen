"""The closed lists a correction is made of (WP47 PR 1): its method and who made it."""

from __future__ import annotations

from enum import StrEnum


class CorrectionMethod(StrEnum):
    """How a corrected stretch reads. ``estimate_same_output``: the first estimate (``traen.hr_quality.estimate``,
    heart rate against lagged output; its stored meaning is unchanged); ``estimate_drift_aware``: the second,
    with a drift term held at zero before its reference (WP47 PR 2; not a default: nothing chooses it by
    itself, and which estimate is used follows the holdout's numbers); ``no_reading``: the stretch has no heart
    rate at all, as a dropout."""

    ESTIMATE_SAME_OUTPUT = "estimate_same_output"
    ESTIMATE_DRIFT_AWARE = "estimate_drift_aware"
    NO_READING = "no_reading"

    @property
    def is_estimate(self) -> bool:
        return self is not CorrectionMethod.NO_READING


class CorrectionAuthor(StrEnum):
    """Who made a correction: the evaluation job (PR 2), the athlete (PR 3), or the operator's command."""

    JOB = "job"
    ATHLETE = "athlete"
    OPERATOR = "operator"
