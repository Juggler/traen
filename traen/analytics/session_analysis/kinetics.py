"""The within-segment shape read — ``session_kinetics`` (#321).

In a 5 × 5 at threshold the question is not the average HR but whether HR
climbs and then stabilises inside a rep or keeps climbing. That is a shape
over a segment, and this module reads it deterministically off the stored
bins: the MODEL-FREE numbers first (the first and last observed values, the
plateau — the mean of the tail — and the least-squares slope over it, when
the value first covered 50 / 63 / 90 / 95 % of the rise, the onset lag, the
overshoot, the earliest time from which the rest of the segment is flat), then
an OPTIONAL mono-exponential fit that never replaces them. The verdict,
``plateau_reached``, is a named rule applied to the late slope and is printed
beside its numbers in ``decided_by``; it says nothing about the athlete.

Every bound here is an ENGINEERING threshold and says so in its docstring.
The stored 5 s bins are what they are: a time is resolved no finer than a bin
centre, and the coverage block travels with the result.

**A rest is not a rep** (the MCP pivot folded ``session_recovery`` in here). On a
rest segment (``rest:N`` / ``recovery:N``) the model-free numbers are read as on
any segment — HR falling is a shape too — but the plateau rule, which asks whether
a rep's climb settled, is not applied: ``plateau_reached`` is ``not_applicable``,
with no ``plateau_from_s``. On a rest's ``hr`` the result carries the rest's
``recovery`` block (``recovery.py``): the drop from the preceding rep's end, the
nadir, the next rep's start and the rest's length against the plan.
"""

from __future__ import annotations

import math

from traen.analytics.session_analysis.recovery import RECOVERY_CHANNEL, build_recovery, is_rest
from traen.analytics.session_analysis.stats import slope_per_min
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import Sample, resolve_segment, samples_in
from traen.refusal import Refused
from traen.schemas.session_analysis import (
    KineticsFit,
    KineticsMeasures,
    KineticsOvershoot,
    KineticsPoint,
    KineticsTimeToPct,
    SegmentMarker,
    SessionKinetics,
    SessionStructure,
)
from traen.schemas.streams import CHANNEL_UNITS, STREAM_CHANNELS

__all__ = [
    "FIT_FAIR_RMSE_FRACTION",
    "FIT_GOOD_RMSE_FRACTION",
    "FIT_ITERATIONS",
    "MIN_KINETICS_SAMPLES",
    "MIN_RISE_PCT",
    "MIN_TAIL_SAMPLES",
    "ONSET_FRACTION",
    "PLATEAU_SLOPE_BOUND_PCT_PER_MIN",
    "PLATEAU_TAIL_FRACTION",
    "REST_NOT_APPLICABLE",
    "REST_NOT_APPLICABLE_PREFIX",
    "TIME_TO_PCTS",
    "build_kinetics",
    "compute_kinetics",
    "fit_mono_exponential",
]

#: The share of the segment, from its end, that is "the tail": the plateau
#: value is the mean over it and the late slope is fitted over it. One third
#: is an ENGINEERING choice — long enough that a 5 s HR bin's noise averages
#: out over a 5 min rep (20 bins), short enough that the climb of the first
#: two minutes stays out of it — not a claim about when a response settles.
PLATEAU_TAIL_FRACTION = 1 / 3

#: The late slope, as a percent of the plateau value per minute, at or below
#: which the tail counts as flat: ``plateau_reached`` is ``true`` at or under
#: it and ``false`` above it. Relative so one bound serves every channel
#: (0.5 %/min of 160 bpm is 0.8 bpm/min; of 250 W it is 1.25 W/min). An
#: ENGINEERING threshold sized to what a coach reads as "stable" on a chart
#: — a bpm over the last third of a rep — not a physiological boundary.
PLATEAU_SLOPE_BOUND_PCT_PER_MIN = 0.5

#: Fewer observed bins than this (60 s at 5 s) and no shape is read: every
#: verdict is ``indeterminate``. Engineering: a slope over fewer points than
#: this is noise at the stored resolution.
MIN_KINETICS_SAMPLES = 12

#: Observed bins the tail must hold for its mean and slope to be reported.
MIN_TAIL_SAMPLES = 4

#: A rise smaller than this share of the plateau value is "flat": the
#: time-to-percent, onset and fit numbers are not reported for it, because a
#: fraction of nothing is a fraction of noise. Engineering.
MIN_RISE_PCT = 1.0

#: The share of the rise the value must have covered for the onset lag to be
#: called: the first bin centre at or past it is ``onset_lag_s``.
ONSET_FRACTION = 0.10

#: The rise fractions ``time_to_pct`` reports (63 % is one time constant of a
#: mono-exponential, which is why it is in the list).
TIME_TO_PCTS: tuple[int, ...] = (50, 63, 90, 95)

#: The mono-exponential fit's quality bands: rmse as a fraction of the FITTED
#: rise, ``good`` at or under the first, ``fair`` at or under the second,
#: ``poor`` above. Engineering bands, not goodness-of-fit statistics.
FIT_GOOD_RMSE_FRACTION = 0.10
FIT_FAIR_RMSE_FRACTION = 0.25

#: Golden-section iterations over log(tau) — fixed, so the fit is the same on
#: every run of the same bins.
FIT_ITERATIONS = 60

#: How close (as a fraction) to the tau search range's edge counts as "at the
#: bound" — the search converges to the edge, never onto it exactly.
_BOUND_MARGIN = 0.01

_ROUND = 3


def _r(value: float | None) -> float | None:
    return None if value is None else round(float(value), _ROUND)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _constants() -> dict[str, float]:
    return {
        "PLATEAU_TAIL_FRACTION": round(PLATEAU_TAIL_FRACTION, 4),
        "PLATEAU_SLOPE_BOUND_PCT_PER_MIN": PLATEAU_SLOPE_BOUND_PCT_PER_MIN,
        "MIN_KINETICS_SAMPLES": MIN_KINETICS_SAMPLES,
        "MIN_TAIL_SAMPLES": MIN_TAIL_SAMPLES,
        "MIN_RISE_PCT": MIN_RISE_PCT,
        "ONSET_FRACTION": ONSET_FRACTION,
        "FIT_GOOD_RMSE_FRACTION": FIT_GOOD_RMSE_FRACTION,
        "FIT_FAIR_RMSE_FRACTION": FIT_FAIR_RMSE_FRACTION,
    }


def _resolution_note(step_s: int) -> str:
    return (
        f"computed on the stored {step_s} s bins; every time is a bin centre, so a time is resolved no finer "
        f"than ±{step_s / 2:g} s and a shape shorter than a few bins cannot be read"
    )


def _suffix_flat_from(points: list[tuple[float, float]], bound: float, *, min_points: int) -> float | None:
    """The earliest ``t`` such that every suffix of ``points`` starting at ``t`` or
    later — with at least ``min_points`` points — has |slope| ≤ ``bound`` (unit
    per minute). Incremental sums from the end, so it is linear in n.

    The caller passes the TAIL's own bin count as ``min_points``, so the tail is
    the shortest suffix tested: a shorter suffix (four to six bins of ordinary
    ±1 bpm jitter) routinely exceeds the bound on a genuine plateau, and the
    floor is what makes "the tail is flat" and "there is a plateau_from_s" the
    same statement.
    """
    n = len(points)
    if n < min_points or min_points < 2:
        return None
    sx = sy = sxy = sxx = 0.0
    count = 0
    earliest: float | None = None
    for j in range(n - 1, -1, -1):
        t, v = points[j]
        x = t / 60.0
        sx += x
        sy += v
        sxy += x * v
        sxx += x * x
        count += 1
        if count < min_points:
            continue
        den = count * sxx - sx * sx
        if den <= 0:
            return earliest
        slope = (count * sxy - sx * sy) / den
        if abs(slope) <= bound:
            earliest = t
        else:
            return earliest
    return earliest


def fit_mono_exponential(points: list[tuple[float, float]], *, step_s: int, duration_s: float) -> KineticsFit:
    """Least-squares ``v(t) = baseline + (asymptote − baseline)·(1 − exp(−t/tau))``.

    For a fixed tau the model is linear in ``baseline`` and the rise, so each
    candidate tau is solved exactly; tau itself is found by a golden-section
    search over ``log(tau)`` between half a bin and ten segment lengths, in
    :data:`FIT_ITERATIONS` iterations. Deterministic for the same points.
    ``fit_quality`` bands rmse against the fitted rise.
    """
    n = len(points)
    rule = (
        f"mono_exponential: tau by golden-section on log(tau) in [{step_s / 2:g}, {10 * duration_s:g}] s, "
        f"{FIT_ITERATIONS} iterations; rmse/|rise| ≤ {FIT_GOOD_RMSE_FRACTION} good, ≤ {FIT_FAIR_RMSE_FRACTION} "
        f"fair, else poor; a rise under {MIN_RISE_PCT} % of the asymptote is flat"
    )
    if n < MIN_KINETICS_SAMPLES:
        raise ValueError(f"fit_mono_exponential needs at least MIN_KINETICS_SAMPLES = {MIN_KINETICS_SAMPLES} points")
    ts = [t for t, _ in points]
    vs = [v for _, v in points]
    v_mean = _mean(vs)

    def solve(log_tau: float) -> tuple[float, float, float]:
        tau = math.exp(log_tau)
        xs = [1.0 - math.exp(-t / tau) for t in ts]
        x_mean = _mean(xs)
        var = sum((x - x_mean) ** 2 for x in xs)
        if var <= 1e-12:
            return float("inf"), v_mean, 0.0
        k = sum((x - x_mean) * (v - v_mean) for x, v in zip(xs, vs, strict=True)) / var
        b = v_mean - k * x_mean
        sse = sum((v - (b + k * x)) ** 2 for x, v in zip(xs, vs, strict=True))
        return sse, b, k

    lo, hi = math.log(step_s / 2.0), math.log(10.0 * max(duration_s, float(step_s)))
    phi = (math.sqrt(5.0) - 1.0) / 2.0
    c = hi - phi * (hi - lo)
    d = lo + phi * (hi - lo)
    fc, fd = solve(c)[0], solve(d)[0]
    for _ in range(FIT_ITERATIONS):
        if fc < fd:
            hi, d, fd = d, c, fc
            c = hi - phi * (hi - lo)
            fc = solve(c)[0]
        else:
            lo, c, fc = c, d, fd
            d = lo + phi * (hi - lo)
            fd = solve(d)[0]
    best = c if fc < fd else d
    sse, b, k = solve(best)
    if not math.isfinite(sse):
        return KineticsFit(fit_quality="poor", n=n, rule=rule)
    tau = math.exp(best)
    asymptote = b + k
    rmse = math.sqrt(sse / n)
    if asymptote == 0 or abs(k) < MIN_RISE_PCT / 100.0 * abs(asymptote):
        quality = "flat"
    elif rmse <= FIT_GOOD_RMSE_FRACTION * abs(k):
        quality = "good"
    elif rmse <= FIT_FAIR_RMSE_FRACTION * abs(k):
        quality = "fair"
    else:
        quality = "poor"
    tau_lo, tau_hi = step_s / 2.0, 10.0 * max(duration_s, float(step_s))
    at_bound = tau >= tau_hi * (1 - _BOUND_MARGIN) or tau <= tau_lo * (1 + _BOUND_MARGIN)
    note = None
    if at_bound and tau >= tau_hi * (1 - _BOUND_MARGIN):
        note = (
            f"tau reached the search range's upper edge ({tau_hi:g} s): over this {duration_s:g} s window the "
            "series is as straight as a very slow exponential, and the asymptote is an extrapolation past it"
        )
    elif at_bound:
        note = f"tau reached the search range's lower edge ({tau_lo:g} s): the rise is over within the first bin"
    return KineticsFit(
        tau_s=_r(tau), baseline=_r(b), asymptote=_r(asymptote), rmse=_r(rmse), fit_quality=quality,
        tau_at_bound=at_bound, n=n, rule=rule, note=note,
    )


def compute_kinetics(
    samples: list[Sample], *, start_s: int, end_s: int, step_s: int, channel: str, carried: bool, fit: bool
) -> KineticsMeasures:
    """The measures for one channel over one window (see the module docstring).

    ``samples`` are the stored bins inside ``[start_s, end_s)`` as
    ``(bin_start_s, value)``; times in the result are bin centres in seconds
    from ``start_s``. Pure: the same bins give the same measures.
    """
    unit = CHANNEL_UNITS[channel]
    duration = float(end_s - start_s)
    base = dict(channel=channel, unit=unit, step_s=step_s, bins=len(samples), constants=_constants(),
                late_slope_unit=f"{unit}/min", resolution_note=_resolution_note(step_s))
    if not carried:
        return KineticsMeasures(
            **base, n=0, status="not_carried", plateau_reached="indeterminate",
            decided_by="the stream does not carry this channel; no shape was read",
        )
    points = [((t - start_s) + step_s / 2.0, float(v)) for t, v in samples if v is not None]
    n = len(points)
    if n == 0:
        return KineticsMeasures(
            **base, n=0, status="no_samples", plateau_reached="indeterminate",
            decided_by="no observed bin inside the window; no shape was read",
        )
    start = KineticsPoint(value=_r(points[0][1]), at_s=_r(points[0][0]))
    end = KineticsPoint(value=_r(points[-1][1]), at_s=_r(points[-1][0]))
    common = dict(**base, n=n, start=start, end=end, end_minus_start=_r(points[-1][1] - points[0][1]))
    if n < MIN_KINETICS_SAMPLES:
        return KineticsMeasures(
            **common, status="insufficient_n", plateau_reached="indeterminate",
            decided_by=(
                f"{n} observed bin(s) is under MIN_KINETICS_SAMPLES = {MIN_KINETICS_SAMPLES}; "
                "no shape is read at the stored resolution"
            ),
        )
    tail_from = duration * (1.0 - PLATEAU_TAIL_FRACTION)
    tail = [(t, v) for t, v in points if t >= tail_from]
    tail_pct = round(PLATEAU_TAIL_FRACTION * 100)
    if len(tail) < MIN_TAIL_SAMPLES:
        return KineticsMeasures(
            **common, status="ok", plateau_tail_from_s=_r(tail_from), plateau_tail_s=_r(duration - tail_from),
            plateau_n=len(tail), plateau_reached="indeterminate",
            decided_by=(
                f"the tail (the last {tail_pct} % of the segment, {duration - tail_from:g} s) holds {len(tail)} "
                f"observed bin(s), under MIN_TAIL_SAMPLES = {MIN_TAIL_SAMPLES}; no plateau is read"
            ),
        )
    plateau = _mean([v for _, v in tail])
    # slope_per_min takes (bin_start, value) at the stored step; the points here are
    # centres already, so hand it centres shifted back by half a bin. At least
    # MIN_TAIL_SAMPLES distinct centres, so the slope always exists.
    late_slope = slope_per_min([(t - step_s / 2.0, v) for t, v in tail], step_s)
    assert late_slope is not None
    bound = abs(plateau) * PLATEAU_SLOPE_BOUND_PCT_PER_MIN / 100.0
    tail_desc = f"over the last {tail_pct} % of the segment ({duration - tail_from:g} s, {len(tail)} bins)"
    if abs(late_slope) <= bound:
        verdict = "true"
        decided_by = (
            f"|late_slope_per_min| = {abs(late_slope):.3f} {unit}/min {tail_desc} is at or under "
            f"PLATEAU_SLOPE_BOUND_PCT_PER_MIN = {PLATEAU_SLOPE_BOUND_PCT_PER_MIN} % of the plateau value "
            f"{plateau:.3f} {unit} per minute = {bound:.3f} {unit}/min → plateau_reached=true"
        )
    else:
        verdict = "false"
        decided_by = (
            f"|late_slope_per_min| = {abs(late_slope):.3f} {unit}/min {tail_desc} is above "
            f"PLATEAU_SLOPE_BOUND_PCT_PER_MIN = {PLATEAU_SLOPE_BOUND_PCT_PER_MIN} % of the plateau value "
            f"{plateau:.3f} {unit} per minute = {bound:.3f} {unit}/min → plateau_reached=false"
        )
    plateau_from = _suffix_flat_from(points, bound, min_points=len(tail))
    plateau_from_rule = (
        f"the earliest bin centre from which every later suffix of the segment at least as long as the tail "
        f"({len(tail)} bins) has |slope| ≤ {bound:.3f} {unit}/min (the plateau bound); the tail is the shortest "
        "suffix tested, so this is at most the tail's start whenever plateau_reached is true and null exactly "
        "when the tail itself is not flat"
    )
    rise = plateau - points[0][1]
    rise_pct = 100.0 * abs(rise) / abs(plateau) if plateau != 0 else None
    flat = rise_pct is None or rise_pct < MIN_RISE_PCT
    sign = 1.0 if rise >= 0 else -1.0
    time_to: list[KineticsTimeToPct] = []
    onset: float | None = None
    if flat:
        time_to = [KineticsTimeToPct(pct=p, status="flat") for p in TIME_TO_PCTS]
    else:
        for p in TIME_TO_PCTS:
            # The plateau is a mean of observed tail values, so for p ≤ 100 some observed
            # value reaches the threshold: the first one is always found.
            threshold = points[0][1] + rise * p / 100.0
            hit = next(t for t, v in points if sign * (v - threshold) >= 0)
            time_to.append(KineticsTimeToPct(pct=p, at_s=_r(hit), status="ok"))
        onset = next((t for t, v in points if sign * (v - points[0][1]) >= ONSET_FRACTION * abs(rise)), None)
    pre_tail = [(t, v) for t, v in points if t < tail_from]
    excess = [(sign * (v - plateau), t) for t, v in pre_tail if sign * (v - plateau) > 0]
    if excess:
        best_excess, best_t = max(excess)
        overshoot = KineticsOvershoot(value=_r(best_excess), at_s=_r(best_t))
    else:
        overshoot = KineticsOvershoot(value=0.0, at_s=None)
    fitted = None
    if fit:
        fitted = fit_mono_exponential(points, step_s=step_s, duration_s=duration)
    return KineticsMeasures(
        **common, status="ok",
        plateau_value=_r(plateau), plateau_tail_from_s=_r(tail_from), plateau_tail_s=_r(duration - tail_from),
        plateau_n=len(tail), late_slope_per_min=_r(late_slope),
        plateau_from_s=_r(plateau_from), plateau_from_rule=plateau_from_rule,
        plateau_reached=verdict, decided_by=decided_by,
        rise=_r(rise), rise_pct_of_plateau=_r(rise_pct), onset_lag_s=_r(onset), time_to_pct=time_to,
        overshoot=overshoot, fit=fitted,
    )


#: What ``decided_by`` says on a rest, where the plateau rule is not applied. When no
#: shape was read (``status`` not ``ok``) the read's own reason follows it, after
#: :data:`REST_NOT_APPLICABLE_PREFIX`, in place of the claim about the numbers.
REST_NOT_APPLICABLE_PREFIX = (
    "a rest segment: the plateau rule reads whether a rep's climb settled and is not applied to a rest"
)
REST_NOT_APPLICABLE = (
    f"{REST_NOT_APPLICABLE_PREFIX}; the numbers above describe the rest's shape, and on hr the recovery block "
    "reads what HR recovered"
)


def build_kinetics(
    subject: SessionSubject, structure: SessionStructure, *, segment: str, channel: str, fit: bool
) -> SessionKinetics:
    """``session_kinetics`` for one segment id and one channel (a rest: see the module docstring)."""
    if channel not in STREAM_CHANNELS:
        raise Refused(f"unknown channel {channel!r}; the stream channels are {list(STREAM_CHANNELS)}")
    start_s, end_s, seg = resolve_segment(structure, segment)
    coverage = subject.coverage
    payload = subject.stream.payload if subject.stream is not None else None
    carried = channel in coverage.channels_present and payload is not None
    samples = samples_in(payload, channel, start_s, end_s) if carried and payload is not None else []
    measures = compute_kinetics(
        samples, start_s=start_s, end_s=end_s, step_s=coverage.step_s, channel=channel, carried=carried, fit=fit,
    )
    rest = is_rest(seg)
    if rest:
        # No shape read (not carried, no samples, too few): say why, not "the numbers above".
        decided_by = (
            REST_NOT_APPLICABLE if measures.status == "ok"
            else f"{REST_NOT_APPLICABLE_PREFIX}; {measures.decided_by}"
        )
        measures = measures.model_copy(update={
            "plateau_reached": "not_applicable", "decided_by": decided_by,
            "plateau_from_s": None, "plateau_from_rule": None,
        })
    return SessionKinetics(
        **measures.model_dump(),
        activity_key=subject.activity_key,
        date=subject.day.isoformat(),
        sport=subject.activity.sport_type.value,
        segment=SegmentMarker(id=segment, start_s=start_s, end_s=end_s),
        target=seg.target if seg is not None else None,
        recovery=build_recovery(subject, structure, rest_segment=segment) if rest and channel == RECOVERY_CHANNEL
        else None,
        coverage=coverage,
    )
