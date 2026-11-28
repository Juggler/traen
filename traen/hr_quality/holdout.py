"""The estimates' holdout, as pure code: hide a recording's start, estimate it, compare (WP47 PR 1 and PR 2; E-S73).

``traen corrections holdout`` runs it over the archive (``service.measure_estimate``).

**Which recordings it uses** (:func:`consider`), each one left out counted by its reason: a run or a ride with
power, longer than the hidden stretch, no pause inside the hidden stretch, no finding of any shape, heart rate
read in the hidden stretch, and an estimate the first method does not refuse (each refusal named). A session
the classifier calls continuous is read whole. **PR 2, without weakening what clean means for the hidden
stretch:**

- a pause OUTSIDE the hidden stretch is admitted, as it already was in PR 1, which had no pause rule; a pause
  INSIDE it now leaves the recording out; the reference reads neither a pause nor the restart after it;
- a session the classifier does not call continuous is admitted when its first part is steady
  (:func:`steady_first_part`): the hidden stretch and the reference are read inside that part only, so no
  second of the later intervals enters the reference.

The report counts the usable recordings of each kind.

**What it reports**, for each method on the SAME hidden stretches, so the better can be chosen on measured
numbers. The set is every usable recording (the stored method estimated it) except those the drift-aware method
refuses, which is only a clearly negative drift: a flat or uncertain drift falls back to the first method's form
and stays in the set (the science post-review of #814; a set chosen by the drift-aware method's own refusals
kept only drifting rides and lucky noise). The report counts both:

- **after the onset**: the hidden seconds from ``ONSET_SKIP_S`` on, where the heart is at its level;
- **the onset**: the first ``ONSET_SKIP_S`` seconds, where the start ramp carries the estimate and it errs
  most;
- **no ramp, the worst case**: the whole hidden stretch at the predicted level from its first second;
- each with the mean absolute error and the bias (estimate minus measured), pooled over seconds, and a 95 %
  interval over recordings (each recording's mean is one observation: seconds of one recording are not
  independent);
- **per recording**: the 95th percentile of each recording's absolute error, its median and worst;
- **the bias by band**: by session length and by temperature (the bands are heuristic; E-S64, E-S65);
- the count of usable and of compared recordings, and a line when either is under ``MIN_USABLE_RECORDINGS``
  (the archive-reading review: under 30 a mean error or a bias means nothing either way);
- the stored method over every usable recording, in the three views, beside the side-by-side set.

Numbers only: no key, date or value of any recording.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from traen.hr_quality.config import ONSET_SKIP_S, STEADY_TOLERANCE, STEADY_WINDOW_S
from traen.hr_quality.detector import detect
from traen.hr_quality.estimate import (
    EstimateRefusal,
    EstimateRefusalReason,
    estimate_values,
    fit_drift_estimate,
    fit_drift_variant,
    fit_estimate,
)
from traen.hr_quality.series import RecordingSeries

_CFG = ConfigDict(extra="forbid")

#: Session length bands, in minutes of the whole recording [heuristic].
LENGTH_BANDS: tuple[tuple[str, float], ...] = (("<45 min", 45.0), ("45-90 min", 90.0), (">=90 min", math.inf))
#: Temperature bands, in degrees C [heuristic].
TEMPERATURE_BANDS: tuple[tuple[str, float], ...] = (("<10 C", 10.0), ("10-20 C", 20.0), (">=20 C", math.inf))
#: Under this many usable recordings the report says its figures mean nothing either way [heuristic: the
#: archive-reading review, section 2].
MIN_USABLE_RECORDINGS = 30

# Why a recording is left out: one label each, as the report prints it.
EXCLUDED_NOT_RUN_OR_RIDE = "not a run or a ride"
EXCLUDED_UNREADABLE = "unreadable recording"
EXCLUDED_TOO_SHORT = "too short"
EXCLUDED_PAUSE = "a pause in the hidden stretch"
EXCLUDED_NO_POWER = "no power"
EXCLUDED_NOT_CONTINUOUS = "not continuous by the session's classification"
EXCLUDED_FINDING = "a finding on it"
EXCLUDED_NO_HR = "no heart rate in the hidden stretch"
#: An estimate refusal's label; any refusal not named here prints as "estimate refused: <reason>".
_REFUSAL_LABELS = {
    EstimateRefusalReason.TOO_LITTLE_REFERENCE: "too little reference at the same output",
    EstimateRefusalReason.REFERENCE_TOO_FAR: "reference too far from the hidden stretch",
}


class HoldoutMethod(StrEnum):
    """The methods the holdout compares, and how the report names them."""

    SAME_OUTPUT = "same_output"
    DRIFT_AWARE = "drift_aware"
    DRIFT_FROM_15_MIN = "drift_from_15_min"

    @property
    def label(self) -> str:
        return {
            HoldoutMethod.SAME_OUTPUT: "same output (the stored method)",
            HoldoutMethod.DRIFT_AWARE: "drift-aware",
            HoldoutMethod.DRIFT_FROM_15_MIN: "drift from 15 min (sensitivity only, never a method)",
        }[self]


def _band(value: float, bands: tuple[tuple[str, float], ...]) -> str:
    return next(name for name, upper in bands if value < upper)


def _percentile(sorted_values: list[float], q: float) -> float:
    """The ``q`` quantile by linear interpolation between the closest ranks."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = q * (len(sorted_values) - 1)
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


class MethodDiffs(BaseModel):
    """One method on one recording: estimate minus measured, per second read, in each of the three views."""

    model_config = _CFG

    after_onset: list[float]
    onset: list[float]
    no_ramp: list[float]

    @property
    def p95_abs(self) -> float | None:
        values = sorted(abs(d) for d in self.onset + self.after_onset)
        return _percentile(values, 0.95) if values else None


class HoldoutCase(BaseModel):
    """One usable recording's holdout: each method that estimated it (the drift-aware one may refuse), and
    which widening admitted it."""

    model_config = _CFG

    sport: str
    minutes: float
    temp_c: float | None
    #: Admitted with a pause outside the hidden stretch.
    pause_outside: bool
    #: Admitted by its steady first part (the classifier did not call it continuous).
    steady_first_part: bool
    methods: dict[str, MethodDiffs]
    #: Why the drift-aware method refused it, if it did (only a clearly negative drift).
    drift_refusal: str | None
    #: The drift-aware method fell back to the first method's form here ("drift-aware (flat)").
    drift_flat: bool = False


class Exclusion(BaseModel):
    """Why one recording was left out (one of the labels above)."""

    model_config = _CFG

    reason: str


def steady_first_part(series: RecordingSeries, *, hidden_s: int) -> int | None:
    """Where a session's steady first part ends, or None when its hidden stretch is not steady.

    The level is the mean output over ``[ONSET_SKIP_S, hidden_s)``. From ``ONSET_SKIP_S`` on, the recording is
    read in ``STEADY_WINDOW_S`` windows; the first part ends at the first window whose mean output (over the
    seconds read; a window mostly paused is passed over) lies further than ``STEADY_TOLERANCE`` from that level.
    [heuristic: the detector's own steadiness tolerance, on minute windows.]"""
    read = [v for v in series.output[ONSET_SKIP_S:hidden_s] if v is not None]
    if not read:
        return None
    level = sum(read) / len(read)
    if level <= 0:
        return None
    for start in range(ONSET_SKIP_S, len(series), STEADY_WINDOW_S):
        window = [v for v in series.output[start : start + STEADY_WINDOW_S] if v is not None]
        if len(window) < STEADY_WINDOW_S // 2:
            continue
        if abs(sum(window) / len(window) - level) > STEADY_TOLERANCE * level:
            return start if start >= hidden_s else None
    return len(series)


def consider(
    series: RecordingSeries, *, sport: str, structure: str | None, hidden_s: int, temp_c: float | None
) -> HoldoutCase | Exclusion:
    """One recording (a run or a ride, read): hide ``[0, hidden_s)``, estimate it by each method and compare
    with what was measured; or why it is left out."""
    def out(reason: str) -> Exclusion:
        return Exclusion(reason=reason)

    if len(series) <= hidden_s:
        return out(EXCLUDED_TOO_SHORT)
    if any(series.paused[:hidden_s]):
        return out(EXCLUDED_PAUSE)
    if series.output_channel is None:
        return out(EXCLUDED_NO_POWER)
    read = series
    first_part = False
    if structure != "continuous":
        end = steady_first_part(series, hidden_s=hidden_s)
        if end is None:
            return out(EXCLUDED_NOT_CONTINUOUS)
        read, first_part = series.head(end), True
    if detect(series):
        return out(EXCLUDED_FINDING)
    if not any(h is not None for h in series.hr[ONSET_SKIP_S:hidden_s]):
        return out(EXCLUDED_NO_HR)
    first = fit_estimate(read, start_s=0, end_s=hidden_s, structure="continuous")
    if isinstance(first, EstimateRefusal):
        return out(_REFUSAL_LABELS.get(first.reason, f"estimate refused: {first.reason.value}"))
    drift = fit_drift_estimate(read, start_s=0, end_s=hidden_s, structure="continuous")
    variant = fit_drift_variant(read, start_s=0, end_s=hidden_s)

    def diffs(params) -> MethodDiffs:
        values = estimate_values(params, read.output)
        level = estimate_values(params.model_copy(update={"ramp_from_bpm": None}), read.output)

        def against(estimate: list[float], start: int, end: int) -> list[float]:
            return [estimate[t] - hr for t in range(start, end) if (hr := read.hr[t]) is not None]

        onset_end = min(ONSET_SKIP_S, hidden_s)
        return MethodDiffs(
            after_onset=against(values, onset_end, hidden_s),
            onset=against(values, 0, onset_end),
            no_ramp=against(level, 0, hidden_s),
        )

    methods = {HoldoutMethod.SAME_OUTPUT.value: diffs(first)}
    if not isinstance(drift, EstimateRefusal):
        methods[HoldoutMethod.DRIFT_AWARE.value] = diffs(drift)
    if not isinstance(variant, EstimateRefusal):
        methods[HoldoutMethod.DRIFT_FROM_15_MIN.value] = diffs(variant)
    return HoldoutCase(
        sport=sport,
        minutes=round(len(series) / 60, 1),
        temp_c=temp_c,
        pause_outside=any(series.paused),
        steady_first_part=first_part,
        methods=methods,
        drift_refusal=drift.reason.value if isinstance(drift, EstimateRefusal) else None,
        drift_flat=not isinstance(drift, EstimateRefusal) and drift.flat,
    )


class ErrorFigure(BaseModel):
    """Mean absolute error and bias (estimate minus measured), in bpm, pooled over ``seconds`` read seconds of
    ``recordings`` recordings, each with the half-width of its 95 % interval over recordings (on the recordings'
    own means; Student's t under 30 recordings, else 1.96; None under two recordings). None where there was nothing to
    read."""

    model_config = _CFG

    recordings: int
    seconds: int
    mean_abs_error_bpm: float | None
    mean_abs_error_ci_bpm: float | None
    bias_bpm: float | None
    bias_ci_bpm: float | None


#: The two-sided 95 % quantile of Student's t for 1 to 29 degrees of freedom; from 30 on, the normal 1.96.
_T_975 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
    2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045,
)


def _quantile(n: int) -> float:
    """The 95 % quantile for an interval over ``n`` recordings: Student's t under 30, else 1.96."""
    return _T_975[n - 2] if n - 1 <= len(_T_975) else 1.96


def _ci(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    return round(_quantile(len(values)) * sd / math.sqrt(len(values)), 2)


def _figure(per_recording: list[list[float]]) -> ErrorFigure:
    diffs = [d for one in per_recording for d in one]
    if not diffs:
        return ErrorFigure(recordings=len(per_recording), seconds=0, mean_abs_error_bpm=None,
                           mean_abs_error_ci_bpm=None, bias_bpm=None, bias_ci_bpm=None)
    read = [one for one in per_recording if one]
    return ErrorFigure(
        recordings=len(per_recording),
        seconds=len(diffs),
        mean_abs_error_bpm=round(sum(abs(d) for d in diffs) / len(diffs), 2),
        mean_abs_error_ci_bpm=_ci([sum(abs(d) for d in one) / len(one) for one in read]),
        bias_bpm=round(sum(diffs) / len(diffs), 2),
        bias_ci_bpm=_ci([sum(one) / len(one) for one in read]),
    )


#: The three views, and how the report labels them.
_VIEWS = {
    "after_onset": f"after the onset ({ONSET_SKIP_S} s on)",
    "onset": f"the onset (first {ONSET_SKIP_S} s)",
    "no_ramp": "no ramp, worst case (whole stretch)",
}


class MethodReport(BaseModel):
    """One method's figures over the compared recordings."""

    model_config = _CFG

    after_onset: ErrorFigure
    onset: ErrorFigure
    no_ramp: ErrorFigure
    by_sport: dict[str, ErrorFigure]
    #: Each recording's 95th-percentile absolute error: the median and the worst across recordings.
    p95_abs_median_bpm: float | None
    p95_abs_worst_bpm: float | None
    #: After the onset, by session length and by temperature (recordings without one: "unknown").
    bias_by_length: dict[str, ErrorFigure]
    bias_by_temperature: dict[str, ErrorFigure]


def _method_report(cases: list[HoldoutCase], method: str) -> MethodReport:
    def view(group: list[HoldoutCase], name: str) -> ErrorFigure:
        return _figure([getattr(case.methods[method], name) for case in group])

    by_sport: dict[str, list[HoldoutCase]] = defaultdict(list)
    by_length: dict[str, list[HoldoutCase]] = {name: [] for name, _ in LENGTH_BANDS}
    by_temperature: dict[str, list[HoldoutCase]] = {name: [] for name, _ in TEMPERATURE_BANDS} | {"unknown": []}
    for case in cases:
        by_sport[case.sport].append(case)
        by_length[_band(case.minutes, LENGTH_BANDS)].append(case)
        by_temperature["unknown" if case.temp_c is None else _band(case.temp_c, TEMPERATURE_BANDS)].append(case)
    p95 = sorted(value for case in cases if (value := case.methods[method].p95_abs) is not None)
    return MethodReport(
        after_onset=view(cases, "after_onset"),
        onset=view(cases, "onset"),
        no_ramp=view(cases, "no_ramp"),
        by_sport={sport: view(group, "after_onset") for sport, group in sorted(by_sport.items())},
        p95_abs_median_bpm=round(_percentile(p95, 0.5), 2) if p95 else None,
        p95_abs_worst_bpm=round(p95[-1], 2) if p95 else None,
        bias_by_length={band: view(group, "after_onset") for band, group in by_length.items()},
        bias_by_temperature={band: view(group, "after_onset") for band, group in by_temperature.items()},
    )


class HoldoutReport(BaseModel):
    """What ``traen corrections holdout`` prints: numbers only."""

    model_config = _CFG

    hidden_s: int
    #: Recordings the stored method estimated; ``compared``: of which every method estimated (all but the
    #: drift-aware method's refusals).
    usable: int
    compared: int
    #: Recordings left out, by reason.
    excluded: dict[str, int]
    admitted_pause_outside: int
    admitted_steady_first_part: int
    #: Usable recordings the drift-aware method refused, by reason (only a clearly negative drift), and how
    #: many it estimated by falling back to the first method's form ("drift-aware (flat)").
    drift_refusals: dict[str, int]
    drift_fell_back: int
    #: The stored method over every usable recording, by view (``after_onset``, ``onset``, ``no_ramp``).
    same_output_all: dict[str, ErrorFigure]
    #: Each method over the compared recordings (the same hidden stretches).
    methods: dict[str, MethodReport]

    def render(self) -> str:
        def bpm(value: float | None) -> str:
            return "n/a" if value is None else f"{value:.2f}"

        def ci(value: float | None) -> str:
            return "" if value is None else f" ±{value:.2f}"

        def row(label: str, f: ErrorFigure) -> str:
            return (f"{label}\t{f.recordings} recordings\t{f.seconds} s\tmean abs error "
                    f"{bpm(f.mean_abs_error_bpm)}{ci(f.mean_abs_error_ci_bpm)} bpm\tbias "
                    f"{bpm(f.bias_bpm)}{ci(f.bias_ci_bpm)} bpm")

        excluded_total = sum(self.excluded.values())
        lines = [
            f"hidden the first {self.hidden_s} s: {self.usable} usable recordings, {self.compared} estimated by "
            f"every method, {excluded_total} left out",
        ]
        if self.usable < MIN_USABLE_RECORDINGS:
            lines.append(f"fewer than {MIN_USABLE_RECORDINGS} usable recordings ({self.usable}): "
                         "these figures mean nothing either way")
        if self.compared < MIN_USABLE_RECORDINGS:
            lines.append(f"fewer than {MIN_USABLE_RECORDINGS} recordings compared side by side ({self.compared}): "
                         "the comparison means nothing either way")
        lines += ["## excluded, by reason", "reason\trecordings"]
        lines += [f"{reason}\t{n}" for reason, n in sorted(self.excluded.items(), key=lambda kv: (-kv[1], kv[0]))]
        lines += [
            "## usable recordings, by how they were admitted",
            f"with a pause outside the hidden stretch (admitted before PR 2 too)\t{self.admitted_pause_outside}",
            f"by a steady first part of a session not called continuous (new)\t{self.admitted_steady_first_part}",
            "## drift-aware method (usable recordings)",
            f"fell back to the first method's form (drift-aware, flat)\t{self.drift_fell_back}",
            *(f"refused: {reason}\t{n}" for reason, n in sorted(self.drift_refusals.items())),
            "## same output (the stored method), every usable recording",
            *(row(label, self.same_output_all[view]) for view, label in _VIEWS.items()),
            f"## methods side by side (the same {self.compared} recordings)",
        ]
        ordered = [m for m in HoldoutMethod if m.value in self.methods]
        for method in ordered:
            m = self.methods[method.value]
            lines += [f"# {method.label}", *(row(label, getattr(m, view)) for view, label in _VIEWS.items())]
        lines.append("## by sport (after the onset)")
        for method in ordered:
            lines += [row(f"{method.value}\t{sport}", f) for sport, f in self.methods[method.value].by_sport.items()]
        lines.append("## 95th percentile of each recording's absolute error")
        for method in ordered:
            m = self.methods[method.value]
            lines.append(
                f"{method.value}\tmedian {bpm(m.p95_abs_median_bpm)} bpm\tworst {bpm(m.p95_abs_worst_bpm)} bpm"
            )
        lines.append("## bias by session length (after the onset)")
        for method in ordered:
            lines += [
                row(f"{method.value}\t{band}", f) for band, f in self.methods[method.value].bias_by_length.items()
            ]
        lines.append("## bias by temperature (after the onset)")
        for method in ordered:
            lines += [
                row(f"{method.value}\t{band}", f) for band, f in self.methods[method.value].bias_by_temperature.items()
            ]
        return "\n".join(lines)


def summarize(cases: list[HoldoutCase], *, hidden_s: int, excluded: dict[str, int]) -> HoldoutReport:
    """The report over every usable recording's holdout."""
    every = [m.value for m in HoldoutMethod]
    compared = [case for case in cases if all(m in case.methods for m in every)]
    return HoldoutReport(
        hidden_s=hidden_s,
        usable=len(cases),
        compared=len(compared),
        excluded=excluded,
        admitted_pause_outside=sum(case.pause_outside for case in cases),
        admitted_steady_first_part=sum(case.steady_first_part for case in cases),
        drift_refusals=dict(Counter(case.drift_refusal for case in cases if case.drift_refusal)),
        drift_fell_back=sum(case.drift_flat for case in cases),
        same_output_all={
            view: _figure([getattr(case.methods[HoldoutMethod.SAME_OUTPUT.value], view) for case in cases])
            for view in _VIEWS
        },
        methods={m: _method_report(compared, m) for m in every},
    )
