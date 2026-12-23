"""The expected response of a planned bout (session stimulus W2b; the doc's W2 items 3-5,
V-A1 to V-A6).

A planned bout names one authored measure (the authoring contract's one-measure rule,
W2a). This module translates it into what the other measures are **expected** to read —
population predictions with wide individual error, shown beside the prescription as a
secondary line and never exported to a device. One is the athlete's own: the heart rate of a
steady zone 2 ride indoors (:mod:`.own_hr`), where the table is not enabled:

- **expected HR** (a bpm range) for a steady power- or pace-authored work bout of at
  least 6 min at or below threshold, with a usable LTHR for the sport, for a sport and
  zone whose retrospective coverage passed (:data:`EXPECTED_HR_ENABLED`). The range is
  the published correspondence between the sport's zones (:data:`COGGAN_HR_FOR_POWER` for
  bikes; Friel's shared run zone numbers, read from the athlete's run HR zone set, for
  runs), taken against the athlete's LTHR. It is judged on the mean from minute 3
  (:data:`SCORED_FROM_SECONDS`): HR covers most of its rise within 1-2 min in trained
  athletes but never truly plateaus (V-A1). Beyond minute 10 its upper bound widens by
  :data:`DRIFT_PER_30_MIN` of itself per 30 min, the cardiovascular drift of temperate
  conditions (V-A3); in heat (:data:`HEAT_MARK_C`) the comparison is marked
  conditions-affected rather than scored. Never for swims: wrist HR in water is not a
  measurement (V-A6). A provisional LTHR gives none: the profile this module is handed is
  the selection pipeline's targeting dictionary (``zones_view.build_threshold_dict``
  without ``include_stale``), which never carries the provisional estimate.
- **expected power or pace** ("≈", low confidence) for an HR- or RPE-authored work bout:
  the same correspondence read backwards (:func:`expected_output_fraction`, also W3c's
  inverse mapping), or the RPE read by the one RPE rule (``estimator.rpe_reading``).
- **expected RPE** for a target-authored work bout with no authored RPE: the one RPE
  module's bout table for the bout's label (``traen.rpe.bout_rpe_range``). An authored
  RPE is the author's feel cue and gets no derived RPE beside it.

**Where it shows** (W2 item 4): the prescription analysis, per work set; the dashboard
session view, as a secondary "expected" line; nowhere in a Garmin or Zwift export (the
exporters read only the authored prescription). **After the session** (item 5)
:func:`score_hr` compares a matched steady bout's observed mean with its range, and
``plan_compare`` carries the result as ``hr_vs_expected``.

A write records the expectations it predicted on the session's plan revision (W2c,
:mod:`traen.analytics.prediction`): ``plan_compare`` scores against that record, and the
session view's line shows the record on the session's latest revision, never a
recomputation. Only the draft prescription analysis computes them live, under today's
anchors.

Every table and constant is plain frozen data, so W2c can hash it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.estimator import bout_duration_hours, rpe_reading
from traen.analytics.response.models import (
    BoutExpectation,
    ExpectedHr,
    ExpectedOutput,
    ExpectedRpe,
    HrVsExpected,
    HrWithheld,
)
from traen.intensity_domains import (
    DomainBand,
    ZoneSchemaKey,
    band_at,
    base_zone_name,
    served_zones,
)
from traen.intensity_resolver import (
    IntensityTarget,
    anchor_value,
    anchor_zone_key,
    intensity_fraction,
    offset_resolvable,
)
from traen.rpe import bout_rpe_range, zone_bands
from traen.schemas.interval_adherence import PlannedBout

#: The sports an expected HR can exist for. Never swims (V-A6).
HR_SPORTS = ("bike", "run")

#: A steady bout must last at least this long for an expected HR (V-A1: bouts of at
#: least 6 min, so the judged portion from minute 3 is at least 3 min).
MIN_STEADY_SECONDS = 360.0
#: The expected HR is judged on the mean from this second of the bout (V-A1).
SCORED_FROM_SECONDS = 180.0
#: Beyond this second the upper bound widens by the drift allowance (V-A3: drift starts
#: from about 10 min).
DRIFT_FROM_SECONDS = 600.0
#: The temperate drift allowance: about 2 % of the expected HR per 30 min (V-A3, Coyle &
#: González-Alonso 2001; Stevenson 2022 found +8.2 % over 2 h below VT1).
#: Not calibrated: no steady bout over 12 min in production (phase-4 coverage census,
#: 2026-10-01). Every qualifying bout lasted 6-12 min, so the census's one calibration
#: pass (0, 2 and 4 %) could not tell the allowances apart; by the doc's stopping rule the
#: literature value stays until long steady bouts appear in the data.
DRIFT_PER_30_MIN = 0.02
#: At or above this air temperature (deg C, the activity's weather record) a comparison
#: is marked conditions-affected and not scored. A policy choice: the drift allowance's
#: evidence is temperate, the heat studies (11-19 % per 30 min) were at 35 C (V-A3), and
#: between them nothing was measured, so no comparison is scored on an allowance outside
#: the conditions its evidence came from.
HEAT_MARK_C = 30.0

#: The sport and zone combinations an expected HR is shown and scored for: those whose
#: retrospective coverage census reached the doc's 70 % bar (W2's stopping rule) on real
#: evidence. Each is ``(sport, zone)`` with the zone named in the bout's authored system
#: (Coggan's power zones for bikes, Friel's pace zones for runs). Elsewhere no HR
#: expectation is shown.
#:
#: The phase-4 coverage census (2026-10-01, ``b5ff3d60:scripts/expected_hr_coverage.py``
#: read-only on production; recorded verbatim in
#: ``b5ff3d60:wiki/overall-project/session-stimulus/implementation/progress.md``,
#: "Census (phase 4): W2b's expected-HR coverage"):
#:
#: The rule a combination passes by is :func:`coverage_passes`: the 70 % bar plus the
#: owner's minimum count of 2026-10-02 (at least 10 bouts from at least 5 sessions).
#:
#: - **bike Z3: enabled.** 15 bouts from 5 sessions, all 15 within (share 1.00).
#: - bike Z1 (2 bouts, 2 sessions) and run Z1 (5 bouts, 1 session) reach the bare 70 % bar
#:   only trivially (Z1 has no lower bound) and fail the minimum count: they wait for data.
#:   Adding one is one line here and one census row in
#:   ``tests/traen/analytics/response/test_expected.py`` (``PHASE_4_COVERAGE_CENSUS``).
#: - bike Z2 (2 bouts from 2 sessions, 1 within: share 0.50) fails.
EXPECTED_HR_ENABLED: frozenset[tuple[str, str]] = frozenset({("bike", "Z3")})

#: The bar the coverage census holds each combination to (a policy choice, not a
#: research figure; the doc's W2 stopping rule).
COVERAGE_BAR = 0.70
#: The owner's minimum count beside the bar (ruling of 2026-10-02, on the design session's
#: recommendation in the phase-4 coverage census). Bouts in one session share its day, its
#: fatigue and its conditions, so they are not independent: separate sessions are counted
#: too. 9 independent all-within observations is what a 95 % Wilson lower bound of 0.70
#: needs; the owner chose 10 bouts from 5 sessions, knowing the strict reading enables
#: nothing yet.
COVERAGE_MIN_BOUTS = 10
COVERAGE_MIN_SESSIONS = 5


def coverage_passes(share_within: float | None, bouts: int, sessions: int) -> bool:
    """Whether a sport and zone's retrospective coverage passes the owner's rule: a within
    share of at least :data:`COVERAGE_BAR` from at least :data:`COVERAGE_MIN_BOUTS` scored
    bouts in at least :data:`COVERAGE_MIN_SESSIONS` separate sessions."""
    return (
        share_within is not None
        and share_within >= COVERAGE_BAR
        and bouts >= COVERAGE_MIN_BOUTS
        and sessions >= COVERAGE_MIN_SESSIONS
    )

#: Coggan's %-of-threshold-HR column beside his power levels (Coggan 2001, as
#: TrainingPeaks republishes it), keyed by the level's zone in the served bike power set:
#: L1 <= 68 %, L2 69-83 %, L3 84-94 %, L4 95-105 %, L5 >= 106 % of threshold HR (L6 and
#: L7 carry none: "N/A"). Read half-open, each level up to the next one's floor, so a
#: mean of 83.6 % has a level. Fractions of LTHR; None is an open side.
COGGAN_HR_FOR_POWER: Mapping[str, tuple[float | None, float | None]] = MappingProxyType({
    "Z1": (None, 0.69),
    "Z2": (0.69, 0.84),
    "Z3": (0.84, 0.95),
    "Z4": (0.95, 1.06),
    "Z5": (1.06, None),
})

#: The output anchor of each sport, its served zone system, and the HR anchor beside it.
_OUTPUT_OF = {"bike": "ftp", "run": "threshold_speed", "swim": "css"}
_LTHR_OF = {"bike": "lthr_bike", "run": "lthr_run"}
_HR_KEY: dict[str, ZoneSchemaKey] = {"bike": ("bike", "heart_rate"), "run": ("run", "heart_rate")}
_OUTPUT_METRIC = {"bike": "power", "run": "pace", "swim": "pace"}
_EASY_DOMAINS = ("low", "mid")  # at or below threshold: below LT2


def _served(key: ZoneSchemaKey, zone_sets: Mapping | None) -> list[dict]:
    zones = served_zones(key, zone_sets)
    names = {z["name"] for z in served_zones(key)}
    return zones if {z["name"] for z in zones} == names else served_zones(key)


# ── the correspondence ───────────────────────────────────────────────────────


def expected_hr_fractions(
    sport: str, zone: str, zone_sets: Mapping | None = None
) -> tuple[float | None, float | None] | None:
    """The expected HR range of a bout in the output zone ``zone`` (Coggan's power zone
    for a bike, Friel's pace zone for a run), as fractions of LTHR; None when the
    correspondence has no row for it (a bike Z6, a swim)."""
    name = base_zone_name(zone)
    if sport == "bike":
        return COGGAN_HR_FOR_POWER.get(name)
    if sport == "run":
        hr = next((z for z in _served(_HR_KEY["run"], zone_sets) if z["name"] == name), None)
        if hr is None:
            return None
        lower = float(hr["lower"])
        return (lower if lower > 0 else None, float(hr["upper"]) if hr["upper"] is not None else None)
    return None


def _knots(sport: str, zone_sets: Mapping | None) -> list[tuple[float, float]]:
    """The correspondence as (HR fraction, output fraction) points at each zone's floor."""
    output = zone_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], zone_sets)
    knots: list[tuple[float, float]] = []
    for band in output:
        hr = expected_hr_fractions(sport, band.name, zone_sets)
        if hr is None or hr[0] is None or band.lower <= 0:
            continue
        knots.append((hr[0], band.lower))
    return sorted(knots)


def expected_output_fraction(sport: str, hr_fraction: float, zone_sets: Mapping | None = None) -> float | None:
    """The output (a fraction of FTP or threshold speed) a bout held at ``hr_fraction`` of
    LTHR is expected to produce: the correspondence read backwards, linearly between the
    zones' floors, proportionally below the first and on the last segment's slope above
    the top. None for a sport without the correspondence (swim). The session stimulus
    W3c forecasts an HR-anchored bout on it."""
    if sport not in HR_SPORTS:
        return None
    knots = _knots(sport, zone_sets)
    if hr_fraction <= knots[0][0]:
        return round(hr_fraction * knots[0][1] / knots[0][0], 4)
    for (h0, o0), (h1, o1) in zip(knots, knots[1:], strict=False):
        if h0 <= hr_fraction <= h1:
            return round(o0 + (hr_fraction - h0) / (h1 - h0) * (o1 - o0), 4)
    (h0, o0), (h1, o1) = knots[-2], knots[-1]
    return round(o1 + (hr_fraction - h1) * (o1 - o0) / (h1 - h0), 4)


def drift_high(high_bpm: float, seconds: float) -> float:
    """The upper bound at the end of a bout of ``seconds``: widened beyond minute 10 by
    :data:`DRIFT_PER_30_MIN` of itself per 30 min (V-A3)."""
    extra = max(0.0, seconds - DRIFT_FROM_SECONDS) / 1800.0
    return high_bpm * (1.0 + DRIFT_PER_30_MIN * extra)


def expected_hr(
    sport: str, zone: str, lthr: float, seconds: float, zone_sets: Mapping | None = None
) -> ExpectedHr | None:
    """The expected HR of a steady bout of ``seconds`` in the output zone ``zone``, against
    ``lthr``; no gate but the correspondence's own (:func:`expect_bout` holds the rule,
    and the coverage census reads this to test it)."""
    fractions = expected_hr_fractions(sport, zone, zone_sets)
    if fractions is None:
        return None
    low, high = fractions
    high_bpm = round(lthr * high) if high is not None else None
    return ExpectedHr(
        zone=base_zone_name(zone),
        low_bpm=round(lthr * low) if low is not None else None,
        high_bpm=high_bpm,
        drift_high_bpm=round(drift_high(high_bpm, seconds)) if high_bpm is not None else None,
        lthr_bpm=float(lthr),
        basis="coggan_fthr" if sport == "bike" else "friel_shared_zones",
        seconds=float(seconds),
    )


# ── one planned bout ─────────────────────────────────────────────────────────

#: The athlete's own range of a steady bout, by its zone's band, its seconds and the share of threshold it is written
#: at, None for the whole zone (``own_hr.OwnHr.expected``, bound to the session's day and the bout's place); None where
#: it gives none.
OwnRange = Callable[[DomainBand, float, float | None], ExpectedHr | None]


def _target(bout: PlannedBout) -> IntensityTarget | None:
    modes = (bout.intensity_zone, bout.intensity_percent, bout.intensity_offset)
    if not bout.intensity_of or all(m is None for m in modes):
        return None
    try:
        target = IntensityTarget(
            zone=bout.intensity_zone, percent=bout.intensity_percent, offset=bout.intensity_offset,
            of=bout.intensity_of,
        )
        anchor_zone_key(target.of)
    except (ValueError, KeyError):
        return None
    return target


def _fraction(target: IntensityTarget, profile: Mapping, zone_sets: Mapping) -> float | None:
    if target.offset is not None:
        if not offset_resolvable(target.of) or anchor_value(dict(profile), target.of) is None:
            return None
    try:
        return intensity_fraction(target, dict(profile), dict(zone_sets))
    except (ValueError, KeyError):
        return None


def _band(target: IntensityTarget, fraction: float, zone_sets: Mapping) -> DomainBand:
    bands = zone_bands(anchor_zone_key(target.of), zone_sets)
    if target.zone is not None:
        named = next((b for b in bands if b.name == base_zone_name(target.zone)), None)
        if named is not None:
            return named
    return band_at(bands, fraction)


def _hr_fraction_range(target: IntensityTarget, zone_sets: Mapping) -> tuple[float | None, float | None] | None:
    """An HR target's range as fractions of LTHR (a percent is one point)."""
    if target.percent is not None:
        return target.percent / 100.0, target.percent / 100.0
    if target.zone is None:
        return None
    zone = next(
        (z for z in _served(anchor_zone_key(target.of), zone_sets) if z["name"] == base_zone_name(target.zone)), None
    )
    if zone is None:
        return None
    lower = float(zone["lower"])
    return (lower if lower > 0 else None, float(zone["upper"]) if zone["upper"] is not None else None)


def _output(
    sport: str, low: float | None, high: float | None, profile: Mapping, source: str
) -> ExpectedOutput | None:
    of = _OUTPUT_OF[sport]
    anchor = anchor_value(dict(profile), of)
    if anchor is None or (low is None and high is None):
        return None
    return ExpectedOutput(
        metric=_OUTPUT_METRIC[sport],  # type: ignore[arg-type]
        of=of,  # type: ignore[arg-type]
        low=round(low * anchor, 3) if low is not None else None,
        high=round(high * anchor, 3) if high is not None else None,
        source=source,  # type: ignore[arg-type]
    )


def _rpe_output(bout: PlannedBout, sport: str, profile: Mapping, zone_sets: Mapping) -> ExpectedOutput | None:
    """The expected power or pace of an RPE-authored work bout: each authored rating read by
    the one RPE rule (``estimator.rpe_reading``, the reading the forecast, the audit and the
    prescription analysis give the same bout), the lower rating the low end, the higher the
    high end; one point for a single rating. So a long RPE swim reads the all-day floor, never the bout
    table's threshold. The ends are read on purpose, not the range's midpoint the class reads
    (``rpe.authored_rpe``): a short easy bout authored 2-3 expects 0.83 to 0.91 of a run's
    threshold speed, its class endurance, its widest plausible output a tempo-edge pace."""
    ratings = sorted(r for r in (bout.rpe_min, bout.rpe_max) if r is not None)
    if not ratings:
        return None
    readings = [
        rpe_reading(bout.model_copy(update={"rpe_min": r, "rpe_max": r}), sport, dict(profile), dict(zone_sets))
        for r in (ratings[0], ratings[-1])
    ]
    if any(f is None for f in readings):
        return None
    return _output(sport, readings[0], readings[-1], profile, "rpe")


def expect_bout(
    bout: PlannedBout,
    sport: str,
    profile: Mapping,
    zone_sets: Mapping | None = None,
    *,
    enabled: frozenset[tuple[str, str]] | None = None,
    own: OwnRange | None = None,
) -> BoutExpectation | None:
    """What one planned WORK bout is expected to cost; None for any other bout, or when
    nothing can be said. ``profile`` is the athlete's usable anchors (the targeting
    dictionary: a provisional LTHR is never in it) and ``zone_sets`` the current zone sets,
    both in resolver form; ``enabled`` defaults to :data:`EXPECTED_HR_ENABLED`. ``own`` is asked for
    a steady bout the table is not enabled for, and only a plan write passes one."""
    if bout.intent != "work":
        return None
    zone_sets = zone_sets or {}
    allowed = EXPECTED_HR_ENABLED if enabled is None else enabled
    target = _target(bout)
    hr: ExpectedHr | None = None
    output: ExpectedOutput | None = None
    rpe: ExpectedRpe | None = None
    withheld: HrWithheld | None = None

    if target is None:
        withheld = "swim" if sport == "swim" else "not_power_or_pace"
        if bout.rpe_min is not None or bout.rpe_max is not None:
            output = _rpe_output(bout, sport, profile, zone_sets)
    else:
        fraction = _fraction(target, profile, zone_sets)
        if fraction is None:
            return None
        band = _band(target, fraction, zone_sets)
        if bout.rpe_min is None and bout.rpe_max is None:
            expected = bout_rpe_range(band.label)
            if expected is not None:
                rpe = ExpectedRpe(label=band.label, low=expected[0], high=expected[1])
        hr_authored = target.of in ("lthr_bike", "lthr_run")
        if hr_authored:
            withheld = "not_power_or_pace"
            span = _hr_fraction_range(target, zone_sets)
            if span is not None and sport in HR_SPORTS:
                low = expected_output_fraction(sport, span[0], zone_sets) if span[0] is not None else None
                high = expected_output_fraction(sport, span[1], zone_sets) if span[1] is not None else None
                output = _output(sport, low, high, profile, "hr")
        elif sport not in HR_SPORTS:
            withheld = "swim"
        elif bout.is_progression:
            withheld = "progression"
        else:
            hours = bout_duration_hours(bout, fraction, dict(profile), sport)
            seconds = hours * 3600.0 if hours is not None else None
            lthr = anchor_value(dict(profile), _LTHR_OF[sport])
            if seconds is None or seconds < MIN_STEADY_SECONDS:
                withheld = "short"
            elif band.domain not in _EASY_DOMAINS:
                withheld = "above_threshold"
            elif lthr is None:
                withheld = "no_lthr"
            elif (sport, band.name) in allowed:
                hr = expected_hr(sport, band.name, lthr, seconds, zone_sets)
                withheld = None if hr is not None else "above_threshold"
            else:
                hr = own(band, seconds, None if target.zone == band.name else fraction) if own is not None else None
                withheld = None if hr is not None else "not_enabled"

    expectation = BoutExpectation(hr=hr, output=output, rpe=rpe, hr_withheld=withheld)
    return None if expectation.empty else expectation


# ── after the session ────────────────────────────────────────────────────────

#: A window's mean needs at least this share of valid samples (as the interval
#: analytics' own window means do).
_MIN_VALID_SHARE = 0.60


def scored_mean(samples: Sequence[float | None], step_s: int, start_s: float, end_s: float) -> float | None:
    """The mean of a stored stream channel over the scored portion of a bout: from
    :data:`SCORED_FROM_SECONDS` after ``start_s`` to ``end_s`` (seconds into the
    activity; one stored bin per ``step_s``). None when under 60 % of it is valid."""
    first = int(math.ceil((start_s + SCORED_FROM_SECONDS) / step_s))
    last = int(end_s // step_s)
    window = list(samples[max(0, first) : max(0, last)])
    if not window:
        return None
    valid = [float(v) for v in window if v is not None and v > 0]
    if len(valid) / len(window) < _MIN_VALID_SHARE:
        return None
    return sum(valid) / len(valid)


def score_hr(
    expected: ExpectedHr,
    hr: Sequence[float | None] | None,
    step_s: int,
    start_s: float,
    end_s: float,
    *,
    temp_c: float | None = None,
    unlike: str | None = None,
) -> HrVsExpected:
    """``hr_vs_expected`` for one executed steady bout (``start_s``..``end_s`` into the
    activity), against its expected range, a table's drift allowance read at the executed
    bout's length. Heat marks it conditions-affected instead of scoring it. ``unlike``: why the
    athlete's own range is not compared with this ride (``own_hr.why_not_compared``)."""
    seconds = end_s - start_s
    own = expected.basis == "own_rides_indoors"
    high = expected.high_bpm if own or expected.high_bpm is None else round(drift_high(expected.high_bpm, seconds))
    base = {"expected_low_bpm": expected.low_bpm, "expected_high_bpm": high, "zone": expected.zone,
            "basis": expected.basis}
    if unlike is not None:
        return HrVsExpected(verdict="not_comparable", reason=unlike, **base)
    if hr is None:
        return HrVsExpected(verdict="not_comparable", reason="no HR stream", **base)
    if seconds < MIN_STEADY_SECONDS:
        return HrVsExpected(verdict="not_comparable", reason="executed bout under 6 min", **base)
    mean = scored_mean(hr, step_s, start_s, end_s)
    if mean is None:
        return HrVsExpected(verdict="not_comparable", reason="HR missing over the scored portion", **base)
    observed = round(mean, 1)
    if temp_c is not None and temp_c >= HEAT_MARK_C:
        return HrVsExpected(
            verdict="not_comparable", observed_mean_bpm=observed, reason=f"conditions-affected: {temp_c:.0f} C", **base
        )
    if expected.low_bpm is not None and observed < expected.low_bpm:
        verdict = "below"
    elif high is not None and observed > high:
        verdict = "above"
    else:
        verdict = "within"
    return HrVsExpected(verdict=verdict, observed_mean_bpm=observed, **base)


_PHRASE = {"above": "above expected HR", "within": "within expected HR", "below": "below expected HR",
           "not_comparable": "not comparable"}


def summarise(scores: Sequence[HrVsExpected]) -> str | None:
    """The ``plan_compare`` row's summary: "3 of 4 steady bouts above expected HR; 1
    within expected HR". None with nothing scored."""
    if not scores:
        return None
    counts: dict[str, int] = {}
    for s in scores:
        counts[s.verdict] = counts.get(s.verdict, 0) + 1
    order = sorted(counts, key=lambda v: (-counts[v], list(_PHRASE).index(v)))
    lead, rest = order[0], order[1:]
    text = f"{counts[lead]} of {len(scores)} steady bouts {_PHRASE[lead]}"
    return "; ".join([text, *(f"{counts[v]} {_PHRASE[v]}" for v in rest)])


__all__ = [
    "COGGAN_HR_FOR_POWER", "COVERAGE_BAR", "COVERAGE_MIN_BOUTS", "COVERAGE_MIN_SESSIONS", "DRIFT_FROM_SECONDS",
    "DRIFT_PER_30_MIN", "EXPECTED_HR_ENABLED", "coverage_passes",
    "HEAT_MARK_C", "HR_SPORTS", "MIN_STEADY_SECONDS", "SCORED_FROM_SECONDS", "drift_high",
    "expect_bout", "expected_hr", "expected_hr_fractions", "expected_output_fraction", "score_hr", "scored_mean",
    "summarise",
]
