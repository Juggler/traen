"""The heart-rate detector: pure code over one recording's seconds (WP47 PR 1; E-S70: a product heuristic).

It raises a finding and changes no figure: what looks off, where (``[start_s, end_s)`` in elapsed seconds), and
the numbers that triggered it. Deterministic, and versioned (``config.DETECTOR_VERSION`` on every finding).
Three shapes, on the science pre-reviews' starting quantities (``traen.hr_quality.config``):

- **start plateau**: within the first 20 minutes, heart rate at least 10 bpm above what the same recording
  shows later at the same output (+/-5 %), for at least 3 minutes, ending in a fall of at least 15 bpm within
  10 s while output is steady. The stretch reaches from the fall back to the first second that is that high,
  across pauses (and the restart after each) and dips of up to 2 minutes (:func:`_plateau` states the rule;
  version 2). Its numbers carry a cadence comparison (a wrist sensor locked onto cadence). Why "later in
  the same recording" is the right expectation: drift raises later heart rate (E-S65) and dehydration acts
  late (E-S64), so an early excess over the later level at equal output is explained by neither.
- **sudden change**: a rise or fall of at least 15 bpm within 10 s at steady output (60 s each side), the new
  level held 60 s. A load-driven change follows a time constant near a minute (E-S63), so it closes only a
  small part of 15 bpm in 10 s. A rise is never read as a sensor fault here: a rhythm can do it (E-S67).
- **low reading**: the existing low-side check (``validity/dropout.py``, :func:`low_reading_stretch`),
  reported as a finding; a step into or out of it is that event, not another.

Output is power, else grade-adjusted speed (``series``): with neither there is no plateau and no sudden
change, silence rather than "nothing found". Measured on the 1 s records, never the 5 s bins (smart
recording can turn a fall into a slope).
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from enum import StrEnum
from itertools import accumulate

from pydantic import BaseModel, ConfigDict

from traen.analytics.validity.dropout import low_reading_stretch
from traen.hr_quality import config
from traen.hr_quality.series import OutputChannel, RecordingSeries

#: The version every finding carries (said in ``config``, where the quantities it versions live).
DETECTOR_VERSION = config.DETECTOR_VERSION


class FindingShape(StrEnum):
    START_PLATEAU = "start_plateau"
    SUDDEN_CHANGE = "sudden_change"
    LOW_READING = "low_reading"


class FindingDraft(BaseModel):
    """One finding as the detector raises it, before it is stored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    shape: FindingShape
    start_s: int
    end_s: int
    #: The numbers that triggered it (bpm, seconds, watts), rounded.
    numbers: dict[str, float]
    output_channel: OutputChannel | None
    detector_version: int = config.DETECTOR_VERSION


class _Prefix:
    """Window means over a series with gaps, in O(1) per window."""

    def __init__(self, values: list[float | None]):
        self.sums = [0.0, *accumulate(v or 0.0 for v in values)]
        self.counts = [0, *accumulate(1 if v is not None else 0 for v in values)]
        self.n = len(values)

    def mean(self, start: int, end: int, *, least: int = 1) -> float | None:
        start, end = max(start, 0), min(end, self.n)
        if end <= start:
            return None
        count = self.counts[end] - self.counts[start]
        if count < least:
            return None
        return (self.sums[end] - self.sums[start]) / count


def _steady(out: _Prefix, start: int, end: int) -> float | None:
    """The output's level over ``[start, end)`` when it is steady there (every 10 s mean within the tolerance
    of the window's mean, nearly every second read), else None."""
    width = end - start
    level = out.mean(start, end, least=int(width * 0.9))
    if level is None or level <= 0:
        return None
    for chunk in range(start, end, 10):
        part = out.mean(chunk, min(chunk + 10, end), least=1)
        if part is None or abs(part - level) > config.STEADY_TOLERANCE * level:
            return None
    return level


def _steps(series: RecordingSeries) -> list[tuple[int, float]]:
    """Every sudden change: ``(second, change in bpm)``, one per event."""
    n = len(series)
    hr = _Prefix(series.hr)
    out = _Prefix(series.output)
    half = config.STEP_WITHIN_S // 2
    candidates: list[tuple[int, float]] = []
    # Not in the onset (the first pre-review, section 4: about 3 tau, where heart rate still rises to its level).
    first = max(config.STEADY_WINDOW_S, config.ONSET_SKIP_S)
    for t in range(first, n - config.STEP_WITHIN_S - config.STEP_HOLD_S):
        before = hr.mean(t - half, t, least=3)
        after = hr.mean(t + config.STEP_WITHIN_S - half, t + config.STEP_WITHIN_S, least=3)
        if before is None or after is None or abs(after - before) < config.STEP_BPM:
            continue
        if any(series.paused[t - config.STEADY_WINDOW_S : t + config.STEP_WITHIN_S + config.STEP_HOLD_S]):
            continue
        pre_out = _steady(out, t - config.STEADY_WINDOW_S, t)
        post_out = _steady(out, t + config.STEP_WITHIN_S, t + config.STEP_WITHIN_S + config.STEADY_WINDOW_S)
        if pre_out is None or post_out is None or abs(post_out - pre_out) > config.STEADY_TOLERANCE * pre_out:
            continue
        pre = hr.mean(t - config.STEADY_WINDOW_S, t, least=30)
        held = hr.mean(t + config.STEP_WITHIN_S, t + config.STEP_WITHIN_S + config.STEP_HOLD_S, least=30)
        if pre is None or held is None:
            continue
        change = held - pre
        if abs(change) < config.STEP_BPM or (change > 0) != (after > before):
            continue
        candidates.append((t, after - before))
    # One event per cluster: the second with the largest change within a hold of each other.
    events: list[tuple[int, float]] = []
    for t, change in candidates:
        if events and t - events[-1][0] <= config.STEP_HOLD_S and (change > 0) == (events[-1][1] > 0):
            if abs(change) > abs(events[-1][1]):
                events[-1] = (t, change)
            continue
        events.append((t, change))
    return events


class _Reference:
    """The heart rate a recording shows at a given output, from its own steady seconds after ``after``."""

    def __init__(self, series: RecordingSeries, after: int):
        out = _Prefix(series.output)
        pairs = []
        half = config.STEADY_WINDOW_S // 2
        for t in range(after, len(series)):
            hr = series.hr[t]
            if hr is None or series.paused[t]:
                continue
            level = _steady(out, t - half, t + half)
            if level is not None:
                pairs.append((level, hr))
        pairs.sort()
        self.levels = [level for level, _ in pairs]
        self.hr = _Prefix([hr for _, hr in pairs])

    def at(self, level: float) -> tuple[float, int] | None:
        """``(mean heart rate, seconds)`` of the reference within the tolerance of ``level``."""
        low = bisect_left(self.levels, level * (1 - config.STEADY_TOLERANCE))
        high = bisect_right(self.levels, level * (1 + config.STEADY_TOLERANCE))
        mean = self.hr.mean(low, high, least=config.PLATEAU_MIN_REFERENCE_S)
        return None if mean is None else (mean, high - low)


def _cadence_numbers(series: RecordingSeries, start: int, fall_at: int) -> dict[str, float]:
    """How closely heart rate tracked the cadence, or half of it, over the stretch and over the hold after the
    fall: the sign of a wrist sensor locked onto repetitive motion (E-S62). Numbers only; no rule reads them.

    - ``cadence_match_share``: the share of the stretch's seconds (heart rate and cadence both read) within
      ``CADENCE_MATCH_BPM`` of the cadence or of half of it;
    - ``cadence_gap_bpm``: the mean distance to the nearer of the two over those seconds;
    - ``cadence_match_share_after``: the same share over the ``STEP_HOLD_S`` after the fall, so a lock that let go
      at the fall reads high before and low after.
    Absent where no cadence was recorded."""
    def gaps(begin: int, end: int) -> list[float]:
        out = []
        for t in range(max(begin, 0), min(end, len(series))):
            hr, cadence = series.hr[t], series.cadence[t]
            if hr is not None and cadence:
                out.append(min(abs(hr - cadence), abs(hr - cadence / 2)))
        return out

    during = gaps(start, fall_at)
    after = gaps(fall_at + config.STEP_WITHIN_S, fall_at + config.STEP_WITHIN_S + config.STEP_HOLD_S)
    if not during:
        return {}
    numbers = {
        "cadence_match_share": round(sum(g <= config.CADENCE_MATCH_BPM for g in during) / len(during), 3),
        "cadence_gap_bpm": round(sum(during) / len(during), 1),
    }
    if after:
        numbers["cadence_match_share_after"] = round(
            sum(g <= config.CADENCE_MATCH_BPM for g in after) / len(after), 3
        )
    return numbers


def _plateau(series: RecordingSeries, fall_at: int, fall: float) -> FindingDraft | None:
    """The start plateau a fall at ``fall_at`` ends, or None.

    **The stretch** (detector version 2). The reference is the recording's own steady seconds after the fall
    (:class:`_Reference`). Walking back from the fall to the recording's first second, every second is one of:

    - **high**: the heart rate (its 60 s mean, up to the fall) is at least ``PLATEAU_EXCESS_BPM`` above the
      reference at the second's own output (its 60 s mean, +/- ``STEADY_TOLERANCE``);
    - **right**: it is read against a reference and is not that high;
    - **unread**: a pause, the ``ONSET_SKIP_S`` after a pause (the restart is a new onset, evidence neither
      way), no heart-rate reading, or no reference at that output. An unread second never starts the stretch.

    The walk ends when the right and no-reference seconds since the last high one exceed ``PLATEAU_MAX_DIP_S``
    (a shorter dip is crossed; an unbounded span without evidence is not; pauses, restarts and seconds with no
    reading do not count), or at the recording's start. **The stretch starts at the earliest high second reached**, and
    at 0 when that second lies within the recording's own onset (``ONSET_SKIP_S``, where the heart is still
    rising and no excess can be read). It is a plateau when that start is within ``PLATEAU_START_WITHIN_S``
    and at least ``PLATEAU_MIN_S`` of its seconds are high.
    """
    reference = _Reference(series, fall_at + config.STEP_WITHIN_S)
    out = _Prefix(series.output)
    hr = _Prefix(series.hr)
    skipped = series.restarting(config.ONSET_SKIP_S)
    half = config.STEADY_WINDOW_S // 2
    start: int | None = None
    excesses: list[float] = []
    reference_bpm: list[float] = []
    right: list[int] = []
    since_high = 0  # right and no-reference seconds since the last high one
    for t in range(fall_at - 1, -1, -1):
        if skipped[t] or series.hr[t] is None:
            continue
        level = out.mean(t - half, t + half, least=half)
        ref = reference.at(level) if level else None
        here = hr.mean(t - half, min(t + half, fall_at), least=half)
        if ref is not None and here is not None and here - ref[0] >= config.PLATEAU_EXCESS_BPM:
            start, since_high = t, 0
            excesses.append(here - ref[0])
            reference_bpm.append(ref[0])
            continue
        if ref is not None and here is not None:
            right.append(t)
        since_high += 1
        if since_high > config.PLATEAU_MAX_DIP_S:
            break
    if start is None:
        return None
    if start <= config.ONSET_SKIP_S:
        start = 0  # it reaches back into the onset, where no excess can be read: the stretch covers the start
    if start > config.PLATEAU_START_WITHIN_S or len(excesses) < config.PLATEAU_MIN_S:
        return None
    excesses.sort()
    right_s = sum(1 for t in right if t >= start)
    return FindingDraft(
        shape=FindingShape.START_PLATEAU,
        start_s=start,
        end_s=fall_at,
        numbers={
            "excess_bpm": round(excesses[len(excesses) // 2], 1),
            "fall_bpm": round(-fall, 1),
            "reference_bpm": round(sum(reference_bpm) / len(reference_bpm), 1),
            # what the stretch rests on: its high seconds, its right ones (the dips crossed), and the rest
            # (pauses, restarts, no reading, no same-output reference)
            "high_s": float(len(excesses)),
            "right_s": float(right_s),
            "unread_s": float(fall_at - start - len(excesses) - right_s),
            **_cadence_numbers(series, start, fall_at),
        },
        output_channel=series.output_channel,
    )


#: The bin the stored stream and the low-reading floor's measurement use (``validity/dropout.py``).
BIN_S = 5


def _binned(values: list[float | None]) -> list[float | None]:
    out: list[float | None] = []
    for start in range(0, len(values), BIN_S):
        read = [v for v in values[start : start + BIN_S] if v is not None]
        out.append(sum(read) / len(read) if read else None)
    return out


def low_reading_on_bins(series: RecordingSeries) -> bool:
    """Whether the low-reading check also fires on the recording read as 5 s bin means, the resolution its
    60 s floor was measured on (``traen findings scan`` reports how many 1 s findings it also finds there)."""
    return low_reading_stretch(
        _binned(series.hr),
        power=_binned(series.output) if series.output_channel == "power" else None,
        speed=_binned(series.speed),
        step_s=BIN_S,
    ) is not None


def detect(series: RecordingSeries) -> list[FindingDraft]:
    """Every finding on one recording, in order of their start."""
    if not any(h is not None for h in series.hr):
        return []
    findings: list[FindingDraft] = []
    low = low_reading_stretch(
        series.hr, power=series.output if series.output_channel == "power" else None, speed=series.speed
    )
    if low is not None:
        findings.append(FindingDraft(
            shape=FindingShape.LOW_READING, start_s=low[0], end_s=low[1],
            numbers={"seconds": float(low[1] - low[0])}, output_channel=series.output_channel,
        ))
    if series.output_channel is not None:
        for t, change in _steps(series):
            if low is not None and any(abs(t - edge) <= config.LOW_READING_EDGE_S + config.STEP_WITHIN_S
                                       for edge in low):
                continue
            plateau = _plateau(series, t, change) if change < 0 else None
            if plateau is not None:
                # A later fall's stretch can cross an earlier one's (a dip is crossed): one plateau, to the
                # later fall, from the earlier start.
                earlier = [f for f in findings
                           if f.shape is FindingShape.START_PLATEAU and f.end_s > plateau.start_s]
                for f in earlier:
                    findings.remove(f)
                    plateau = plateau.model_copy(update={"start_s": min(plateau.start_s, f.start_s)})
                findings.append(plateau)
                continue
            findings.append(FindingDraft(
                shape=FindingShape.SUDDEN_CHANGE, start_s=t, end_s=t + config.STEP_WITHIN_S,
                numbers={"change_bpm": round(change, 1)}, output_channel=series.output_channel,
            ))
    return sorted(findings, key=lambda f: (f.start_s, f.shape.value))
