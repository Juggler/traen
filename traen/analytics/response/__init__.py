"""The expected response (session stimulus W2b): what a planned bout's other measures are
expected to read, and how the observed HR compares. See
:mod:`traen.analytics.response.expected`."""

from traen.analytics.response.expected import (
    EXPECTED_HR_ENABLED,
    expect_bout,
    expected_output_fraction,
    score_hr,
    summarise,
)
from traen.analytics.response.models import (
    BoutExpectation,
    ExpectedHr,
    ExpectedOutput,
    ExpectedRpe,
    HrVsExpected,
)

__all__ = [
    "EXPECTED_HR_ENABLED",
    "BoutExpectation",
    "ExpectedHr",
    "ExpectedOutput",
    "ExpectedRpe",
    "HrVsExpected",
    "expect_bout",
    "expected_output_fraction",
    "score_hr",
    "summarise",
]
