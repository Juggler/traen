"""Threshold-relative band classifier + session labeler — pipeline layers 3+4.

Aggregates the bout detector's intensity bands and maps them to product labels.
The bands come from each sport's one intensity table (:mod:`traen.intensity_domains`,
session stimulus W4a): a zone's label is its band, and below the lower boundary a
sample is ``easy``. They are the served zone systems' conventions, not measured
metabolic domains.

Every label is this module's, and ``SessionIntent.label_source`` names the reading
that answered: ``bands`` (band minutes inside the detected work bouts,
:func:`classify_session`), ``volume_gate`` (too little deliberate work to read a
band, so duration and load decide recovery vs endurance — on a swim a pace-weighted
reading in the load's place — or ``unclassified`` without even a duration) or
``zone_distribution`` (a summary-only run or ride, :func:`classify_summary_average`).
A stream-backed session, steady or structured, takes :func:`classify_session`'s verdict
(``garmin._session_label``). A row stored before W4d (2026-11-29) can still say ``knn``,
the archetype-similarity labeller that then owned steady sessions, until it is retransformed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from traen.transformers.bout_detector import BoutDetectorResult, band_cuts, classify_band
from traen.transformers.threshold_resolver import ResolvedThresholds

BAND_WEIGHTS: dict[str, float] = {
    "easy": 1.0,
    "endurance": 1.2,
    "tempo": 1.5,
    "near_threshold": 2.5,
    "above_threshold": 3.5,
    "sprint": 5.0,
}

_BAND_TO_LABEL: dict[str, str] = {
    "easy": "endurance",
    "endurance": "endurance",
    "tempo": "tempo",
    "near_threshold": "threshold",
    "above_threshold": "vo2max",
    "sprint": "sprint",
}

#: The longest unbroken effort whose above-threshold minutes count toward a vo2max label
#: (session stimulus W4a; the owner's A2 rule, after the label evaluation found the
#: table's first labels wrong on threshold -> vo2max).
#:
#: An effort is a bout's stretch in the threshold band or above
#: (``bout_detector.Effort``). Inside an effort longer than this, above-threshold time
#: counts as threshold time FOR THE LABEL DECISION ONLY (:func:`_label_band_minutes`).
#: The stored ``intensity_band_summary`` keeps the measured band minutes.
#:
#: The physiology: work at VO2max intensity can be sustained only for minutes. Time to
#: exhaustion at the velocity associated with VO2max is about 4-8 minutes, about 6 on
#: average, with wide individual spread (Billat & Koralsztein 1996, Sports Med 22:90-108,
#: reviewing their own and earlier measurements). VO2max intervals are prescribed
#: accordingly, as reps of about 2-8 minutes (Buchheit & Laursen 2013, Sports Med
#: 43:313-338, the HIIT review's long intervals). So above-threshold intensity across a
#: longer unbroken effort is threshold work, cardiovascular drift (Coyle &
#: Gonzalez-Alonso 2001) or an anchor that sits low, such as a provisional LTHR.
#:
#: The convention: the alignment doc's own seam reading (WHAT, W1 item 2) says "reps of
#: 10 min or more lean threshold, 3-8 min reps lean vo2max". The cut sits at the top of
#: the vo2max range, from the physiology and that convention; it was NOT tuned on any
#: evaluation data. It applies on every instrument (power, pace and heart rate alike: a
#: 20-min FTP test reads threshold whatever the stream). Sprint time is untouched, and
#: the summary-only zone-distribution path has no effort structure to read.
VO2MAX_MAX_EFFORT_MINUTES = 8.0

_TRIVIAL_BOUT_FRACTION = 0.10  # bouts < 10% of session are incidental, not decisive work
_RECOVERY_MAX_DURATION_S = 3600  # ≤ 60 minutes
_RECOVERY_MAX_LOAD = 40.0  # low training stress
_RECOVERY_MAX_ABOVE_LOWER_MIN = 5.0
_MIN_PRIMARY_MINUTES = 3.0  # band needs ≥ 3 min for primary
_MIN_SECONDARY_MINUTES = 1.5  # band needs ≥ 1.5 min for secondary
_SECONDARY_THRESHOLD = 0.15
_MIXED_THRESHOLD = 0.10
_MIXED_MIN_SECOND_MINUTES = 10.0
_STOCHASTIC_CONFIDENCE_CAP = 0.5
# A summary's average has no bout structure to corroborate its label (warm-up included,
# intervals averaged), so the summary-only path reports one fixed, low confidence (E-S153).
_ZONE_DIST_CONFIDENCE = 0.35
_HR_FALLBACK_PENALTY = 0.15
_SPRINT_HR_PENALTY = 0.20
# Reads the stored decoupling, so the writer's floor is its own
# (``DECOUPLING_MIN_PAIRS_PER_HALF``, below, E-S186).
_HR_DRIFT_THRESHOLD = 5.0
_ABOVE_THRESHOLD_IR = 1.05

#: Vocabulary of ``SessionIntent.decoupling_basis`` — what the transformer's
#: ``hr_pace_decoupling`` IS (audit 2.10): raw speed per heartbeat on a run, power
#: per heartbeat on a ride, each Friel's (EF1 − EF2) / EF1 (E-S160). Written by the
#: transformer beside the figure so a reader can tell this writer's number from an
#: older one: a pre-2026-09-03 whole-session figure carries no basis, and a run's
#: cost-ratio figure from before item 29b carries ``"hr_speed"``
#: (``analytics.efficiency.decoupling_pct`` reads both).
DECOUPLING_BASIS_SPEED_HR = "speed_hr"
DECOUPLING_BASIS_POWER_HR = "power_hr"

#: The floor under the stored ``hr_pace_decoupling`` (``garmin._aerobic_decoupling``), held
#: here beside the basis so its readers import it without the writer. It counts PAIRS, not
#: timer seconds: a pair is a second holding both a heart rate and an output reading
#: (records are 1 Hz after gap-fill, and the formula averages pairs), so each half needs at
#: least 20 min of them, the figure at least 40 min of paired work, and more wherever HR or
#: output drops out. A heuristic (E-S186): House's drift test sets a 40-min floor of steady
#: work after a 10-15 min warm-up, and cardiovascular drift starts only after 10-20 min of
#: steady work (E-S65); Friel's 1-2 h running and 2-4 h riding are what he assesses aerobic
#: endurance on, targets and not floors (E-S117). The 300-pair floor before it (5 min per
#: half) stored a figure on a 10-min jog.
#:
#: Each reader that DECIDES on the stored figure inherits it: this module's strain flag
#: (``_HR_DRIFT_THRESHOLD``) and the overreach leg (``analytics.execution_flags._is_steady``,
#: whose whole-session bar is derived from it, plus two sessions and corroboration, E-S187).
#: The Activity screen shows none below it: absent means not observed.
DECOUPLING_MIN_PAIRS_PER_HALF = 1200  # 20 min of valid 1 Hz pairs per half (E-S186)

#: Vocabulary of ``session_intent.intensity_ratio_basis`` — what the whole-session
#: ``intensity_ratio`` IS, by the branch of ``garmin._whole_session_intensity_ratio`` that
#: set it: a ride's normalised power (the stream's, or Garmin's normPower) or, on a summary
#: with none, its average power over FTP; a run's average speed over threshold speed; else
#: the average HR over the sport's LTHR. Written on both transform paths beside every ratio,
#: absent when there is none and on every row transformed before item 29d
#: (``analytics.efficiency.intensity_ratio_basis`` reads it, and that older row's basis).
RATIO_BASIS_NP = "np/ftp"
RATIO_BASIS_AVG_POWER = "avg_power/ftp"
RATIO_BASIS_SPEED = "avg_speed/threshold_speed"
RATIO_BASIS_HR = {"run": "avg_hr/lthr_run", "bike": "avg_hr/lthr_bike"}


@dataclass
class SessionIntent:
    primary: str
    secondary: str | None
    structure: str
    confidence: float
    strain: str | None
    #: The MEASURED minutes per band inside the work bouts: a physical record, which
    #: other readers use. The label decision reads it with
    #: :data:`VO2MAX_MAX_EFFORT_MINUTES` applied; this record never has the rule applied.
    intensity_band_summary: dict[str, float] = field(default_factory=dict)
    lower_boundary_basis: str | None = None
    lower_boundary_source: str | None = None
    upper_boundary_source: str | None = None
    #: Which instrument produced ``primary``/``secondary``/``confidence``:
    #: ``"bands"``, ``"volume_gate"`` or ``"zone_distribution"`` (see the module
    #: docstring). None only on the hand-built placeholders the transformer emits
    #: when there was nothing to classify with.
    label_source: str | None = None
    #: The work-portion intensity figure (:func:`work_portion_intensity_ratio`) —
    #: warm-up and cool-down stripped, on the metric the bouts were detected on.
    #: Deliberately NOT ``intensity_ratio``, which stays one whole-session figure.
    work_intensity_ratio: float | None = None
    work_intensity_basis: str | None = None
    work_portion_s: int | None = None
    #: What the stored ``hr_pace_decoupling`` is (``DECOUPLING_BASIS_*``); set
    #: by the transformer whenever it stores a figure, absent otherwise — and
    #: absent on every row written before the basis existed.
    decoupling_basis: str | None = None

    def to_dict(self) -> dict:
        payload = {
            "primary": self.primary,
            "secondary": self.secondary,
            "structure": self.structure,
            "confidence": round(self.confidence, 2),
            "strain": self.strain,
            "intensity_band_summary": {
                key: round(value, 1) for key, value in self.intensity_band_summary.items() if value > 0
            },
        }
        if self.lower_boundary_basis is not None:
            payload["lower_boundary_basis"] = self.lower_boundary_basis
        if self.lower_boundary_source is not None:
            payload["lower_boundary_source"] = self.lower_boundary_source
        if self.upper_boundary_source is not None:
            payload["upper_boundary_source"] = self.upper_boundary_source
        if self.label_source is not None:
            payload["label_source"] = self.label_source
        if self.work_intensity_ratio is not None:
            payload["work_intensity_ratio"] = self.work_intensity_ratio
            payload["work_intensity_basis"] = self.work_intensity_basis
            payload["work_portion_s"] = self.work_portion_s
        if self.decoupling_basis is not None:
            payload["decoupling_basis"] = self.decoupling_basis
        return payload


def classify_session(
    bout_result: BoutDetectorResult,
    *,
    total_duration_s: int | None = None,
    intensity_ratio: float | None = None,
    hr_pace_decoupling: float | None = None,
    is_hr_fallback: bool = False,
    load_score: float | None = None,
) -> SessionIntent:
    """Label a session from its detected bouts.

    ``primary`` never reads ``race``: nothing observable in a device file says a
    session was a competition, so this classifier does not pretend to know. A race
    is recorded from the side that owns it — the macro's ``RaceResult`` (gap 19,
    the ``record_race_result`` tool) — never inferred here.
    """
    boundary_metadata = {
        "lower_boundary_basis": bout_result.lower_boundary_basis,
        "lower_boundary_source": bout_result.lower_boundary_source,
        "upper_boundary_source": bout_result.upper_boundary_source,
    }

    band_minutes = _aggregate_band_minutes(bout_result)

    # Incidental fragments (< 10% of session) are not decisive work — UNLESS
    # they contain meaningful near/above-upper-anchor work (e.g. short VO2 reps), which
    # are deliberate efforts no matter how brief in wall-clock terms.
    total_bout_s = sum(b.duration_seconds for b in bout_result.work_bouts)
    above_upper_bout_s = sum(
        sum(
            seconds
            for band, seconds in bout.band_time.items()
            if band in ("near_threshold", "above_threshold", "sprint")
        )
        for bout in bout_result.work_bouts
    )
    bouts_trivial = not bout_result.work_bouts or (
        total_duration_s
        and total_bout_s < total_duration_s * _TRIVIAL_BOUT_FRACTION
        and above_upper_bout_s < _MIN_PRIMARY_MINUTES * 60
    )

    if bouts_trivial:
        # Not enough deliberate work to classify by band — fall back to
        # volume-based label (recovery vs endurance) when we have duration.
        # Only return unclassified when we genuinely have nothing.
        if total_duration_s:
            primary = (
                "recovery"
                if _is_recovery(band_minutes, total_duration_s, load_score)
                else "endurance"
            )
            return SessionIntent(
                primary=primary,
                secondary=None,
                structure=bout_result.structure,
                confidence=0.6,
                strain=_compute_strain(hr_pace_decoupling, intensity_ratio),
                intensity_band_summary=band_minutes,
                label_source="volume_gate",
                **boundary_metadata,
            )
        return SessionIntent(
            primary="unclassified",
            secondary=None,
            structure=bout_result.structure,
            confidence=0.1,
            strain=_compute_strain(hr_pace_decoupling, intensity_ratio),
            intensity_band_summary=band_minutes,
            label_source="volume_gate",
            **boundary_metadata,
        )

    # The label reads the band minutes with VO2MAX_MAX_EFFORT_MINUTES applied; the
    # stored summary (``band_minutes``) stays the measured record.
    label_minutes = _label_band_minutes(bout_result, band_minutes)

    # Filter bands below minimum thresholds for primary consideration.
    qualified_minutes = {band: minutes for band, minutes in label_minutes.items() if minutes >= _MIN_PRIMARY_MINUTES}
    if not qualified_minutes:
        qualified_minutes = {"easy": sum(label_minutes.values())}

    weighted = {band: minutes * BAND_WEIGHTS.get(band, 1.0) for band, minutes in qualified_minutes.items()}
    total_weighted = sum(weighted.values())
    if total_weighted == 0:
        return SessionIntent(
            primary="unclassified",
            secondary=None,
            structure=bout_result.structure,
            confidence=0.1,
            strain=None,
            intensity_band_summary=band_minutes,
            label_source="bands",
            **boundary_metadata,
        )

    sorted_bands = sorted(weighted.items(), key=lambda item: item[1], reverse=True)
    top_band, top_score = sorted_bands[0]

    primary_label: str
    secondary_label: str | None = None
    if len(sorted_bands) >= 2:
        second_band, second_score = sorted_bands[1]
        if second_score > 0 and top_score > 0:
            ratio = second_score / top_score
            second_has_enough_time = label_minutes.get(second_band, 0) >= _MIXED_MIN_SECOND_MINUTES
            if ratio >= (1 - _MIXED_THRESHOLD) and second_has_enough_time:
                primary_label = "mixed"
                secondary_label = None
            else:
                primary_label = band_to_product_label(top_band)
                if (
                    second_score >= top_score * _SECONDARY_THRESHOLD
                    and label_minutes.get(second_band, 0) >= _MIN_SECONDARY_MINUTES
                ):
                    secondary_label = band_to_product_label(second_band)
                    if secondary_label == primary_label:
                        secondary_label = None
        else:
            primary_label = band_to_product_label(top_band)
    else:
        primary_label = band_to_product_label(top_band)

    confidence = top_score / total_weighted if total_weighted > 0 else 0.1
    if bout_result.structure == "stochastic":
        confidence = min(confidence, _STOCHASTIC_CONFIDENCE_CAP)
    if is_hr_fallback:
        confidence = max(0.1, confidence - _HR_FALLBACK_PENALTY)
    if primary_label == "sprint" and is_hr_fallback:
        confidence = max(0.1, confidence - _SPRINT_HR_PENALTY)

    # Volume gate: if easy-dominant, decide recovery vs endurance
    if primary_label == "endurance" and _is_recovery(band_minutes, total_duration_s, load_score):
        primary_label = "recovery"

    strain = _compute_strain(hr_pace_decoupling, intensity_ratio)

    return SessionIntent(
        primary=primary_label,
        secondary=secondary_label,
        structure=bout_result.structure,
        confidence=round(confidence, 2),
        strain=strain,
        intensity_band_summary=band_minutes,
        label_source="bands",
        **boundary_metadata,
    )


def band_to_product_label(band: str) -> str:
    return _BAND_TO_LABEL.get(band, "unclassified")


def _is_recovery(
    band_minutes: dict[str, float],
    total_duration_s: int | None,
    load_score: float | None,
) -> bool:
    """Recovery = short, low load, and minimal work above the lower boundary.

    ``load_score`` is the session's load, except on a swim: its flat load says nothing about
    intensity, so the callers hand a pace-weighted reading (``garmin._volume_gate_reading``,
    ``estimator.swim_pace_weighted_reading``). None skips the load's condition.
    Decided by intensity, duration and load only (session stimulus W4a, decision
    D4). The HR-drift condition this rule used to carry is gone: Friel's 5 %
    decoupling cut-off is an untested coaching heuristic for long steady sessions,
    and on the 24-51 min easy runs it rejected, rising HR mostly reflected HR
    still settling. The duration cap is the running skill's own convention
    ("15-45 min typical; 45-60 min only for very durable, high-volume athletes").
    """
    duration_ok = total_duration_s is not None and total_duration_s <= _RECOVERY_MAX_DURATION_S
    load_ok = load_score is None or load_score <= _RECOVERY_MAX_LOAD
    above_lower_minutes = (
        band_minutes.get("endurance", 0)
        + band_minutes.get("tempo", 0)
        + band_minutes.get("near_threshold", 0)
        + band_minutes.get("above_threshold", 0)
        + band_minutes.get("sprint", 0)
    )
    above_lower_ok = above_lower_minutes < _RECOVERY_MAX_ABOVE_LOWER_MIN
    return duration_ok and load_ok and above_lower_ok


def _aggregate_band_minutes(bout_result: BoutDetectorResult) -> dict[str, float]:
    totals: dict[str, float] = {
        "easy": 0.0,
        "endurance": 0.0,
        "tempo": 0.0,
        "near_threshold": 0.0,
        "above_threshold": 0.0,
        "sprint": 0.0,
    }
    for bout in bout_result.work_bouts:
        for band, seconds in bout.band_time.items():
            if band in totals:
                totals[band] += seconds / 60.0
    return totals


def _label_band_minutes(bout_result: BoutDetectorResult, band_minutes: dict[str, float]) -> dict[str, float]:
    """The band minutes the label decision reads: ``band_minutes`` with the above-threshold
    minutes of every effort longer than :data:`VO2MAX_MAX_EFFORT_MINUTES` counted as
    near-threshold, so above-threshold time reaches a vo2max label only from efforts of
    at most that length. A copy: the measured ``band_minutes`` the session stores as its
    ``intensity_band_summary`` are never changed."""
    cut_s = VO2MAX_MAX_EFFORT_MINUTES * 60
    moved = sum(
        effort.above_threshold_seconds
        for bout in bout_result.work_bouts
        for effort in bout.efforts
        if effort.seconds > cut_s
    ) / 60.0
    if moved <= 0:
        return band_minutes
    label_minutes = dict(band_minutes)
    label_minutes["above_threshold"] -= moved
    label_minutes["near_threshold"] += moved
    return label_minutes


def _compute_strain(
    hr_pace_decoupling: float | None,
    intensity_ratio: float | None,
) -> str | None:
    """The strain flags. ``hr_pace_decoupling`` is the transformer's aerobic
    decoupling, which since audit 2.10 exists only for a CONTINUOUS run or
    ride over its work portion (structured sessions, swims and the summary-only
    path pass None), so the drift leg can no longer fire on interval shape;
    ``intensity_ratio`` stays the whole-session figure."""
    high_drift = hr_pace_decoupling is not None and hr_pace_decoupling > _HR_DRIFT_THRESHOLD
    above_threshold = intensity_ratio is not None and intensity_ratio > _ABOVE_THRESHOLD_IR
    if high_drift and above_threshold:
        return "high_hr_drift+above_threshold"
    if high_drift:
        return "high_hr_drift"
    if above_threshold:
        return "above_threshold_avg"
    return None


def classify_summary_average(
    avg_hr: float,
    thresholds: ResolvedThresholds,
    *,
    zones: list | None,
    total_duration_s: int,
    load_score: float | None,
    intensity_ratio: float | None,
) -> SessionIntent:
    """A summary-only run's or ride's label (E-S153): the band of its average heart rate, read as
    one sample of the stream path's band reader, so the one intensity table decides it.

    ``thresholds`` are the sport's heart-rate boundaries (``threshold_resolver.hr_thresholds``)
    and ``zones`` its own percent-of-LTHR set, else None for the defaults
    (``garmin._band_zones``). Below the lower boundary the average is ``easy``; otherwise Friel's
    Z1-Z2 read endurance, Z3 tempo, Z4-Z5a threshold and Z5b-c vo2max. Recovery comes only from
    the volume gate (:func:`_is_recovery`), the whole duration counting above the lower boundary
    when the average does, and ``load_score`` is the gate's reading (``garmin._volume_gate_reading``).
    Heart rate is the instrument because a whole-session NP / FTP is not on the zone scale (an
    endurance ride's IF is 0.75-0.85). An average is coarse, so the confidence stays
    :data:`_ZONE_DIST_CONFIDENCE`, and the stored band summary stays empty: an estimate, not
    measured minutes. A run or ride with no heart-rate zone takes no label here at all.
    """
    band = classify_band(avg_hr, band_cuts(thresholds, zones))
    primary = band_to_product_label(band)
    if primary == "endurance" and _is_recovery({band: total_duration_s / 60.0}, total_duration_s, load_score):
        primary = "recovery"
    return SessionIntent(
        primary=primary,
        secondary=None,
        structure="continuous",
        confidence=_ZONE_DIST_CONFIDENCE,
        strain=_compute_strain(None, intensity_ratio),
        intensity_band_summary={},
        label_source="zone_distribution",
    )


@dataclass(frozen=True)
class WorkPortionIntensity:
    """The classifier's own view of the main set — see :func:`work_portion_intensity_ratio`."""

    ratio: float  # mean observed intensity over the work portion / the upper anchor
    basis: str  # e.g. "avg_power/ftp", "avg_speed/threshold_speed", "avg_hr/lthr_run"
    samples: int  # observed samples the mean was taken over


_METRIC_BASIS = {"power": "avg_power", "speed": "avg_speed", "heart_rate": "avg_hr"}


def work_portion_intensity_ratio(
    stream: list[float] | list[int],
    *,
    observed: list[bool],
    bout_result: BoutDetectorResult,
    thresholds: ResolvedThresholds,
) -> WorkPortionIntensity | None:
    """Mean intensity of the work portion — warm-up and cool-down stripped — over the upper anchor.

    This is NOT ``intensity_ratio``. The stored ``intensity_ratio`` is one
    whole-session figure per sport (bike NP/FTP, run speed/threshold speed, avg
    HR/LTHR without those) and is what ``expected_session_rpe`` and the
    ``above_threshold_avg`` strain flag read. This figure is the bout detector's
    view of the main set: the plain mean of the observed samples between
    ``bout_result.warmup_seconds`` and the cool-down, on the metric the bouts were
    detected on, divided by that metric's upper anchor. ``observed`` masks
    pause-fill and missing-sensor samples out of the mean (a pause is not
    zero-intensity work); a genuine 0 W coast stays in. It travels in the
    ``session_intent`` payload beside its basis and sample count, never in a column.
    """
    start, end = bout_result.work_window(len(stream))
    values = [value for value, seen in zip(stream[start:end], observed[start:end]) if seen]
    if not values or thresholds.upper_boundary <= 0:
        return None
    return WorkPortionIntensity(
        ratio=round(sum(values) / len(values) / thresholds.upper_boundary, 3),
        basis=f"{_METRIC_BASIS[thresholds.metric]}/{thresholds.upper_source}",
        samples=len(values),
    )
