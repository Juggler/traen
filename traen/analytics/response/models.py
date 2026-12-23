"""The expected response's shapes (session stimulus W2b).

Every value here is a **prediction**, from population tables or, for one heart-rate range, the
athlete's own rides (:mod:`.own_hr`), never a target: it is not exported to a device, and an
authored target always outranks it. After the session the
observed side is compared with it (:class:`HrVsExpected`) as an observation, never a
verdict on the athlete.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.intensity_domains import IntensityLabel
from traen.schemas.execution import HrVerdict, HrVsExpected

__all__ = [
    "BoutExpectation", "ExpectedHr", "ExpectedOutput", "ExpectedRpe", "HrBasis", "HrVerdict", "HrVsExpected",
    "HrWithheld",
]

_CFG = ConfigDict(extra="forbid", frozen=True)

#: Where an expected HR range came from: a published correspondence, Coggan's own
#: %-of-threshold-HR column beside his power levels (bikes) or Friel's run pace and HR
#: zones, which share their numbers by design (runs; the doc's W2 item 3, V-A5); or the
#: athlete's own last 90 days, for a ride indoors (:mod:`.own_hr`, WORKLOG D307).
HrBasis = Literal["coggan_fthr", "friel_shared_zones", "own_rides_indoors"]

#: Why a work bout carries no expected HR (the doc's W2 item 3 rule, in order).
HrWithheld = Literal[
    "swim",  # never HR for swims (V-A6)
    "not_power_or_pace",  # HR- or RPE-authored: the bout gets an expected power or pace instead
    "progression",  # per-rep targets vary: not one steady bout
    "short",  # under 6 min, or not timeable (V-A1)
    "above_threshold",  # the authored zone sits in the high domain
    "no_lthr",  # no usable LTHR for the sport (a provisional one never is)
    "not_enabled",  # the sport and zone's retrospective coverage has not passed (the census)
]

class ExpectedHr(BaseModel):
    """The expected heart rate of one steady power- or pace-authored bout: a bpm range,
    judged on the mean from minute 3 of the bout. A table's upper bound widens beyond minute
    10 by the temperate drift allowance; the athlete's own range holds its drift already."""

    model_config = _CFG
    #: The authored zone the range belongs to, in the bout's own system ("Z2").
    zone: str
    #: The range in bpm; None on an open side (Z1 has no floor).
    low_bpm: int | None = None
    high_bpm: int | None = None
    #: The upper bound at the end of the bout, with the drift allowance (equal to
    #: ``high_bpm`` for a bout of 10 min or less, and for the athlete's own range).
    drift_high_bpm: int | None = None
    lthr_bpm: float
    basis: HrBasis
    #: The bout's prescribed length, which sets the drift allowance.
    seconds: float


class ExpectedOutput(BaseModel):
    """The expected power or pace of an HR- or RPE-authored bout: always approximate
    ("≈") and low confidence, because it reads a population table backwards."""

    model_config = _CFG
    metric: Literal["power", "pace"]
    #: The anchor the range is a fraction of: ftp, threshold_speed or css.
    of: Literal["ftp", "threshold_speed", "css"]
    #: The range in watts (power) or metres per second (pace); None on an open side.
    low: float | None = None
    high: float | None = None
    source: Literal["hr", "rpe"]
    confidence: Literal["low"] = "low"


class ExpectedRpe(BaseModel):
    """The CR10 range a target-authored work bout is expected to cost (the one RPE
    module's bout table, ``traen.rpe.bout_rpe_range``); None on an open side."""

    model_config = _CFG
    label: IntensityLabel
    low: float | None = None
    high: float | None = None


class BoutExpectation(BaseModel):
    """What one planned work bout is expected to cost. Shown beside the prescription as a
    secondary line, never exported."""

    model_config = _CFG
    hr: ExpectedHr | None = None
    output: ExpectedOutput | None = None
    rpe: ExpectedRpe | None = None
    #: Why the bout carries no expected HR; None when it carries one.
    hr_withheld: HrWithheld | None = None

    @property
    def empty(self) -> bool:
        return self.hr is None and self.output is None and self.rpe is None
