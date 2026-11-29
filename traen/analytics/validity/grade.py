"""What a gradient-blind drift metric could not see (gap 8 SS2.4; measured since #319).

On a RUN, `hr_pace_decoupling` is raw speed / HR per temporal half of the
continuous work portion (warm-up and cool-down stripped by the bout detector's
boundaries; None when the session was structured), reported as Friel's
(EF1 - EF2) / EF1 (`transformers/garmin.py`, E-S160). The construct is standard
- Billat, Palacin, Correa & Pycke (*Front Psychol* 2020;10:3026) use its
reciprocal, "cardiac cost (CC: HR divided by running velocity)", as an index of
cardiovascular drift - and this module does not touch it. On a RIDE the same
column holds Pw:Hr (power per heartbeat) drift, which the terrain does not
confound because the power already carries it, so this module is consulted
for runs only - `analytics.efficiency.decoupling_basis` is the readers' gate
(audit 2.10).

**The confound.** Speed is not effort when the gradient changes: uphill interval
running elicits higher oxygen uptake than level running in well-trained runners
(Held, Rappelt, Giesen, Wiedenmann, Deutsch, Wicker & Donath, *Front Physiol*).
A run whose climbing is weighted late therefore produces a positive drift figure
with no fatigue in it, and the archive shows the effect: over 256 runs of 30 min
or more across two years, elevation gain PER KM correlates r = +0.301 with
decoupling (raw gain, r = -0.029 - it is the density of climbing that tracks the
drift, which is the physically sensible direction).

**Why the fix is a caveat and not a better metric.** The obvious repair is to
divide by grade-adjusted speed. `avg_grade_adjusted_speed_ms` exists on **80 of
804** runs for one athlete and **0 of 530** for the other, so a GAP-based variant
would be unavailable on the runs that need it. Decomposing the altitude stream
into METRES per bin is forbidden: gap 7 measured the stored elevation columns
against those same streams at 0.62x and 0.23x for the two athletes on the same
terrain, and gap 8's census found ascent no better (0.627 / 0.285) — summed
per-bin deltas count altimeter jitter as climbing. Absolute metres off that
channel are not a quantity.

**What survives.** Two things. A SHARE — the per-athlete factor on summed
deltas is multiplicative over one stream, so it cancels out of "what fraction
of this activity's climbing fell in its second half". And, since #319, a
windowed SLOPE: the derived ``grade`` channel
(`transformers/stream_builder.derive_grade`) is rise over ≥ 100 m of travel, a
ratio of two differences rather than a sum of small ones, so the jitter that
inflates a summed total divides by the window instead of accumulating. Where
the grade channel exists the reading is the mean grade of each temporal half —
a measurement of what the drift number could not see; where only altitude
exists it stays the share. Both are reported next to the drift number rather
than folded into it, and ``basis`` says which decided the sentence.
"""

from __future__ import annotations

from traen.schemas.validity import GradeContext
from traen.transformers.domain_classifier import DECOUPLING_MIN_PAIRS_PER_HALF
from traen.transformers.stream_builder import GRADE_SMOOTHING_M, STREAM_STEP_S

#: Below this, the altitude channel is too short to split meaningfully: the decoupling
#: metric's own floor, ``DECOUPLING_MIN_PAIRS_PER_HALF`` valid 1 Hz pairs per half,
#: expressed in the stream's bins (``STREAM_STEP_S`` seconds each). The same bar in
#: the stream's own units, NOT an independent threshold, so it moves with the floor.
_MIN_SAMPLES = 2 * DECOUPLING_MIN_PAIRS_PER_HALF // STREAM_STEP_S

#: A run can be genuinely flat, in which case the share is arithmetic noise over
#: a tiny denominator. Below this total ascent the share is not reported and the
#: statement says the terrain was flat instead.
_MIN_TOTAL_CLIMB_M = 10.0

#: Grade samples each temporal half must carry before the half-mean is a
#: reading rather than a handful of bins: a quarter of `_MIN_SAMPLES` (which is
#: whole-activity), i.e. half of the samples a half holds at that floor —
#: the grade channel may be thinner than the altitude it derives from.
_MIN_GRADE_SAMPLES_PER_HALF = _MIN_SAMPLES // 4

#: Difference between the halves' mean grades (percentage points) below which
#: the two halves are called comparably graded. ENGINEERING CHOICE, sized to the
#: construct it qualifies: Minetti, Moia, Roi, Susta & Ferretti (*J Appl
#: Physiol* 2002;93:1039) fit the energy cost of running against gradient with a
#: level-running slope of ~19.5 J·kg⁻¹·m⁻¹ per unit gradient on a ~3.6
#: J·kg⁻¹·m⁻¹ base — on the order of 5 % more cost per percentage point of
#: grade — which is the same order as the drift figure itself (a 5 % decoupling
#: is the field's conventional "aerobic" bar). One percentage point of mean
#: grade between the halves is therefore a terrain effect the drift number
#: cannot be read through. Not validated on this archive.
_MATERIAL_HALF_GRADE_DELTA_PCT = 1.0

_BLIND = (
    "Decoupling is HR divided by RAW speed and is blind to gradient; uphill running "
    "raises oxygen cost at the same speed. "
)


def _ascent(samples: list[float | None]) -> float:
    """Summed positive deltas. Scale-affected, so only ever used inside a ratio."""
    total = 0.0
    for a, b in zip(samples, samples[1:]):
        if a is not None and b is not None and b > a:
            total += b - a
    return total


def _half_means(grade: list[float | None] | None, mid: int) -> tuple[float, float] | None:
    """Mean grade per temporal half, or None when either half is too thin."""
    if not grade:
        return None
    halves = []
    for part in (grade[:mid], grade[mid:]):
        present = [g for g in part if g is not None]
        if len(present) < _MIN_GRADE_SAMPLES_PER_HALF:
            return None
        halves.append(sum(present) / len(present))
    return round(halves[0], 2), round(halves[1], 2)


def grade_context(
    altitude: list[float | None] | None,
    grade: list[float | None] | None = None,
) -> GradeContext | None:
    """Where this activity's climbing fell — a measured grade per half when the
    stream carries the derived ``grade`` channel, the ascent share otherwise.

    Returns None when there is no altitude channel or too few samples - a
    caveat nobody can support is worse than silence. ``grade`` is the stream's
    derived channel (stored, or completed at read); passing it is what turns the
    caveat into a measurement, and leaving it out keeps the share-only path for
    a row whose distance channel cannot support a slope.
    """
    if not altitude:
        return None
    present = [a for a in altitude if a is not None]
    if len(present) < _MIN_SAMPLES:
        return None

    mid = len(altitude) // 2
    first = _ascent(altitude[:mid])
    second = _ascent(altitude[mid:])
    total = first + second
    means = _half_means(grade, mid)
    basis = "grade_channel" if means is not None else "climb_share"
    first_mean, second_mean = means if means is not None else (None, None)

    if total < _MIN_TOTAL_CLIMB_M:
        measured = (
            f" Mean grade {first_mean:+.1f} % in the first half and {second_mean:+.1f} % in the "
            f"second (grade channel, {GRADE_SMOOTHING_M:.0f} m window)."
            if means is not None else ""
        )
        return GradeContext(
            second_half_climb_share=0.5,
            total_climb_samples=len(present),
            basis=basis,
            first_half_mean_grade_pct=first_mean,
            second_half_mean_grade_pct=second_mean,
            statement=(
                "Decoupling is HR divided by RAW speed and is blind to gradient. This "
                "activity was effectively flat, so gradient does not explain any drift in it."
                + measured
            ),
        )

    share = second / total
    if means is not None:
        delta = second_mean - first_mean
        measured = (
            f"Mean grade was {first_mean:+.1f} % in the first half and {second_mean:+.1f} % in the "
            f"second (grade channel, {GRADE_SMOOTHING_M:.0f} m window; {share:.0%} of the climbing "
            f"fell in the second half)"
        )
        if delta >= _MATERIAL_HALF_GRADE_DELTA_PCT:
            reading = (
                f"{measured}, so part of any positive drift is terrain rather than fatigue. Do not "
                f"attribute it to fatigue without a flatter comparison."
            )
        elif delta <= -_MATERIAL_HALF_GRADE_DELTA_PCT:
            reading = (
                f"{measured} - the terrain got easier, which biases the drift figure DOWNWARD. A "
                f"drift reading here understates rather than overstates."
            )
        else:
            reading = (
                f"{measured}, so the two halves are comparably graded and gradient does not "
                f"explain a difference between them."
            )
    elif share >= 0.65:
        reading = (
            f"{share:.0%} of this activity's climbing fell in its second half, so part of any "
            f"positive drift is terrain rather than fatigue. Do not attribute it to fatigue "
            f"without a flatter comparison."
        )
    elif share <= 0.35:
        reading = (
            f"Only {share:.0%} of this activity's climbing fell in its second half - the "
            f"terrain got easier, which biases the drift figure DOWNWARD. A drift reading "
            f"here understates rather than overstates."
        )
    else:
        reading = (
            f"{share:.0%} of this activity's climbing fell in its second half, so the two "
            f"halves are comparably graded and gradient does not explain a difference "
            f"between them."
        )
    return GradeContext(
        second_half_climb_share=round(share, 3),
        total_climb_samples=len(present),
        basis=basis,
        first_half_mean_grade_pct=first_mean,
        second_half_mean_grade_pct=second_mean,
        statement=_BLIND + reading,
    )
