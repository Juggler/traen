"""One recording's seconds, as the detector and the estimate read them (WP47 PR 1).

Index ``t`` is the elapsed second: the position in the parser's gap-filled 1 Hz records (pause-fill included),
which is what a finding's and a correction's ``start_s`` / ``end_s`` count. Heart rate is the device's reading
(None where it gave none, and on a pause second).

**The output channel.** Power, else grade-adjusted speed; with neither, no output and so no finding and no
estimate. Raw speed is not output: a climb raises heart rate at constant speed (the second pre-review,
section 1). Grade-adjusted speed exists only as Garmin's summary average (``validity/grade.py``): no
per-second series of it is recorded or derivable here, so in practice the output is power, and a run without
running power has none. The channel is carried by name so a per-second grade-adjusted source, once one
exists, enters here and nowhere else.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.enums import SportType
from traen.transformers.fit_parser import FitData, FitRecord

OutputChannel = Literal["power", "grade_adjusted_speed"]


class RecordingSeries(BaseModel):
    """Per-second channels of one recording, all the same length."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sport: SportType
    #: The device's heart rate, None where it gave no reading or the second is a pause.
    hr: list[float | None]
    #: The output the heart rate is read against (see the module), None where there is none.
    output: list[float | None]
    output_channel: OutputChannel | None
    #: Raw speed (m/s): the low-reading check's second signal, never output.
    speed: list[float | None]
    #: Cadence as the parser gives it (rpm on a ride, steps per minute on a run), None on a pause: read only for
    #: the start plateau's cadence comparison (a wrist sensor locked onto repetitive motion), never output.
    cadence: list[float | None]
    paused: list[bool]

    def __len__(self) -> int:
        return len(self.hr)

    def restarting(self, skip_s: int) -> list[bool]:
        """Every pause second, and the ``skip_s`` seconds after each pause: the heart's restart after standing
        still is a new onset (E-S63), at no steady state and evidence neither way (the archive-reading review).
        The detector's plateau and both estimates' references pass over them."""
        skipped: list[bool] = []
        until = -1
        for t, paused in enumerate(self.paused):
            if paused:
                until = t + skip_s
            skipped.append(paused or t <= until)
        return skipped

    def head(self, seconds: int) -> RecordingSeries:
        """The recording's first ``seconds`` only (the holdout's steady first part). The lag is causal, so
        nothing before the cut reads anything after it."""
        return self.model_copy(update={
            name: getattr(self, name)[:seconds] for name in ("hr", "output", "speed", "cadence", "paused")
        })


def _hr(record: FitRecord) -> float | None:
    if record.is_pause or record.hr is None or record.hr <= 0:
        return None
    return float(record.hr)


def series_from_records(records: list[FitRecord], sport: SportType) -> RecordingSeries:
    """The series of one recording's records."""
    power = [None if r.is_pause or r.power is None else float(r.power) for r in records]
    has_power = sport is not SportType.SWIM and any(p is not None and p > 0 for p in power)
    return RecordingSeries(
        sport=sport,
        hr=[_hr(r) for r in records],
        output=power if has_power else [None] * len(records),
        output_channel="power" if has_power else None,
        speed=[None if r.is_pause or r.speed is None else float(r.speed) for r in records],
        cadence=[None if r.is_pause or not r.cadence else float(r.cadence) for r in records],
        paused=[r.is_pause for r in records],
    )


def series_from_fit(fit_data: FitData, sport: SportType) -> RecordingSeries:
    """The series of one parsed FIT."""
    return series_from_records(fit_data.records, sport)
