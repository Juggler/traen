"""``ActivityResult.strap_hr``: how much of a run's heart rate its chest strap measured, and what it read there
(``traen.transformers.strap_hr``, WORKLOG D309)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class StrapHr(BaseModel):
    """Set only on a run whose recording says what the strap measured, so its presence also says that every heart-rate
    figure of the run rests on those seconds alone; a run without it rests on whatever the watch recorded.

    The run's own ``avg_hr`` and ``max_hr`` are these once :attr:`measured_s` is at least ``MIN_HR_COVERAGE`` of
    :attr:`timer_s`, and None below it: the average of part of a run is not the run's (E-S287), so no reader can take
    it for one, and a screen that shows it says the minutes it is of."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: The seconds with a heart rate, and the run's own (the clock the HR load's coverage reads, pauses out).
    measured_s: int
    timer_s: int
    #: Over the measured seconds, bpm; None when there are none. The highest is a lower bound of the run's.
    avg: int | None
    max: int | None
    #: The mean speed of the measured seconds over the run's: what a speed set against ``avg_hr`` is multiplied by, so
    #: both are of the same seconds. None without a speed.
    speed_ratio: float | None

    @property
    def unmeasured_min(self) -> float:
        """The run's minutes without a heart rate, for a reader that counts what it could not read."""
        return (self.timer_s - self.measured_s) / 60

    @property
    def minutes(self) -> str:
        """``48 of 61 min``."""
        return f"{round(self.measured_s / 60)} of {round(self.timer_s / 60)} min"


def strap_hr_of(stored: dict | None) -> StrapHr | None:
    """An activity's ``strap_hr`` as stored, read; None where its recording says nothing of a strap."""
    return StrapHr.model_validate(stored) if stored is not None else None


def measured_in_part(stored: dict | None, avg_hr: float | None) -> bool:
    """Whether a run's strap measured too little of it for a figure of the whole (:class:`StrapHr`): its zone minutes
    are then that part's, never the run's to compare with a plan."""
    return stored is not None and avg_hr is None
