"""Garmin activity transformer — computes real metrics from FIT data streams."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timezone
from itertools import accumulate, groupby

from pydantic import BaseModel, ConfigDict, SkipValidation

from traen.clock_text import pace_per_km
from traen.db.models import ActivityResult
from traen.enums import HrLoadModel, LoadBasis, SportType
from traen.intensity_domains import DOMAIN_TABLE, SCHEMA_FOR_STREAM
from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS
from traen.schemas.strap_hr import StrapHr
from traen.schemas.streams import StreamPayload
from traen.swim_load import swim_clock_seconds, swim_load
from traen.transformers.base import (
    LENGTH_IDLE_SPLIT_TYPE,
    LENGTH_SPLIT_TYPE,
    BaseTransformer,
    SplitResult,
    TransformerResult,
)
from traen.transformers.bout_detector import (
    BoutDetectorResult,
    Output,
    WatchStep,
    bouts_from_typed_laps,
    detect_bouts,
)
from traen.transformers.domain_classifier import (
    DECOUPLING_BASIS_POWER_HR,
    DECOUPLING_BASIS_SPEED_HR,
    DECOUPLING_MIN_PAIRS_PER_HALF,
    RATIO_BASIS_AVG_POWER,
    RATIO_BASIS_HR,
    RATIO_BASIS_NP,
    RATIO_BASIS_SPEED,
    classify_session,
    classify_summary_average,
    work_portion_intensity_ratio,
)
from traen.transformers.fit_parser import FitData, FitRecord, classify_hr_source, watch_steps
from traen.transformers.histogram import compute_intensity_histogram
from traen.transformers.interval_analytics import compute_interval_analytics
from traen.transformers.interval_detector import classify_splits
from traen.transformers.peak_calculator import (
    PACE_DISTANCES,
    POWER_WINDOWS,
    PeakWindow,
    compute_peak_paces,
    compute_peak_powers,
)
from traen.transformers.rep_finder import level_speed
from traen.transformers.session_parts import PART_SPORTS, label_laps, parts_from_pressed_laps, session_parts
from traen.transformers.stream_builder import build_stream_payload
from traen.transformers.swim_report import recorded_swum_seconds, summary_pace_reading
from traen.transformers.threshold_resolver import (
    IntensityMetric,
    ResolvedThresholds,
    hr_thresholds,
    resolve_thresholds,
)
from traen.transformers.title_generator import generate_title
from traen.transformers.zones import (
    compute_split_zone_distribution,
    value_to_zone,
    zone_fields,
    zone_set_for,
)
from traen.transformers.zones import (
    compute_zone_distribution as _compute_zone_distribution,
)
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR, curve_load, tss
from traen.zone_defaults import BIKE_HR_DEFAULTS, BIKE_POWER_DEFAULTS, RUN_HR_DEFAULTS

# Garmin activity type (the listing's ``activityType.typeKey``) → our SportType. The
# display-name spellings (``gravel_unpaved_cycling``, ``virtual_running``) sit beside the
# keys Garmin's listing actually sends (``gravel_cycling``, ``virtual_run``), which the
# map lacked until BH-39.
GARMIN_TYPE_MAP = {
    # Running
    "running": SportType.RUN,
    "trail_running": SportType.RUN,
    "treadmill_running": SportType.RUN,
    "track_running": SportType.RUN,
    "street_running": SportType.RUN,
    "indoor_running": SportType.RUN,
    "virtual_run": SportType.RUN,
    "virtual_running": SportType.RUN,
    "ultra_run": SportType.RUN,
    "ultra_running": SportType.RUN,
    "obstacle_run": SportType.RUN,
    # Cycling
    "cycling": SportType.BIKE,
    "indoor_cycling": SportType.BIKE,
    "virtual_ride": SportType.BIKE,
    "virtual_cycling": SportType.BIKE,
    "road_biking": SportType.BIKE,
    "road_cycling": SportType.BIKE,
    "mountain_biking": SportType.BIKE,
    "gravel_cycling": SportType.BIKE,
    "gravel_unpaved_cycling": SportType.BIKE,
    "cyclocross": SportType.BIKE,
    "track_cycling": SportType.BIKE,
    "recumbent_cycling": SportType.BIKE,
    "downhill_biking": SportType.BIKE,
    "bmx": SportType.BIKE,
    # Swimming
    "lap_swimming": SportType.SWIM,
    "open_water_swimming": SportType.SWIM,
    "swimming": SportType.SWIM,
    # Strength
    "strength_training": SportType.STRENGTH,
}

#: Garmin's parent type ids (``activityType.parentTypeId``) of the three endurance
#: sports: a child key the map does not hold (a profile Garmin adds later) takes its
#: parent's sport rather than ``other``'s 15 TSS/h, and is flagged ``unmapped_type_key``.
#: 17, the catalogue's root, says nothing about a sport.
GARMIN_PARENT_TYPE_SPORT: dict[int, SportType] = {1: SportType.RUN, 2: SportType.BIKE, 26: SportType.SWIM}

#: Keys that are ``other`` by decision, not for want of a mapping, so they take no
#: parent fallback and carry no anomaly: the other-sport keys the read-only census found,
#: hiking, the indoor and studio keys ``NOT_OUTDOOR_TYPE_KEYS`` names, the cycling children
#: whose numbers are not a rider's legs on the rider's anchors — the e-bikes (a motor's
#: assist; they stay ``other`` until the owner decides) and hand cycling (arm power and HR
#: against a leg FTP and LTHR) — and ``multi_sport``, which the multisport guard names
#: instead (``MULTISPORT_TYPE_KEY``).
GARMIN_OTHER_TYPE_KEYS: frozenset[str] = frozenset(
    {
        "other", "walking", "hiking", "yoga", "pilates", "breathwork", "mobility", "assistance",
        "stop_watch", "fitness_equipment", "elliptical", "stair_climbing", "rowing_v2", "bouldering",
        "resort_skiing", "e_bike_fitness", "e_bike_mountain", "hand_cycling", "indoor_hand_cycling",
        "multi_sport",
    }
) | (NOT_OUTDOOR_TYPE_KEYS - GARMIN_TYPE_MAP.keys())

#: The type key of a multisport parent (a brick, a triathlon). A FIT with more than one
#: ``session``, a listing row with a ``parentId`` (a leg) or this key carries the
#: ``multisport_fit`` anomaly: the file would be transformed whole against one leg's
#: summary, every leg's records on that leg, and there is no leg cut yet (BH-40 is
#: deferred: the archive holds no multisport activity to design it against).
MULTISPORT_TYPE_KEY = "multi_sport"

#: The type keys whose summary cadence is a step cadence although the sport is ``other``.
STEP_CADENCE_TYPE_KEYS: frozenset[str] = frozenset({"walking", "hiking"})


def sport_of_type(activity_type: dict) -> tuple[SportType, bool]:
    """``(sport, unmapped)`` for a listing's ``activityType``.

    A key the map holds takes its sport, and a key decided as other
    (``GARMIN_OTHER_TYPE_KEYS``) is ``other``. Any other key takes the sport of its Garmin
    parent (``GARMIN_PARENT_TYPE_SPORT``), else ``other``, and is ``unmapped`` either way,
    so a key traen has never seen surfaces as the ``unmapped_type_key`` anomaly instead of
    scoring silently (BH-39).
    """
    type_key = activity_type.get("typeKey", "other")
    if type_key in GARMIN_TYPE_MAP:
        return GARMIN_TYPE_MAP[type_key], False
    if type_key in GARMIN_OTHER_TYPE_KEYS:
        return SportType.OTHER, False
    parent = activity_type.get("parentTypeId")
    if isinstance(parent, bool) or not isinstance(parent, int):
        parent = None
    return GARMIN_PARENT_TYPE_SPORT.get(parent, SportType.OTHER), True


#: The Garmin type keys a run is recorded as a TRAIL run under. D3 scores a trail run
#: by grade-adjusted pace like every other run (its load is inaccurate on any
#: instrument, and the owner accepted that); what the type changes is how the gap
#: between its pace and HR loads is read (``load_basis.run_load_gap``): expected on a
#: trail, not a fitness or fatigue signal.
TRAIL_RUN_TYPE_KEYS: frozenset[str] = frozenset({"trail_running"})


def is_trail_run(raw_data: dict | None) -> bool:
    """Whether a Garmin raw payload records a trail run (its ``activityType.typeKey``)."""
    activity_type = (raw_data or {}).get("activityType") or {}
    return activity_type.get("typeKey") in TRAIL_RUN_TYPE_KEYS


# The HR load: Banister's TRIMP, normalised to one hour at LTHR = 100 (W3f, D6).
#: Banister's per-second weighting ``a·x·e^(b·x)`` per model, as ``(a, b)``: men 0.64 and
#: 1.92, women 0.86 and 1.67 (Morton, Fitz-Clarke & Banister 1990; Banister 1991). The
#: LTHR variant has always used the men's pair. ``a`` cancels in the normalisation; it
#: is kept so the weighting reads as published.
TRIMP_WEIGHTING: dict[HrLoadModel, tuple[float, float]] = {
    HrLoadModel.TRIMP_HRMAX_MEN: (0.64, 1.92),
    HrLoadModel.TRIMP_HRMAX_WOMEN: (0.86, 1.67),
    HrLoadModel.TRIMP_LTHR: (0.64, 1.92),
}
#: The reserve fraction's ceiling: 1.0 on an HRmax reserve (HR above the observed
#: HRmax is capped at it), 1.5 on today's LTHR reserve, where supra-threshold HR runs
#: past 1.0 by design.
_TRIMP_X_CAP: dict[HrLoadModel, float] = {
    HrLoadModel.TRIMP_HRMAX_MEN: 1.0,
    HrLoadModel.TRIMP_HRMAX_WOMEN: 1.0,
    HrLoadModel.TRIMP_LTHR: 1.5,
}
#: The models that ARE the published convention (an observed HRmax tops the reserve), as
#: against today's LTHR variant. One definition; the retransform dry run reads it too.
PUBLISHED_HR_MODELS = frozenset({HrLoadModel.TRIMP_HRMAX_MEN, HrLoadModel.TRIMP_HRMAX_WOMEN})
#: The recorded values (``athletes.sex``: ``Female`` / ``Male`` from ``traen athlete
#: set-sex``, or the season plan's ``AthleteProfile.sex`` as the D2 migration copied it, any
#: case) that select the women's weighting; anything else takes the men's.
_WOMEN_PROFILE_VALUES = frozenset({"female", "f", "woman"})
#: The least share of a session's timer seconds (every second but the pause-fill, a recording
#: hole's included, or the summary's ``duration`` where that is longer: :func:`hr_coverage`, E-S177) that
#: must carry a heart-rate reading for the stream TRIMP to score it (BH-126). The TRIMP sums the
#: observed seconds and scales them to the timer (BH-02), so the seconds nobody read are assumed
#: to look like the ones read. Below this share the HR load is
#: None, so the load ladder's next rung scores the session: power, a run's pace, else the duration
#: fallback, named as such. The value comes from a dropout simulation (BH-126; the rule is in
#: ``wiki/data-pipeline.md``, "Load"): ten
#: session shapes, from a steady run to intervals, a 5 h run with cardiac drift and a race, masked
#: as straps fail (one lost stretch anywhere, one where the effort is hardest, several, scattered
#: gaps, the first minutes on dry electrodes). At 80 % every pattern placed at random keeps the
#: scaled load within 10 % of the whole session's in 95 draws of 100, and a lost warm-up within
#: 13 % (it reads high); at 70 % one lost stretch reaches 15 %, at 50 % 25 % or more. 10 % is the
#: pace instrument's own error, which ``load_basis.RUN_LOAD_GAP_BAND`` is wider than, so a strap's
#: share alone cannot carry a run's internal-external reading across the band.
MIN_HR_COVERAGE = 0.8
RESTING_HR_FALLBACK_RATIO = 0.5  # estimate resting HR as 50% of LTHR when unknown

# Smart recording writes a sample only when something changes; the gap-fill
# interpolates the seconds between (`FitRecord.is_interpolated`), which
# flattens the short-window peaks the stream is scanned for. Above this share
# of interpolated active seconds the stream's summary peaks are lower bounds
# and Garmin's own `maxAvgPower_N` may stand in for them (audit 2.15). A 1 Hz
# recording with a few dropped seconds stays far below it.
MATERIAL_INTERPOLATION_FRACTION = 0.10


def _sport_to_resolver_key(sport_type: SportType) -> str:
    if sport_type == SportType.BIKE:
        return "bike"
    elif sport_type == SportType.RUN:
        return "run"
    elif sport_type == SportType.SWIM:
        return "swim"
    return "other"


def _band_zones(zone_sets: list | None, sport: str, metric: str) -> list | None:
    """The athlete's zone set for the band reader's ``(sport, metric)`` — the served
    zone system the one intensity table reads (session stimulus W4a) — or None for
    the sport's defaults.

    The sport's own set (``zones.zone_set_for``), used only when the table knows its zone names.
    """
    key = SCHEMA_FOR_STREAM.get((sport, metric))
    zone_set = zone_set_for(zone_sets, *key) if key is not None else None
    if zone_set is None:
        return None
    names = [zone_fields(zone)[0] for zone in zone_set.zones]
    if names and all(name in DOMAIN_TABLE[key] for name in names):
        return list(zone_set.zones)
    return None


def _sport_hr_max(sport_type: SportType, athlete_metrics: dict) -> float | int | None:
    """The directly observed HRmax that belongs to this activity's sport — the threshold
    pipeline's HR-max anchor (``max_hr_bike`` / ``max_hr_run``), never another sport's."""
    if sport_type == SportType.BIKE:
        return athlete_metrics.get("max_hr_bike")
    if sport_type == SportType.RUN:
        return athlete_metrics.get("max_hr_run")
    return None


def _sport_lthr(sport_type: SportType, athlete_metrics: dict) -> float | int | None:
    """Return only the LTHR that belongs to this activity's sport."""
    if sport_type == SportType.BIKE:
        return athlete_metrics.get("lthr_bike") or athlete_metrics.get("lthr")
    if sport_type == SportType.RUN:
        return athlete_metrics.get("lthr_run") or athlete_metrics.get("lthr")
    return None


def _peak_value(peak: PeakWindow | None) -> float | None:
    """The value half of a peak window, for the summary columns that hold only that."""
    return None if peak is None else peak.value


def _duration_seconds(normalized: dict) -> float:
    value = normalized.get("duration_seconds")
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return max(0.0, float(normalized.get("duration_minutes", 0)) * 60)


def _apply_duration_fallback(result: dict, normalized: dict, sport_type: SportType) -> None:
    """The flat per-hour constant, only when no load branch produced a score —
    and named as such: ``load_basis = DURATION`` is what lets a reader weigh
    that share of a window's load. Never a swim's: its flat rate is its rule
    (:func:`_apply_swim_load`), on another clock."""
    if result.get("load_score") is not None:
        return
    duration_h = _duration_seconds(normalized) / 3600
    tss_per_hour = DURATION_FALLBACK_TSS_PER_HOUR.get(sport_type)
    if duration_h > 0 and tss_per_hour is not None:
        result["load_score"] = round(duration_h * tss_per_hour, 1)
        result["load_basis"] = LoadBasis.DURATION


def _run_pace_speed(normalized: dict, avg_speed: float | None) -> float | None:
    """The speed the pace-based run load reads: Garmin's grade-adjusted average
    (``avgGradeAdjustedSpeed``, present on a few percent of runs) when the
    summary carries one, else the plain average. A hilly run at threshold
    effort reads far below threshold on raw speed; the grade-adjusted figure is
    the one rTSS is defined on (audit §2.15). ``load_basis`` stays ``PACE`` —
    the input is still a speed over a threshold speed; `activity_detail` says
    when the grade-adjusted one was used (the column is stored beside it)."""
    gas = normalized.get("avg_grade_adjusted_speed_ms")
    if isinstance(gas, (int, float)) and not isinstance(gas, bool) and gas > 0:
        return float(gas)
    return avg_speed


def _run_pace_load(normalized: dict, avg_speed: float | None, threshold_speed: float | None) -> float | None:
    """rTSS-style run load ``hours × (speed / threshold speed)² × 100``, or None
    without a threshold speed or a speed to compare with it."""
    speed = _run_pace_speed(normalized, avg_speed)
    if not (threshold_speed and threshold_speed > 0 and speed and speed > 0):
        return None
    ir = speed / threshold_speed
    return round(tss(_duration_seconds(normalized) / 3600, ir), 1)


def _apply_run_load(result: dict, pace_load: float | None, hr_load: float | None) -> None:
    """A run's load, pace-first (session stimulus W3b, decision D3).

    Grade-adjusted pace scores the run when a threshold pace and a speed exist
    (rTSS), else the HR-based figure, else nothing, and the caller's flat fallback
    stands. The HR-based figure is kept in ``hr_load_score`` either way: beside a
    pace load it is the session's internal load, and ``load_basis.run_load_gap``
    reads the two against each other rather than averaging them. TrainingPeaks' order is
    power, then pace, then HR; traen's run ladder has no power rung (running power never
    scores a run's load), so it is pace, then HR, then the flat duration rate. It makes the executed run the
    instrument the planned run is forecast on, so ``plan_compare`` and the CTL
    projection compare external load with external load. Trail runs take the same
    ladder.
    """
    result["hr_load_score"] = hr_load
    if pace_load is not None:
        result["load_score"] = pace_load
        result["load_basis"] = LoadBasis.PACE
    elif hr_load is not None:
        result["load_score"] = hr_load
        result["load_basis"] = LoadBasis.HR


def _apply_swim_load(result: dict, normalized: dict) -> None:
    """A recorded swim's load, the one function both transform paths call: the flat rate
    (``traen/swim_load.py``; WORKLOG D146, E-S107) on the longer of Garmin's elapsed and
    timer seconds, unrounded, named ``DURATION``. No pause is capped; an elapsed time past
    ``SWIM_CLOCK_SANITY_SECONDS`` is no swim's clock, and the timer stands.

    Elapsed, because the owner counts a swim's pauses and wall rests as the session; never
    ``movingDuration``. Distance, pace, CSS and heart rate are not read. Only the load takes
    the elapsed time: ``duration_minutes`` and every other figure stay the timer's, and a pool swim's
    pace is over its swum clock (:func:`_swum_seconds`, E-S175).
    Elapsed absent, the timer stands; neither, and there is no load.
    """
    seconds = swim_clock_seconds(_duration_seconds(normalized), normalized.get("elapsed_seconds"))
    if seconds > 0:
        result["load_score"] = swim_load(seconds)
        result["load_basis"] = LoadBasis.DURATION


#: The fastest mean speed a recorded swim of :data:`SWIM_SPEED_BOUND_MIN_M` or more may show before
#: it is a recording error, in m/s (E-S176): above every 400 m and 1500 m freestyle world record,
#: long and short course (the nearest is the 400 m short course, 1.88 m/s), so a watch with the
#: wrong pool length set or a distance from nowhere reads as what it is.
SWIM_MAX_SPEED_MS = 1.90

#: The shortest swim :data:`SWIM_MAX_SPEED_MS` reads (E-S176): under 400 m the 200 m records
#: (1.96 and 2.03 m/s) are faster than the bound, so a short swim is never called too fast.
SWIM_SPEED_BOUND_MIN_M = 400.0


def _swim_speed_impossible(distance_m: float, swum_seconds: float) -> bool:
    """Whether a recorded swim of at least :data:`SWIM_SPEED_BOUND_MIN_M` covered ``distance_m``
    faster than :data:`SWIM_MAX_SPEED_MS` over ``swum_seconds``, the clock its pace reads."""
    if distance_m < SWIM_SPEED_BOUND_MIN_M or swum_seconds <= 0:
        return False
    return distance_m / swum_seconds > SWIM_MAX_SPEED_MS


#: The Garmin type key of a pool swim: the one whose moving time is the time between the walls,
#: checked against its FIT lengths (E-S175). An open-water swim's moving time comes from GPS speed,
#: which drops on every stroke, and is unchecked, so it and any other swim keep the timer.
POOL_SWIM_TYPE_KEY = "lap_swimming"


def _swum_seconds(type_key: str, timer_s: float, moving_s: float | None) -> float:
    """The clock a recorded swim's pace and speed bound read: a pool swim's swum clock
    (``swim_report.recorded_swum_seconds``), any other swim's timer (:data:`POOL_SWIM_TYPE_KEY`)."""
    return recorded_swum_seconds(timer_s, moving_s) if type_key == POOL_SWIM_TYPE_KEY else timer_s


def _swim_too_fast(normalized: dict) -> bool:
    """Whether a recorded swim covered its distance faster than any swimmer can over its swum clock
    (``swum_seconds``, the clock its pace reads; never the elapsed time): the bound is
    :func:`_swim_speed_impossible`. ``flag`` names it ``unrealistic_speed``, one of the anomalies
    that keep a recording out of the thresholds."""
    distance_m = normalized.get("distance_m")
    if distance_m is None and normalized.get("distance_km"):
        distance_m = float(normalized["distance_km"]) * 1000.0
    swum_s = normalized.get("swum_seconds")
    return bool(distance_m and swum_s) and _swim_speed_impossible(distance_m, swum_s)


def _load_unmeasured(sport_type: SportType, load_basis: LoadBasis | None) -> bool:
    """Whether a session's load measures no intensity: a run's, ride's or other sport's that is the
    duration fallback or none at all (E-S156). The fallback is a rate times the clock, so a label
    that read it would rest on duration alone. A swim's flat load is its rule, not a gap: its gate
    reads its pace (:func:`_volume_gate_reading`)."""
    return sport_type != SportType.SWIM and load_basis in (LoadBasis.DURATION, None)


def _volume_gate_reading(
    sport_type: SportType,
    load_score: float | None,
    load_basis: LoadBasis | None,
    normalized: dict,
    athlete_metrics: dict,
) -> float | None:
    """What both transform paths hand the volume gate as ``load_score``: the session's load when it
    is measured, else None (:func:`_load_unmeasured`, E-S156), which the gate skips, as for a swim
    without a CSS. A swim's load is its clock times one rate and says nothing about intensity, so
    the gate reads its pace instead (``swim_report.summary_pace_reading``), against the CSS of its
    day, and nothing without a CSS or a distance.
    """
    if sport_type != SportType.SWIM:
        return None if _load_unmeasured(sport_type, load_basis) else load_score
    distance_m = normalized.get("distance_m")
    if distance_m is None and normalized.get("distance_km"):
        distance_m = float(normalized["distance_km"]) * 1000.0
    return summary_pace_reading(
        distance_m=distance_m,
        timer_s=_duration_seconds(normalized),
        css_speed=athlete_metrics.get("css"),
        moving_s=_num(normalized, "moving_duration_s"),
    )


def hr_load_model(
    *, lthr: float, resting_hr: float, hr_max: float | None, sex: str | None = None
) -> HrLoadModel:
    """The HR load model for one activity (session stimulus W3f, decision D6).

    The published convention (GoldenCheetah's TRIMP(100), Elevate's and intervals.icu's
    HRSS) when the sport has a directly observed HRmax above its LTHR — weighted for
    women when the athlete's recorded sex says ``Female``, else Banister's original (men's)
    weighting, named ``TRIMP_HRMAX_MEN``: a male athlete, or one with no stored sex.
    Without one, today's variant, named ``TRIMP_LTHR``: an HRmax at or below LTHR cannot
    top the reserve LTHR sits inside.

    ``sex`` is the recorded value (``athletes.sex``), handed here by exactly two callers: the
    transform (read by ``sync._get_athlete_metrics``) and the forecast's HR rung (read
    by ``zones_view.anchor_snapshot``), so a planned HR-only bout is forecast on the
    weighting it will be scored on. The comparison below is the only one made on it
    anywhere: a load formula's input, never a trigger for questions, domains or
    inferences (gap 14's scope amendment of 2026-10-02, extended to the forecast the
    same day; the harness's ``life-stage-boundary`` guard).
    """
    if hr_max is not None and hr_max > lthr > resting_hr:
        women = str(sex or "").strip().lower() in _WOMEN_PROFILE_VALUES
        return HrLoadModel.TRIMP_HRMAX_WOMEN if women else HrLoadModel.TRIMP_HRMAX_MEN
    return HrLoadModel.TRIMP_LTHR


def _trimp_weight(hr: float, resting_hr: float, reserve_top: float, model: HrLoadModel) -> float:
    """Banister's per-second weight ``a·x·e^(b·x)``, ``x`` the reserve fraction to
    ``reserve_top`` (the observed HRmax, or LTHR on the variant), clamped to the model's cap."""
    a, b = TRIMP_WEIGHTING[model]
    x = max(0.0, min((hr - resting_hr) / (reserve_top - resting_hr), _TRIMP_X_CAP[model]))
    return a * x * math.exp(b * x)


def _trimp_scale(
    lthr: float, resting_hr: float, model: HrLoadModel, hr_max: float | None
) -> tuple[float, float] | None:
    """``(reserve top, weight of one second at LTHR)`` — the normaliser that makes one
    hour at LTHR score 100 — or None when LTHR does not sit above resting HR."""
    if lthr - resting_hr <= 0:
        return None
    top = float(hr_max) if model in PUBLISHED_HR_MODELS and hr_max is not None else float(lthr)
    return top, _trimp_weight(lthr, resting_hr, top, model)


def _observed_hr(record: "FitRecord") -> int | None:
    """A record's heart rate when it is a reading: None for a missing sample and for 0 bpm,
    which no heart beats at. Zwift without a strap writes ``heart_rate = 0`` on every
    record (the census shape); the parser maps it to None (WP1), and this holds the
    transform to the same rule for any FitData it is handed."""
    hr = record.hr
    return hr if hr is not None and hr > 0 else None


def active_hr_stream(records: Sequence["FitRecord"]) -> list[int | None]:
    """One heart rate per timer second (every record but the pause-fill), None where nothing was
    read: the stream TRIMP's input (BH-02) and the stream its coverage is a share of (BH-126)."""
    return [_observed_hr(r) for r in records if not r.is_pause]


def hr_coverage(hr_stream: Sequence[int | None], summary_timer_s: float | None = None) -> float | None:
    """The share of a session's timer seconds that carry a heart-rate reading (None or 0 bpm is
    none), or None for a stream with no second. ``MIN_HR_COVERAGE`` reads it.

    The timer is the longer of the stream's own (its non-pause seconds) and the summary's
    ``duration`` when one is handed in (E-S177): a summary edited longer than its FIT states a
    session the stream covers only part of, and the HR load must not scale that part up to stand
    for it. Timer against timer, never the elapsed time, which holds the pauses (E-S105). A summary
    shorter than its FIT changes nothing."""
    if not hr_stream:
        return None
    return sum(1 for hr in hr_stream if hr is not None and hr > 0) / session_timer_s(hr_stream, summary_timer_s)


def session_timer_s(hr_stream: Sequence[int | None], summary_timer_s: float | None = None) -> float:
    """The session's timer seconds the HR coverage and the HR load's scaling both read (E-S177): the
    longer of the stream's own (one sample per non-pause second) and the summary's ``duration``."""
    return max(float(len(hr_stream)), float(summary_timer_s or 0.0))


def _compute_hr_load_score(
    hr_stream: list[int | None],
    lthr: int,
    resting_hr: int,
    *,
    model: HrLoadModel = HrLoadModel.TRIMP_LTHR,
    hr_max: float | None = None,
    summary_timer_s: float | None = None,
) -> float | None:
    """HR-based load from one HR sample per active second: Banister's TRIMP under
    ``model`` (``hr_load_model`` picks it), normalised so one hour at LTHR = 100 — the
    scale of power-based load. Not TrainingPeaks' hrTSS, which is a lookup of time in
    LTHR zones.

    A second without a reading (None or 0: a strap dropout, lost skin contact) is unknown,
    not rest. The per-second weight is summed over the observed seconds and scaled by the
    session's timer seconds over observed seconds, so a dropout costs the load nothing, as on
    the summary path, which holds Garmin's average for the whole clock. Counting a dropout as
    0 bpm took its share of the load away (BH-02). The session's timer is the clock the
    coverage reads (:func:`session_timer_s`: the longer of the stream's and the summary's
    ``duration``, ``summary_timer_s``; E-S177), so a summary longer than its FIT is scored over
    the whole session it states, as BH-126's bound assumes. None when the observed seconds are
    fewer than ``MIN_HR_COVERAGE`` of that timer, since the scaling would then rest on a few
    readings standing in for the rest (BH-126), or when LTHR does not sit above resting HR,
    so the caller's next load rung runs.
    """
    scale = _trimp_scale(lthr, resting_hr, model, hr_max)
    coverage = hr_coverage(hr_stream, summary_timer_s)
    if scale is None or not coverage or coverage < MIN_HR_COVERAGE:
        return None
    observed = [hr for hr in hr_stream if hr is not None and hr > 0]
    top, at_lthr = scale
    timer_s = session_timer_s(hr_stream, summary_timer_s)
    total = sum(_trimp_weight(hr, resting_hr, top, model) for hr in observed) * timer_s / len(observed)
    return round(total / (at_lthr * 3600) * 100, 1)


def summary_hr_load_score(
    avg_hr: float,
    lthr: float,
    resting_hr: float,
    duration_s: float,
    *,
    model: HrLoadModel = HrLoadModel.TRIMP_LTHR,
    hr_max: float | None = None,
) -> float | None:
    """The summary path's HR load: the average HR held for the whole clock (one
    weight, not a per-second sum), on the same model and scale as
    ``_compute_hr_load_score``. None when LTHR does not sit above resting HR."""
    scale = _trimp_scale(lthr, resting_hr, model, hr_max)
    if scale is None:
        return None
    top, at_lthr = scale
    return round(_trimp_weight(avg_hr, resting_hr, top, model) * duration_s / (at_lthr * 3600) * 100, 1)


def _name_hr_model(result: dict, model: HrLoadModel | None) -> None:
    """Name the HR model on a result that carries an HR figure — a run's
    ``hr_load_score``, or a ride's load on the ``hr`` basis — and on no other."""
    if result.get("hr_load_score") is not None or result.get("load_basis") == LoadBasis.HR:
        result["hr_load_model"] = model


def _hr_to_zone(hr: int, lthr: int, hr_zones: list[dict] | None = None) -> str:
    """Map HR to zone, falling back to Friel bike HR defaults if no zones provided."""
    zones = hr_zones or BIKE_HR_DEFAULTS
    return value_to_zone(hr, lthr, zones)


def _compute_weighted_power(power_stream: list[int]) -> int | None:
    """Compute Weighted Power (NP equivalent) from second-by-second power data.

    Algorithm: 30s rolling average → raise to 4th power → mean → 4th root.
    The stream is the power READINGS in timer order: a recorded 0 W (coasting) is in
    it, a second the meter gave no reading on is not, as pause-fill never was. A
    zero written for a missing reading would pull every window across a dropout or a
    hole toward 0 W and the whole NP down by its share. Legitimate sprint power is
    never FTP-clamped.
    """
    if len(power_stream) < 30:
        return None

    # 30-second rolling average
    window = 30
    rolling = []
    running_sum = sum(power_stream[:window])
    rolling.append(running_sum / window)
    for i in range(window, len(power_stream)):
        running_sum += power_stream[i] - power_stream[i - window]
        rolling.append(running_sum / window)

    # 4th power average, then 4th root
    fourth_powers = [p**4 for p in rolling]
    mean_fourth = sum(fourth_powers) / len(fourth_powers)
    return round(mean_fourth**0.25)


#: A stretch of timer seconds without a power reading longer than this breaks the series
#: the peak windows scan (`_peak_powers`). WP1's missing hole is longer by construction
#: (its parser interpolates a gap up to 60 s and leaves a longer one unread), and so is a
#: meter that died for minutes.
PEAK_SERIES_BREAK_S = 60


def _peak_series(power: list[int | None]) -> list[tuple[int, list[int]]]:
    """The stretches of ``power`` (one value per timer second, None = no reading) the
    peak windows scan, each as ``(offset in active seconds, its values)``: cut at every
    run of more than ``PEAK_SERIES_BREAK_S`` seconds without a reading, which belongs to
    no stretch; a shorter run stays in place as 0 W."""
    stretches: list[tuple[int, list[int]]] = []
    begin, i, n = 0, 0, len(power)
    while i < n:
        if power[i] is not None:
            i += 1
            continue
        gap_end = i
        while gap_end < n and power[gap_end] is None:
            gap_end += 1
        if gap_end - i > PEAK_SERIES_BREAK_S:
            if i > begin:
                stretches.append((begin, [0 if p is None else p for p in power[begin:i]]))
            begin = gap_end
        i = gap_end
    if n > begin:
        stretches.append((begin, [0 if p is None else p for p in power[begin:n]]))
    return stretches


#: The longest pause in a recording beside which Garmin's own peak power may stand in
#: (``_peak_power_columns``). How Garmin times its windows over a pause is unstated; across one this
#: short (a double press, the file's rounding) it moves a five-minute mean by under 2 %. An engineering bound.
SUMMARY_PEAK_PAUSE_S = 5


def _longest_pause_s(records: list[FitRecord]) -> int:
    return max((sum(1 for _ in run) for paused, run in groupby(records, key=lambda r: r.is_pause) if paused), default=0)


def _peak_powers(power: list[int | None]) -> dict[str, PeakWindow | None]:
    """The best rolling power per window (``compute_peak_powers``) over ``power``, one
    value per second of the clock, 0 W through a pause, None where the meter gave no reading.

    A window is positional and never joins two efforts across a gap: removing missing
    values would turn non-contiguous samples into fake continuous peaks. A gap up to
    ``PEAK_SERIES_BREAK_S`` stays in place as 0 W, as before. A longer one (WP1's missing
    hole, a dead meter) breaks the series, and no window spans it: read as 0 W, a 13 min
    hole pulled every window across it toward zero and stored a 60 min "best" a fifth
    of which was the hole. ``start_index`` counts seconds of ``power``, and of tied windows
    the earliest wins, as within one scan.
    """
    best: dict[str, PeakWindow | None] = dict.fromkeys(POWER_WINDOWS)
    for offset, stretch in _peak_series(power):
        for key, peak in compute_peak_powers(stretch).items():
            current = best[key]
            if peak is not None and (current is None or peak.value > current.value):
                best[key] = PeakWindow(value=peak.value, start_index=offset + peak.start_index)
    return best


def _whole_session_intensity_ratio(
    sport_type: SportType,
    *,
    output: float | None,
    output_basis: str,
    output_threshold: float | None,
    avg_hr: float | None,
    lthr: float | int | None,
) -> tuple[float | None, str | None]:
    """``(ratio, basis)``: ONE whole-session intensity ratio per sport — the ``intensity_ratio``
    column — and what it is, ``session_intent.intensity_ratio_basis`` (``RATIO_BASIS_*``).

    Output over its threshold when both exist, on ``output_basis`` — bike: NP / FTP (the
    stream path computes NP itself when Garmin sent none; only the summary-only path falls
    back to average power, ``avg_power/ftp``), run: average speed / threshold speed — else
    average HR / the sport's LTHR, else ``(None, None)``. Swims get none: the per-second
    swim speed stream is the least trustworthy signal this app ingests. Always
    the WHOLE session, warm-up and cool-down included; the work-portion figure
    the classifier sees lives in ``session_intent.work_intensity_ratio`` with its
    basis. ``expected_session_rpe`` (only on an NP ratio, E-S161, E-S168) and the
    ``above_threshold_avg`` strain flag read this column and are calibrated to a
    whole-session ratio.
    """
    if output and output_threshold and output_threshold > 0:
        return round(output / output_threshold, 3), output_basis
    if avg_hr and lthr and lthr > 0:
        return round(avg_hr / lthr, 3), RATIO_BASIS_HR[sport_type.value]
    return None, None


# Aerobic decoupling — the `hr_pace_decoupling` column (audit 2.10). The drift
# between the first and second half of ONE continuous work portion, Friel's
# (EF1 − EF2) / EF1 × 100 with EF = output / HR per half on both sports (E-S160);
# positive = output per heartbeat fell. The sport's basis is written into
# `session_intent.decoupling_basis` beside the figure (`analytics.efficiency`
# reads it back, `decoupling_pct` the figure):
#   run   speed_hr — EF = speed / HR (Friel's Pa:HR). Until item 29b a run stored the
#         cost ratio (HR/speed)_h2 / (HR/speed)_h1 − 1 = EF1/EF2 − 1, which reads
#         5.26 at Friel's 5.00; that row's basis is "hr_speed" or none, and
#         `efficiency.decoupling_pct` converts it exactly. Raw speed, not grade-adjusted:
#         no per-second GAP exists and the altitude channel is forbidden as a
#         gradient source (analytics/validity/grade.py), so `grade_context` travels
#         beside it.
#   bike  power_hr — EF = power / HR (Pw:Hr; Friel; Allen & Coggan). Needs a power
#         stream: HR against road speed is meaningless outdoors (the archive held
#         -100 … +290 % on rides).
# Two departures from Friel, who takes NGS / HR on a run and NP / HR on a ride: the
# run reads raw speed (no grade-adjusted speed per second, above), and the ride
# reads mean power over its HR-paired samples per half, not NP.
#   swim, strength, other — None: swim HR is unreliable in water and there is
#         no continuous output to hold HR against.
# None when the detector read structure (intervals make the figure a function
# of the workout, not of drift, E-S117), or a session neither steady nor regular
# (`bout_detector`'s `stochastic`), or had no output to read (`unread`), when
# either half holds fewer valid pairs than `DECOUPLING_MIN_PAIRS_PER_HALF` (`domain_classifier`,
# where the floor is argued), and on every session without a threshold on file for the sport (FTP
# or bike LTHR; threshold speed or run LTHR): the detector finds its reps, but nothing says whether
# the steady effort was easy, and a drift is read against that.
#
# The work portion is the detector's, its warm-up and cool-down boundaries, because the
# drift is read over the steady effort alone (Friel's halves are "the first half of a steady
# effort" and the second, E-S117), and it starts no earlier than `DECOUPLING_MIN_WARMUP_S`
# timer seconds into the session: House's drift test measures its 40 min after a 10-15 min
# warm-up (E-S186), so any figure implies at least 50 timer minutes. The detector finds no
# warm-up on a run that never crosses the lower anchor (an all-easy jog) and one of a few
# seconds on a runner who starts at endurance pace, and HR lags a change in output (tau
# ~ 58 s on small treadmill steps, E-S63), so that opening ramp would inflate the first
# half's EF: a shorter warm-up is extended to the 10 min, which is House's warm-up, not a
# multiple of tau. A longer one keeps its own boundary. Timer seconds, so a pause inside the
# warm-up does not shorten it.
DECOUPLING_MIN_WARMUP_S = 600

# The cool-down a decoupling figure leaves out when the detector did not strip it (WORKLOG D239):
# the rule, why, and the sources of its heuristics are `decoupling_tail`'s docstring. Module
# constants, so a measurement can vary them. The production dry run of 2026-12-11 set 0.85: runs read
# the same at 0.80, 0.85 and 0.90; on rides 0.80 left cool-down in and 0.90 cut into a main set (E-S227).
#: The share of the work's median output under which a trailing 60 s mean is cool-down.
DECOUPLING_TAIL_FRACTION = 0.85
#: The trailing window, in moving seconds, each tail second's mean output is read over.
DECOUPLING_TAIL_WINDOW_S = 60
#: The longest tail dropped: 20 min, its own constant (the detector's cap is another rule's).
DECOUPLING_MAX_TAIL_S = 1200
#: The moving seconds before the tail whose mean HR the tail's is compared with.
DECOUPLING_TAIL_HR_LOOKBACK_S = 600
#: How far, in bpm, the tail's mean HR must sit below that of the lookback for the tail to go (a
#: heuristic, E-S227: a late fade whose HR eases by a beat or two stays).
DECOUPLING_TAIL_HR_DROP_BPM = 3.0

#: The most the output may change from half to half when heart rate moved with it (a heuristic): the
#: athlete sped up or eased off, and heart rate rises less than in proportion to output, so output per
#: beat changes with no drift at all, by about half as much (E-S282). A twentieth keeps that to 2 or 3
#: points of the 5 the figure is read against (E-S117). A pace that fades while heart rate holds is
#: drift, and stays.
DECOUPLING_MAX_CHANGE = 0.05

DECOUPLING_BASIS_FOR_SPORT: dict[SportType, str] = {
    SportType.RUN: DECOUPLING_BASIS_SPEED_HR,
    SportType.BIKE: DECOUPLING_BASIS_POWER_HR,
}


def _record_speed(record: "FitRecord") -> float | None:
    """Raw speed of a moving sample; a standing sample is not running."""
    return record.speed if record.speed is not None and record.speed > 0 else None


def _record_power(record: "FitRecord") -> float | None:
    """Power of an observed sample — a genuine 0 W coast stays in."""
    return None if record.power is None else float(record.power)


def _recorded_channels(records: "list[FitRecord]") -> frozenset[str]:
    """The intensity channels a session recorded: each metric with a reading above zero
    somewhere (``resolve_thresholds``' ``channels``). A ride without a power meter has no
    ``power``, a treadmill run without a foot pod no ``speed``, so the intent metric is
    never a channel the session did not record (BH-18)."""
    channels: set[str] = set()
    if any(r.power is not None and r.power > 0 for r in records):
        channels.add("power")
    if any(r.speed is not None and r.speed > 0 for r in records):
        channels.add("speed")
    if any(_observed_hr(r) is not None for r in records):
        channels.add("heart_rate")
    return frozenset(channels)


def _aerobic_decoupling(
    records: "list[FitRecord]", *, sport_type: SportType, bout_result: BoutDetectorResult
) -> float | None:
    """See :data:`DECOUPLING_MIN_PAIRS_PER_HALF`.

    The detector's boundaries index its stream, which is built over ALL records
    (pause-fill included), so the slice is taken before the pause samples are
    dropped. The warm-up left out is the detected one's timer seconds or
    :data:`DECOUPLING_MIN_WARMUP_S`, whichever is longer. The detector's cool-down is left out
    when heart rate eased in it (:func:`_hr_eased`): a pace that fades at a held heart rate is the
    drift. A trailing cool-down the detector left in goes too (:func:`decoupling_tail`, a
    heuristic, E-S227). The
    halves are temporal halves of what remains.
    """
    if bout_result.structure != "continuous":
        return None
    if sport_type == SportType.RUN:
        output = _record_speed
    elif sport_type == SportType.BIKE:
        output = _record_power
    else:
        return None

    start, end = bout_result.work_window(len(records))
    warmup_s = sum(1 for r in records[:start] if not r.is_pause)
    moving = [r for r in records if not r.is_pause]
    cooldown_s = sum(1 for r in records[end:] if not r.is_pause)
    if not _hr_eased(moving, len(moving) - cooldown_s):
        cooldown_s = 0
    work = moving[max(warmup_s, DECOUPLING_MIN_WARMUP_S): len(moving) - cooldown_s]
    work = work[: len(work) - decoupling_tail(work, output)]
    mid = len(work) // 2
    halves: list[tuple[float, float]] = []
    for half in (work[:mid], work[mid:]):
        pairs = [(r.hr, value) for r in half if r.hr and (value := output(r)) is not None]
        if len(pairs) < DECOUPLING_MIN_PAIRS_PER_HALF or sum(1 for r in half if r.hr) < MIN_HR_COVERAGE * len(half):
            return None
        halves.append(
            (sum(hr for hr, _ in pairs) / len(pairs), sum(value for _, value in pairs) / len(pairs))
        )
    (hr_1, out_1), (hr_2, out_2) = halves
    if out_1 <= 0 or out_2 <= 0:
        return None
    changed, hr_changed = out_2 / out_1 - 1, hr_2 - hr_1
    if changed * hr_changed > 0 and abs(changed) > DECOUPLING_MAX_CHANGE and (
        abs(hr_changed) >= DECOUPLING_TAIL_HR_DROP_BPM
    ):
        return None
    ef_1, ef_2 = out_1 / hr_1, out_2 / hr_2  # m/s or watts per beat
    # + 0.0: a drift that rounds to nothing stores 0.0, never a -0.0 a reader would print with a sign.
    return round((ef_1 - ef_2) / ef_1 * 100, 2) + 0.0


def decoupling_tail(work: "list[FitRecord]", output) -> int:
    """How many of ``work``'s last moving seconds are a cool-down the decoupling figure leaves out
    (WORKLOG D239), 0 for none. ``work`` is the work window after the warm-up skip.

    A ride held wholly below the lower anchor has no work crossing, so the detector strips no
    cool-down, and its easy last minutes (lower output, falling HR) sat in the second half; where the
    detector stripped the cool-down this finds none. A second is cool-down when the mean ``output``
    over the :data:`DECOUPLING_TAIL_WINDOW_S` moving seconds ending at it (a TRAILING window, itself
    included, fewer at the start of ``work``) is below :data:`DECOUPLING_TAIL_FRACTION` of the median
    output over ``work``; the tail is the run of such seconds that ends ``work``, cut to its last
    :data:`DECOUPLING_MAX_TAIL_S`. A window with no output reading (a standing run's seconds) reads
    as no output. A low finish longer than about 30 min stays whole: the lookback below then reads
    the same easy spin, so its HR shows no drop (a recorded limit, unmeasured). Since a trailing
    mean lags the drop, a cool-down's first seconds (about half a window) stay in.

    The tail is dropped only when its mean HR is at least :data:`DECOUPLING_TAIL_HR_DROP_BPM` below
    the mean HR of the :data:`DECOUPLING_TAIL_HR_LOOKBACK_S` moving seconds before it, both read over
    the seconds holding a heart rate; without HR on either side it stays. Output falling while HR
    holds is the decoupling itself (E-S160), so such a tail stays, and so does a late fade whose HR
    eases by less than the margin.

    Every number is a product heuristic, unsourced (E-S227): no source sets an automatic cool-down
    rule (Friel and House exclude it by hand, E-S186), and Coggan's L1, under 55 % of FTP, would strip
    the last 20 min of a recovery ride held wholly in L1, so the line is relative to the session's
    own median."""
    values = [output(r) for r in work]
    readings = [v for v in values if v is not None]
    if not readings:
        return 0
    line = DECOUPLING_TAIL_FRACTION * statistics.median(readings)
    window = DECOUPLING_TAIL_WINDOW_S
    tail = 0
    while tail < min(len(work), DECOUPLING_MAX_TAIL_S):
        i = len(work) - 1 - tail
        seen = [v for v in values[max(0, i - window + 1): i + 1] if v is not None]
        if (sum(seen) / len(seen) if seen else 0.0) >= line:
            break
        tail += 1
    if tail == 0:
        return 0
    return tail if _hr_eased(work, len(work) - tail) else 0


def _hr_eased(work: "list[FitRecord]", start: int) -> bool:
    """Whether heart rate fell with the output from second ``start`` on: a cool-down, and no late fade."""
    tail = [r.hr for r in work[start:] if r.hr]
    before = [r.hr for r in work[max(0, start - DECOUPLING_TAIL_HR_LOOKBACK_S): start] if r.hr]
    if not tail or not before:
        return False
    return sum(before) / len(before) - sum(tail) / len(tail) >= DECOUPLING_TAIL_HR_DROP_BPM


def _summary_speed_ms(normalized: dict) -> float | None:
    """A summary's average speed, distance over duration in m/s — never read back from
    the rounded pace string, which moved a run's load by up to a second per km (BH-65)."""
    distance_m = normalized.get("distance_m")
    if distance_m is None and normalized.get("distance_km"):
        distance_m = float(normalized["distance_km"]) * 1000.0
    duration_s = _duration_seconds(normalized)
    if not distance_m or distance_m <= 0 or duration_s <= 0:
        return None
    return distance_m / duration_s


def _build_splits_from_laps(laps: list, sport_type: SportType, stream_t0=None) -> list[SplitResult]:
    """Convert FitLap objects to SplitResult objects.

    When the first record's wall-clock timestamp (stream_t0) is known, each split is
    tagged with stream_offset_s -- its start index in the gap-filled per-second stream,
    derived from the lap start timestamp. This keeps the bouts read off the laps
    aligned on paused rides, where lap timer durations drift from wall-clock stream
    positions (and would otherwise invert work/recovery in interval_analysis).
    """
    splits = []
    for i, lap in enumerate(laps):
        pace = pace_per_km(lap.duration_s, lap.distance_m) if sport_type in (SportType.RUN, SportType.SWIM) else None

        # Residual drift: _fill_timestamp_gaps leaves sub-3s jitter gaps unfilled, so the
        # timestamp-derived offset can differ from the array index by a few seconds across a
        # ride. That is bounded and washes out over multi-minute bout averages -- far better
        # than the whole-pause desync this corrects.
        # Both must be real datetimes: fitparse can leave a FIT date_time as a raw
        # int ("system time" -- seconds since device boot, not wall-clock), which
        # would make lap.start - stream_t0 an int/datetime TypeError. A lap whose
        # start is not a wall-clock time has no resolvable offset -> leave it None.
        stream_offset_s = None
        if isinstance(stream_t0, datetime) and isinstance(lap.start, datetime):
            stream_offset_s = max(0, round((lap.start - stream_t0).total_seconds()))

        splits.append(
            SplitResult(
                split_order=i,
                duration_seconds=lap.duration_s,
                distance_meters=lap.distance_m,
                avg_hr=lap.avg_hr,
                max_hr=lap.max_hr,
                avg_power=lap.avg_power,
                avg_cadence=lap.avg_cadence,
                avg_pace=pace,
                lap_trigger=lap.trigger,
                max_power=lap.max_power,
                stream_offset_s=stream_offset_s,
                elevation_gain_m=lap.total_ascent,
                elevation_loss_m=lap.total_descent,
                avg_gct_ms=lap.avg_stance_time,
                avg_vertical_oscillation_cm=(
                    round(lap.avg_vertical_oscillation / 10, 1) if lap.avg_vertical_oscillation is not None else None
                ),
                avg_stride_length_cm=(round(lap.avg_step_length / 10, 1) if lap.avg_step_length is not None else None),
                max_cadence=lap.max_cadence,
                normalized_power=lap.normalized_power,
            )
        )
    return splits


def _build_length_splits(
    lengths: list, *, pool_length_m: float | None, stream_t0=None, first_order: int = 0
) -> list[SplitResult]:
    """One :class:`SplitResult` per FIT ``length`` message (#319).

    ``split_type`` is ``length`` for a traversal of the pool and ``length_idle``
    for a rest at the wall; ``split_order`` continues after the laps
    (``first_order``), so the laps keep their positions and every lap reader
    that filters through ``lap_splits`` is unchanged. Distance is the session's
    pool length — the message carries none — and stays None on an idle length
    and on a file that never stated its pool. ``stream_offset_s`` is derived
    from the length's start timestamp exactly as a lap's is.
    """
    splits: list[SplitResult] = []
    for i, length in enumerate(lengths):
        active = length.is_active
        duration_s = int(round(length.duration_s))
        distance_m = pool_length_m if active and pool_length_m else None
        pace = pace_per_km(duration_s, distance_m)
        stream_offset_s = None
        if isinstance(stream_t0, datetime) and isinstance(length.start, datetime):
            stream_offset_s = max(0, round((length.start - stream_t0).total_seconds()))
        splits.append(
            SplitResult(
                split_order=first_order + i,
                duration_seconds=duration_s,
                distance_meters=distance_m,
                avg_pace=pace,
                split_type=LENGTH_SPLIT_TYPE if active else LENGTH_IDLE_SPLIT_TYPE,
                stream_offset_s=stream_offset_s,
                stroke_count=length.stroke_count if active else None,
                swim_stroke=length.swim_stroke if active else None,
            )
        )
    return splits


#: The sports whose recordings read the watch's own steps (WP15): the two the interval
#: analytics serve. A swim keeps its laps, which are already the athlete's intervals.
_WATCH_STEP_SPORTS = frozenset({SportType.RUN, SportType.BIKE})


def _watch_step_windows(fit_data: "FitData", sport_type: SportType) -> list[WatchStep]:
    """The watch's own steps (``fit_parser.watch_steps``) placed on the gap-filled stream, or
    ``[]`` when the recording has no step data to read.

    Only a run or a ride (:data:`_WATCH_STEP_SPORTS`), only a single-session file (a
    multisport file's legs have no leg cut yet, ``MULTISPORT_TYPE_KEY``), and only when every
    step states its wall-clock start; anything else keeps today's rules. A step runs from its
    start to the second after its ``end_time``, never past the next step's start nor the
    stream's end; its duration and distance are the watch's own figures.
    """
    if sport_type not in _WATCH_STEP_SPORTS or fit_data.session_count != 1 or not fit_data.records:
        return []
    t0 = fit_data.records[0].timestamp
    steps = watch_steps(fit_data)
    if not isinstance(t0, datetime) or not steps:
        return []
    n = len(fit_data.records)
    starts: list[int] = []
    for step in steps:
        if not isinstance(step.start, datetime):
            return []
        starts.append(min(n, max(0, round((step.start - t0).total_seconds()))))
    windows: list[WatchStep] = []
    for i, (step, start) in enumerate(zip(steps, starts, strict=True)):
        if isinstance(step.end, datetime):
            end = round((step.end - t0).total_seconds()) + 1
        else:
            end = start + round(step.elapsed_s if step.elapsed_s is not None else step.timer_s)
        if i + 1 < len(steps):
            end = min(end, starts[i + 1])
        end = min(max(end, start), n)
        timer = round(step.timer_s)
        windows.append(
            WatchStep(
                kind=str(step.split_type).removeprefix("interval_"),
                start_sec=start,
                end_sec=end,
                duration_seconds=timer if timer > 0 else end - start,
                distance_m=step.distance_m,
            )
        )
    return windows


def _build_fallback_splits(records: list, sport_type: SportType) -> list[SplitResult]:
    """Build splits from records when no laps exist in FIT file.

    Runs: every 1km. Bikes: every 5min. Swims: every 100m — of recorded seconds, the
    pause-filled ones left out. ``records`` is the whole gap-filled stream, and each split
    carries the stream offset of its first recorded second, so its zones are read from its
    own records across a pause, exactly as a lap's are. Walked by riding time alone, every
    split after the first pause read the seconds of the split before it (BH-68).
    """
    recorded = [(offset, record) for offset, record in enumerate(records) if not record.is_pause]
    if not recorded:
        return []

    if sport_type == SportType.RUN:
        return _segment_by_distance(recorded, segment_m=1000.0, sport_type=sport_type)
    elif sport_type == SportType.BIKE:
        return _segment_by_time(recorded, segment_s=300, sport_type=sport_type)
    elif sport_type == SportType.SWIM:
        return _segment_by_distance(recorded, segment_m=100.0, sport_type=sport_type)
    return []


def _segment_by_time(recorded: list, segment_s: int, sport_type: SportType) -> list[SplitResult]:
    """Segment ``(stream offset, record)`` pairs into fixed-time splits."""
    splits = []
    segment = []

    for item in recorded:
        segment.append(item)
        if len(segment) >= segment_s:
            splits.append(_records_to_split(segment, len(splits), sport_type))
            segment = []

    if segment:
        splits.append(_records_to_split(segment, len(splits), sport_type))

    return splits


def _segment_by_distance(recorded: list, segment_m: float, sport_type: SportType) -> list[SplitResult]:
    """Segment ``(stream offset, record)`` pairs into fixed-distance splits."""
    splits = []
    segment = []
    cumulative_dist = 0.0

    for item in recorded:
        segment.append(item)
        if item[1].speed:
            cumulative_dist += item[1].speed  # speed in m/s, 1 record per second
        if cumulative_dist >= segment_m:
            splits.append(_records_to_split(segment, len(splits), sport_type))
            segment = []
            cumulative_dist = 0.0

    if segment:
        splits.append(_records_to_split(segment, len(splits), sport_type))

    return splits


def _records_to_split(segment: list, order: int, sport_type: SportType) -> SplitResult:
    """Aggregate ``(stream offset, record)`` pairs into a single SplitResult that starts at
    the first pair's offset in the gap-filled stream."""
    records = [record for _, record in segment]
    hrs = [hr for r in records if (hr := _observed_hr(r)) is not None]
    powers = [r.power for r in records if r.power is not None]
    cadences = [r.cadence for r in records if r.cadence is not None]
    speeds = [r.speed for r in records if r.speed is not None]

    # Beside seconds the strap rule discarded, too few readings are no average of the split (E-S287).
    if any(r.hr_discarded for r in records) and len(hrs) < MIN_HR_COVERAGE * len(records):
        hrs = []

    duration_s = len(records)
    distance_m = sum(speeds) if speeds else None  # speed m/s * 1s per record

    pace = pace_per_km(duration_s, distance_m) if sport_type in (SportType.RUN, SportType.SWIM) else None

    return SplitResult(
        split_order=order,
        duration_seconds=duration_s,
        distance_meters=round(distance_m, 1) if distance_m else None,
        avg_hr=round(sum(hrs) / len(hrs)) if hrs else None,
        max_hr=max(hrs) if hrs else None,
        avg_power=round(sum(powers) / len(powers)) if powers else None,
        avg_cadence=round(sum(cadences) / len(cadences)) if cadences else None,
        avg_pace=pace,
        stream_offset_s=segment[0][0],
    )


def _num(raw_data: dict, key: str) -> float | None:
    v = raw_data.get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _num_int(raw_data: dict, key: str) -> int | None:
    v = _num(raw_data, key)
    return int(v) if v is not None else None


#: Each sport's summary cadence keys, ``(average, max)``: steps, revolutions or strokes a
#: minute. A step sport outside RUN (``STEP_CADENCE_TYPE_KEYS``) reads the running keys.
_CADENCE_KEYS: dict[SportType, tuple[str, str]] = {
    SportType.RUN: ("averageRunningCadenceInStepsPerMinute", "maxRunningCadenceInStepsPerMinute"),
    SportType.BIKE: ("averageBikingCadenceInRevPerMinute", "maxBikingCadenceInRevPerMinute"),
    SportType.SWIM: ("averageSwimCadenceInStrokesPerMinute", "maxSwimCadenceInStrokesPerMinute"),
}


def _cadence(raw_data: dict, key: str) -> float | None:
    """A summary cadence, or None: 0 is what Garmin sends with no sensor (BH-73)."""
    value = _num(raw_data, key)
    return value if value is not None and value > 0 else None


def _bounded_text(value: object, column: str) -> str | None:
    """A payload string cut to its ``activity_results`` column's length. Postgres refuses
    a longer value, and one long string failed the whole activity's transform, which left
    it out of every read (BH-72)."""
    if not isinstance(value, str):
        return None
    limit = ActivityResult.__table__.c[column].type.length
    return value.strip()[:limit].strip() or None


def _extract_rich_summary(raw_data: dict, activity_type: SportType, type_key: str | None = None) -> dict:
    """Rich Garmin-native stats already present in the summary payload.
    Keys match RICH_FIELDS (feel/workout_rpe/weather come from extras)."""
    cadence_keys = _CADENCE_KEYS.get(activity_type)
    if cadence_keys is None and type_key in STEP_CADENCE_TYPE_KEYS:
        cadence_keys = _CADENCE_KEYS[SportType.RUN]
    if cadence_keys is not None:
        avg_cad, max_cad = (_cadence(raw_data, key) for key in cadence_keys)
    else:
        avg_cad = max_cad = None

    power_zones = {}
    for z in range(1, 8):
        v = raw_data.get(f"powerTimeInZone_{z}")
        if v and v > 0:
            power_zones[f"Z{z}"] = round(v / 60, 1)  # seconds → minutes

    return {
        "garmin_load": _num(raw_data, "activityTrainingLoad"),
        "aerobic_te": _num(raw_data, "aerobicTrainingEffect"),
        "anaerobic_te": _num(raw_data, "anaerobicTrainingEffect"),
        "te_label": _bounded_text(raw_data.get("trainingEffectLabel"), "te_label"),
        "aerobic_te_message": _bounded_text(raw_data.get("aerobicTrainingEffectMessage"), "aerobic_te_message"),
        "anaerobic_te_message": _bounded_text(raw_data.get("anaerobicTrainingEffectMessage"), "anaerobic_te_message"),
        "vo2max": _num(raw_data, "vO2MaxValue"),
        "calories": _num_int(raw_data, "calories"),
        "bmr_calories": _num_int(raw_data, "bmrCalories"),
        "water_estimated_ml": _num_int(raw_data, "waterEstimated"),
        "avg_respiration": _num(raw_data, "avgRespirationRate"),
        "max_respiration": _num(raw_data, "maxRespirationRate"),
        "min_respiration": _num(raw_data, "minRespirationRate"),
        "elevation_gain_m": _num(raw_data, "elevationGain"),
        "elevation_loss_m": _num(raw_data, "elevationLoss"),
        "min_elevation_m": _num(raw_data, "minElevation"),
        "max_elevation_m": _num(raw_data, "maxElevation"),
        "avg_elevation_m": _num(raw_data, "avgElevation"),
        "avg_gct_ms": _num(raw_data, "avgGroundContactTime"),
        "gct_balance_pct": _num(raw_data, "avgGroundContactBalance"),
        "avg_vertical_oscillation_cm": _num(raw_data, "avgVerticalOscillation"),
        "avg_vertical_ratio_pct": _num(raw_data, "avgVerticalRatio"),
        "avg_stride_length_cm": _num(raw_data, "avgStrideLength"),
        "avg_grade_adjusted_speed_ms": _num(raw_data, "avgGradeAdjustedSpeed"),
        "avg_cadence": avg_cad,
        "max_cadence": max_cad,
        "max_power_activity": _num_int(raw_data, "maxPower"),
        "max_speed_ms": _num(raw_data, "maxSpeed"),
        "moving_duration_s": _num(raw_data, "movingDuration"),
        "steps": _num_int(raw_data, "steps"),
        "moderate_intensity_min": _num_int(raw_data, "moderateIntensityMinutes"),
        "vigorous_intensity_min": _num_int(raw_data, "vigorousIntensityMinutes"),
        "location_name": _bounded_text(raw_data.get("locationName"), "location_name"),
        "garmin_power_zones": power_zones or None,
        "split_summaries": raw_data.get("splitSummaries"),
    }


def _convert_weather(weather_data: dict | None) -> dict | None:
    """Metric-converted weather dict for ActivityResult.weather. Garmin returns
    imperial here (°F confirmed live; wind mph — see the rich-sync spec)."""
    if not isinstance(weather_data, dict):
        return None

    def f2c(key):
        v = weather_data.get(key)
        return round((v - 32) * 5 / 9, 1) if isinstance(v, (int, float)) else None

    def mph2ms(key):
        v = weather_data.get(key)
        return round(v * 0.44704, 1) if isinstance(v, (int, float)) else None

    out = {
        "temp_c": f2c("temp"),
        "apparent_temp_c": f2c("apparentTemp"),
        "dew_point_c": f2c("dewPoint"),
        "humidity_pct": weather_data.get("relativeHumidity"),
        "wind_speed_ms": mph2ms("windSpeed"),
        "wind_gust_ms": mph2ms("windGust"),
        "wind_direction_deg": weather_data.get("windDirection"),
        "wind_direction": weather_data.get("windDirectionCompassPoint"),
        "description": (weather_data.get("weatherTypeDTO") or {}).get("desc"),
    }
    return out if any(v is not None for v in out.values()) else None


def parse_start_time_gmt(raw_ts: str) -> datetime:
    """The UTC start instant from a listing row's ``startTimeGMT``.

    One parser for the two readers of that field: ``normalize`` below, and the
    sync service, which needs the activity's DAY before the transform runs so it
    can hand the transform the anchors that were in force on that day (audit
    §2.1) — the same instant, parsed the same way, so the two cannot disagree
    about which day an activity belongs to.
    """
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw_ts, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise ValueError(f"Cannot parse startTimeGMT: {raw_ts!r}")


def _listing_with_detail(raw_data: dict, detail_data: dict | None) -> dict:
    """The listing row, its gaps filled from the activity-service detail: a listing can
    lack ``movingDuration`` or ``locationName`` where the detail carries them
    (``summaryDTO.movingDuration``, the detail's own ``locationName``), and the census
    found rows where only the detail did. ``elapsedDuration`` is filled the same way: a
    swim's load reads it. The listing stays first (BH-74)."""
    if not isinstance(detail_data, dict) or not detail_data:
        return raw_data
    summary = detail_data.get("summaryDTO")
    fills = {
        "elapsedDuration": summary.get("elapsedDuration") if isinstance(summary, dict) else None,
        "movingDuration": summary.get("movingDuration") if isinstance(summary, dict) else None,
        "locationName": detail_data.get("locationName"),
    }
    missing = {key: value for key, value in fills.items() if value is not None and raw_data.get(key) is None}
    return {**raw_data, **missing} if missing else raw_data


def recorded_swim_minutes(raw_data: dict | None, detail_data: dict | None) -> float:
    """A recorded swim's clock in minutes, from its payloads as its load reads it: the detail's
    fill and the sanity bound included (``swim_clock_seconds``). For the readers that judge
    whether a self-report is this swim (``traen/sync/supersession.py``)."""
    listing = _listing_with_detail(raw_data or {}, detail_data)
    return swim_clock_seconds(_num(listing, "duration") or 0.0, _num(listing, "elapsedDuration")) / 60.0


# ── The steps of `GarminTransformer.compute` ───────────────────────────────────────────────────
# `compute` resolves the sport's anchors and zones, then runs the stream path (`_from_stream`, a FIT
# with records) or the summary path (`_from_summary`); each path is the run of the steps below it,
# in the order they are defined. A step takes what it reads and returns what the later ones read:
# the result dict is `compute`'s own, and only `_from_stream` and `_from_summary` hand it fields.

#: The config of every step result: frozen, each value carried exactly as the step computed it
#: (``SkipValidation``: no number is coerced and no list copied on the way to the next step).
_STEP_RESULT = ConfigDict(frozen=True, arbitrary_types_allowed=True, extra="forbid")


class _Anchors(BaseModel):
    """The sport's own anchors and the HR load model they select (:func:`_load_anchors`)."""

    model_config = _STEP_RESULT
    lthr: SkipValidation[float | int | None]
    ftp: SkipValidation[float | int | None]
    #: The athlete's resting HR, else ``RESTING_HR_FALLBACK_RATIO`` of the LTHR.
    resting_hr: SkipValidation[float | int | None]
    #: The sport's directly observed HRmax (``_sport_hr_max``).
    hr_max: SkipValidation[float | int | None]
    hr_model: SkipValidation[HrLoadModel]


class _StreamSeries(BaseModel):
    """The per-timer-second series the stream steps read (:func:`_stream_series`)."""

    model_config = _STEP_RESULT
    #: Every record but the pause-fill.
    active_records: SkipValidation[list[FitRecord]]
    #: One heart rate per timer second as the device read it, None where it read none.
    active_hr: SkipValidation[list[int | None]]
    #: Its readings only: what the zone minutes and the average read.
    valid_hr: SkipValidation[list[int]]
    #: That heart rate per timer second, the stream TRIMP's input; [] without a reading.
    hr_stream: SkipValidation[list[int | None]]
    valid_power: SkipValidation[list[float]]


class _Load(BaseModel):
    """The load ladder's outcome and the one whole-session intensity ratio decided beside it."""

    model_config = _STEP_RESULT
    load_score: SkipValidation[float | None]
    load_basis: SkipValidation[LoadBasis | None]
    hr_load_score: SkipValidation[float | None]
    hr_load_model: SkipValidation[HrLoadModel | None]
    intensity_ratio: SkipValidation[float | None]
    #: What ``intensity_ratio`` is (``RATIO_BASIS_*``), None beside no ratio.
    intensity_ratio_basis: SkipValidation[str | None]


class _IntentStream(BaseModel):
    """The detector's stream on the thresholds' metric, aligned with the records (:func:`_intent_stream`)."""

    model_config = _STEP_RESULT
    #: One value per record, 0 where there is no reading.
    values: SkipValidation[list[float]]
    #: The real readings: a value on a timer second.
    observed: SkipValidation[list[bool]]
    #: The pause-fill.
    paused: SkipValidation[list[bool]]
    is_hr_fallback: SkipValidation[bool]


class _PeakColumns(BaseModel):
    """The four summary peak-power columns (:func:`_peak_power_columns`)."""

    model_config = _STEP_RESULT
    peak_power_5s: SkipValidation[float | int | None]
    peak_power_1min: SkipValidation[float | int | None]
    peak_power_5min: SkipValidation[float | int | None]
    peak_power_20min: SkipValidation[float | int | None]


def _blank_result() -> dict:
    """Every field ``compute`` returns, unset: what a path that derives nothing for a field leaves in it."""
    return {
        "weighted_power": None,
        "load_score": None,
        "intensity_ratio": None,
        "zone_distribution": None,
        "power_zone_distribution": None,
        "hr_pace_decoupling": None,
        "splits": [],
        "power_spikes_detected": False,
        "hr_dropouts_detected": False,
        "session_intent": None,
        "interval_analysis": None,
        "interval_summary": None,
        "peak_power_5s": None,
        "peak_power_1min": None,
        "peak_power_5min": None,
        "peak_power_20min": None,
        "peak_efforts": [],
        "intensity_histogram": None,
        "stream_payload": None,
        "stream_start": None,
        # Set by whichever load branch runs (LoadBasis); None only when no
        # load was derived at all.
        "load_basis": None,
        # A run's HR-based load, kept beside the pace-first `load_score` as the
        # session's internal load (D3); None for every other sport and for a run
        # without HR and an LTHR.
        "hr_load_score": None,
        # Which HR formula produced the HR figure (W3f, D6; HrLoadModel), set
        # beside any HR figure: the run's hr_load_score, a ride on the hr basis.
        "hr_load_model": None,
        # Stays None without a FIT — "we never looked", which is not the
        # same claim as HrSource.UNKNOWN ("we looked and it did not say").
        "hr_source": None,
    }


def _unanchored_intent(structure: str = "continuous") -> dict:
    """The ``session_intent`` of a session with no anchor to read its intensity against: a run or
    ride without the sport's threshold, a swim without a CSS, any other sport. A label never rests
    on duration alone (E-S107), so it is ``unclassified``, on either path; the ``structure`` of a run
    or ride is read off its output, which needs no anchor."""
    return {
        "primary": "unclassified",
        "secondary": None,
        "structure": structure,
        "confidence": 0.1,
        "strain": None,
        "intensity_band_summary": {},
    }


def _with_ratio_basis(session_intent: dict, load: _Load) -> dict:
    """``session_intent`` with the whole-session ratio's basis beside it, ``intensity_ratio_basis``
    (``RATIO_BASIS_*``, E-S161): on both paths, whichever instrument labelled the session, and
    absent beside no ratio. ``analytics.efficiency.intensity_ratio_basis`` reads it."""
    if load.intensity_ratio_basis is None:
        return session_intent
    return {**session_intent, "intensity_ratio_basis": load.intensity_ratio_basis}


def _load_anchors(sport_type: SportType, athlete_metrics: dict) -> _Anchors:
    """The sport's own LTHR, FTP, resting HR and observed HRmax, and the HR load model they select."""
    lthr = _sport_lthr(sport_type, athlete_metrics)
    ftp = athlete_metrics.get("ftp")
    resting_hr = athlete_metrics.get("resting_hr")
    # Estimate resting HR if missing
    if resting_hr is None and lthr:
        resting_hr = int(lthr * RESTING_HR_FALLBACK_RATIO)
    # The HR load's model (W3f, D6): Banister's TRIMP on the sport's observed
    # HRmax when the pipeline has one above LTHR, else today's LTHR variant.
    hr_max = _sport_hr_max(sport_type, athlete_metrics)
    hr_model = (
        # The athlete's recorded sex (athletes.sex), carried by the inputs for the weighting alone
        # (gap 14's scope amendment of 2026-10-02; the harness's life-stage-boundary
        # guard keeps it to its declared files).
        hr_load_model(lthr=lthr, resting_hr=resting_hr, hr_max=hr_max, sex=athlete_metrics.get("sex"))
        if lthr and resting_hr is not None
        else HrLoadModel.TRIMP_LTHR
    )
    return _Anchors(lthr=lthr, ftp=ftp, resting_hr=resting_hr, hr_max=hr_max, hr_model=hr_model)


def _sport_zone_tables(zone_sets: list | None, sport_type: SportType) -> tuple[list, list]:
    """``(hr_zones, power_zones)``: this sport's own zone boundaries (``zones.zone_set_for``), else
    its defaults, both read as fractions of the sport's LTHR and FTP."""
    hr_set = zone_set_for(zone_sets, sport_type, "heart_rate")
    power_set = zone_set_for(zone_sets, sport_type, "power")
    if hr_set is not None:
        hr_zones = hr_set.zones
    else:
        hr_zones = RUN_HR_DEFAULTS if sport_type == SportType.RUN else BIKE_HR_DEFAULTS
    power_zones = power_set.zones if power_set is not None else BIKE_POWER_DEFAULTS
    return hr_zones, power_zones


# ── The stream path ───────────────────────────────────────────────────────────────────────────


def _from_stream(
    normalized: dict,
    athlete_metrics: dict,
    fit_data: FitData,
    zone_sets: list | None,
    sport_type: SportType,
    anchors: _Anchors,
    hr_zones: list,
    power_zones: list,
) -> dict:
    """The fields a FIT with records derives: its streams, laps and lengths, and the label read off them."""
    series = _stream_series(fit_data)
    power_spikes_detected = _power_spikes_detected(sport_type, series.valid_power, anchors.ftp)
    hr_dropouts_detected = _hr_dropouts_detected(series.active_records)
    weighted_power = _stream_weighted_power(normalized, series.valid_power)
    load = _stream_load(sport_type, normalized, athlete_metrics, anchors, series, weighted_power)
    # The flat per-hour fallback scores what no rung did before anything reads the load, as on the
    # summary path; the label reads only a measured load either way (`_load_unmeasured`).
    load = _with_duration_fallback(load, normalized, sport_type)
    zone_distribution, power_zone_distribution, intensity_histogram = _stream_distributions(
        sport_type, series, anchors.lthr, anchors.ftp, hr_zones, power_zones
    )
    splits = _lap_splits(fit_data, sport_type, zone_sets)

    # Session intent
    resolver_sport = _sport_to_resolver_key(sport_type)
    thresholds = resolve_thresholds(
        resolver_sport, athlete_metrics, channels=_recorded_channels(series.active_records)
    )
    # The watch's own steps (WP15), [] without step data.
    steps = _watch_step_windows(fit_data, sport_type)
    # Downsampled stream — captured now because the FIT is only
    # reliably in hand at transform time (cloud strips it afterwards). Built
    # before the detector, whose reps read a run's speed on its grade channel.
    built = build_stream_payload(fit_data.records)
    stream_payload, stream_start = built if built is not None else (None, None)
    grade = _grade_per_record(stream_payload, len(fit_data.records)) if sport_type == SportType.RUN else None
    output = _session_output(fit_data, sport_type, grade)
    bout_result = hr_pace_decoupling = None
    session_intent = _unanchored_intent()
    if thresholds or output:
        intent = _intent_stream(fit_data, (thresholds or output).metric)
        bout_result = _session_bouts(intent, thresholds, output, splits, steps, zone_sets, sport_type)
        session_intent = _unanchored_intent(bout_result.structure)
    if fit_data.strap_hr_only and thresholds is not None and thresholds.metric == "heart_rate" and (
        (hr_coverage(series.hr_stream, _duration_seconds(normalized)) or 0) < MIN_HR_COVERAGE
    ):
        thresholds = None  # part of a run is no reading of it: an easy start alone would label it recovery (E-S287)
    if thresholds:
        # Aerobic decoupling — only now, because it needs the detector's
        # two answers: was this ONE continuous effort, and where does its
        # work portion start and end (audit 2.10; see the constant).
        hr_pace_decoupling = _aerobic_decoupling(fit_data.records, sport_type=sport_type, bout_result=bout_result)
        session_intent = _session_label(
            intent,
            thresholds,
            bout_result,
            sport_type=sport_type,
            normalized=normalized,
            athlete_metrics=athlete_metrics,
            load=load,
            hr_pace_decoupling=hr_pace_decoupling,
        )
    session_intent = _with_ratio_basis(session_intent, load)

    interval_analysis = _interval_analysis(
        bout_result, fit_data.records, athlete_metrics, sport_type
    )
    interval_summary = _stream_title(
        sport_type, normalized, fit_data, splits, steps, zone_sets, session_intent
    )
    peak_powers, peak_efforts = _peak_efforts(sport_type, fit_data.records)
    peaks = _peak_power_columns(peak_powers, normalized, fit_data, series.active_records)
    _set_split_zones(splits, fit_data, sport_type, anchors.lthr, anchors.ftp, hr_zones, power_zones)
    all_splits = _with_pool_lengths(splits, fit_data)
    if not power_spikes_detected:
        load = _costed_on_the_curve(load, normalized, athlete_metrics, sport_type, weighted_power)

    fields = {
        "weighted_power": weighted_power,
        "load_score": load.load_score,
        "intensity_ratio": load.intensity_ratio,
        "zone_distribution": zone_distribution,
        "power_zone_distribution": power_zone_distribution,
        "hr_pace_decoupling": hr_pace_decoupling,
        "splits": all_splits,
        "power_spikes_detected": power_spikes_detected,
        "hr_dropouts_detected": hr_dropouts_detected,
        "session_intent": session_intent,
        "interval_analysis": interval_analysis,
        "interval_summary": interval_summary,
        "peak_power_5s": peaks.peak_power_5s,
        "peak_power_1min": peaks.peak_power_1min,
        "peak_power_5min": peaks.peak_power_5min,
        "peak_power_20min": peaks.peak_power_20min,
        "peak_efforts": peak_efforts,
        "intensity_histogram": intensity_histogram,
        "stream_payload": stream_payload,
        "stream_start": stream_start,
        "load_basis": load.load_basis,
        "hr_load_score": load.hr_load_score,
        "hr_load_model": load.hr_load_model,
        # FIT stream present → always full
        "data_tier": "full",
    }
    if fit_data.strap_hr_only:
        measured = _strap_hr(series, _duration_seconds(normalized))
        whole = measured.measured_s >= MIN_HR_COVERAGE * measured.timer_s
        fields |= {
            "strap_hr": measured.model_dump(),
            # In place of the summary's, which count every second the watch recorded.
            "avg_hr": measured.avg if whole else None,
            "max_hr": measured.max if whole else None,
        }
    return fields


def _strap_hr(series: _StreamSeries, summary_timer_s: float) -> StrapHr:
    """What the strap measured of a run whose heart rate is its alone (``FitData.strap_hr_only``)."""
    # Of the moving seconds alone, as the speed it multiplies is (`efficiency.run_speed`).
    moving = [(speed, _observed_hr(r)) for r in series.active_records if (speed := _record_speed(r)) is not None]
    beside = [speed for speed, hr in moving if hr is not None]
    ratio = (sum(beside) / len(beside)) / (sum(speed for speed, _ in moving) / len(moving)) if beside else None
    return StrapHr(
        measured_s=len(series.valid_hr),
        timer_s=round(session_timer_s(series.active_hr, summary_timer_s)),
        avg=round(sum(series.valid_hr) / len(series.valid_hr)) if series.valid_hr else None,
        max=max(series.valid_hr, default=None),
        speed_ratio=round(ratio, 4) if ratio is not None else None,
    )


def _stream_series(fit_data: FitData) -> _StreamSeries:
    """The per-timer-second series: the records, heart rate, power."""
    active_records = [r for r in fit_data.records if not r.is_pause]
    # One HR sample per timer second, None where the strap gave no reading: the
    # HR load sums the observed seconds and scales them to the timer (BH-02), when
    # they are at least MIN_HR_COVERAGE of it (BH-126).
    active_hr = active_hr_stream(fit_data.records)
    valid_hr = [hr for hr in active_hr if hr is not None]
    hr_stream = active_hr if valid_hr else []
    valid_power = [r.power for r in active_records if r.power is not None]
    # Power per timer second, None where the meter gave no reading. NP reads the
    # readings alone (`valid_power`): a second without one — a dropout, or WP1's
    # missing hole — leaves the 30 s rolling window, as pause-fill always has,
    # instead of reading as 0 W, which took a hole's share off NP and the load
    # and fired np_below_avg. A recorded 0 W (coasting) stays.
    return _StreamSeries(
        active_records=active_records,
        active_hr=active_hr,
        valid_hr=valid_hr,
        hr_stream=hr_stream,
        valid_power=valid_power,
    )


def implausible_power_w(ftp: float | None) -> float:
    """The power above which a reading is the sensor's fault. Twice FTP is normal sprinting, and stays in the load."""
    return max(2000.0, 4.0 * (ftp or 0.0))


def _power_spikes_detected(sport_type: SportType, valid_power: list, ftp: float | int | None) -> bool:
    """Whether a power reading is physically implausible: above both 2000 W and four times FTP; on a ride, above 2000 W
    where there is none, since its settled load needs none (D311)."""
    if not ftp and sport_type != SportType.BIKE:
        return False
    return any(p > implausible_power_w(ftp) for p in valid_power)


def _hr_dropouts_detected(active_records: list[FitRecord]) -> bool:
    """Whether a sensor that read lost the heart rate for more than 30 consecutive timer seconds.

    It is the device's own gaps that count: a second the strap rule discarded was read, and a run that lost a dry
    start to the rule is still threshold evidence where its strap measured well (``candidates``' provisional LTHR
    leaves a run with dropouts out)."""
    # Check for HR dropouts (>30 consecutive missing). A dropout needs a strap that
    # read: a ride with no HR reading at all (Zwift without one) has no HR to drop.
    max_gap = 0
    current_gap = 0
    any_read = False
    for record in active_records:
        if _observed_hr(record) is None and not record.hr_discarded:
            current_gap += 1
            max_gap = max(max_gap, current_gap)
        else:
            current_gap = 0
            any_read = True
    return any_read and max_gap > 30


def _stream_weighted_power(normalized: dict, valid_power: list) -> int | None:
    """The normalised power: Garmin's own unless it undercuts the average power, else the stream's NP."""
    # Garmin's own NP is pause/dropout aware; prefer it when present —
    # unless it sits BELOW the average power, which no normalised power
    # can over the same samples (a fourth-power mean never undercuts the
    # arithmetic mean). Three archive rows carry that: most likely
    # Garmin's "average power excluding zeros" setting, which lifts the
    # average above an NP that still counts the coasting, or a paused
    # ride. The stream NP is the honest number there, and `flag()`
    # names the anomaly either way.
    garmin_np = normalized.get("weighted_power")
    avg_power = normalized.get("avg_power")
    np_below_avg = bool(garmin_np and avg_power and garmin_np < avg_power)
    if garmin_np and not np_below_avg:
        return garmin_np
    elif len(valid_power) >= 30:
        return _compute_weighted_power(valid_power)
    elif garmin_np:
        return garmin_np
    return None


def _unscored_load() -> dict:
    """The load ladder's four fields, unset, for the load helpers (``_apply_run_load`` and the rest) to write."""
    return {"load_score": None, "load_basis": None, "hr_load_score": None, "hr_load_model": None}


def _stream_load(
    sport_type: SportType,
    normalized: dict,
    athlete_metrics: dict,
    anchors: _Anchors,
    series: _StreamSeries,
    weighted_power: int | None,
) -> _Load:
    """The stream path's load, its basis and HR model, and the whole-session ratio (no duration fallback yet)."""
    lthr, ftp, resting_hr = anchors.lthr, anchors.ftp, anchors.resting_hr
    hr_max, hr_model = anchors.hr_max, anchors.hr_model
    ladder = _unscored_load()
    intensity_ratio = intensity_ratio_basis = None
    # Load Score, then the ONE whole-session Intensity Ratio
    # (`_whole_session_intensity_ratio`). Load keeps its own precedence —
    # runs: grade-adjusted pace first, then HR, with the HR figure kept
    # beside it (D3, `_apply_run_load`); never cycling FTP; swims: the
    # flat rate on the full time (`_apply_swim_load`) — every branch records
    # the `load_basis` it took, and the ratio is decided separately, output
    # over threshold first.
    wp = weighted_power
    # The summary's timer, which the HR coverage reads beside the stream's (E-S177).
    summary_timer_s = _duration_seconds(normalized)
    avg_hr_stream = sum(series.valid_hr) / len(series.valid_hr) if series.valid_hr else None
    if sport_type == SportType.RUN:
        threshold_speed = athlete_metrics.get("threshold_speed")
        speeds = [r.speed for r in series.active_records if r.speed is not None]
        avg_speed = sum(speeds) / len(speeds) if speeds else None
        hr_load = (
            _compute_hr_load_score(
                series.hr_stream, lthr, resting_hr, model=hr_model, hr_max=hr_max, summary_timer_s=summary_timer_s
            )
            if series.hr_stream and lthr and lthr > 0 and resting_hr is not None
            else None
        )
        _apply_run_load(ladder, _run_pace_load(normalized, avg_speed, threshold_speed), hr_load)
        intensity_ratio, intensity_ratio_basis = _whole_session_intensity_ratio(
            sport_type, output=avg_speed, output_basis=RATIO_BASIS_SPEED, output_threshold=threshold_speed,
            # A run the strap measured part of has no average of its own to rate it by (E-S287).
            avg_hr=avg_hr_stream if (hr_coverage(series.hr_stream, summary_timer_s) or 0) >= MIN_HR_COVERAGE else None,
            lthr=lthr,
        )
    elif sport_type == SportType.BIKE:
        if wp and ftp and ftp > 0:
            ir = wp / ftp
            duration_s = _duration_seconds(normalized)
            ladder["load_score"] = round(tss(duration_s / 3600, ir), 1)
            ladder["load_basis"] = LoadBasis.POWER
        elif series.hr_stream and lthr and lthr > 0 and resting_hr is not None:
            hr_load = _compute_hr_load_score(
                series.hr_stream, lthr, resting_hr, model=hr_model, hr_max=hr_max, summary_timer_s=summary_timer_s
            )
            if hr_load is not None:
                ladder["load_score"] = hr_load
                ladder["load_basis"] = LoadBasis.HR
        intensity_ratio, intensity_ratio_basis = _whole_session_intensity_ratio(
            sport_type, output=wp, output_basis=RATIO_BASIS_NP, output_threshold=ftp, avg_hr=avg_hr_stream,
            lthr=lthr,
        )
    elif sport_type == SportType.SWIM:
        # The summary's clocks, not the stream; the intensity ratio stays None for swims.
        _apply_swim_load(ladder, normalized)
    _name_hr_model(ladder, hr_model)
    return _Load(**ladder, intensity_ratio=intensity_ratio, intensity_ratio_basis=intensity_ratio_basis)


def _stream_distributions(
    sport_type: SportType,
    series: _StreamSeries,
    lthr: float | int | None,
    ftp: float | int | None,
    hr_zones: list,
    power_zones: list,
) -> tuple[dict | None, dict | None, dict | None]:
    """``(zone_distribution, power_zone_distribution, intensity_histogram)`` from the seconds with a reading."""
    zone_distribution = power_zone_distribution = intensity_histogram = None
    # Zone distribution from HR stream
    if series.valid_hr and lthr and lthr > 0:
        zone_distribution = _compute_zone_distribution(series.valid_hr, lthr, hr_zones)

    # Power zone distribution from power stream
    if sport_type == SportType.BIKE and series.valid_power and ftp and ftp > 0:
        power_zone_distribution = _compute_zone_distribution(series.valid_power, ftp, power_zones)

    # Intensity histogram (bike: power, run: speed, swim: skip), from the
    # seconds with a reading: a power-meter dropout is no 0 W second of easy
    # riding, while a genuine 0 W coast stays in (BH-02).
    if sport_type == SportType.BIKE and series.valid_power:
        intensity_histogram = compute_intensity_histogram(
            series.valid_power,
            metric="power",
        )
    elif sport_type == SportType.RUN:
        speed_stream = [r.speed for r in series.active_records if r.speed is not None]
        if speed_stream:
            intensity_histogram = compute_intensity_histogram(
                speed_stream,
                metric="speed",
            )
    return zone_distribution, power_zone_distribution, intensity_histogram


def _lap_splits(fit_data: FitData, sport_type: SportType, zone_sets: list | None) -> list[SplitResult]:
    """The session's laps as splits (else the fallback segments), each classified on its own sport's zones."""
    # Splits from laps (or fallback). Pass the first record's wall-clock
    # timestamp so each lap-split is tagged with its stream offset, keeping
    # bout detection aligned to the gap-filled stream on paused rides.
    if fit_data.laps:
        stream_t0 = fit_data.records[0].timestamp if fit_data.records else None
        splits = _build_splits_from_laps(fit_data.laps, sport_type, stream_t0=stream_t0)
        if fit_data.strap_hr_only:
            _strap_lap_hr(splits, fit_data.records)
        else:
            _recorded_lap_hr(splits, fit_data.records)
    else:
        splits = _build_fallback_splits(fit_data.records, sport_type)

    # Classify splits. Zone selection is per-sport inside classify_splits:
    # a sport with no usable zone set falls back to the zone-free
    # heuristic even when other sports do have zones.
    if splits:
        classify_splits(splits, sport_type=sport_type, zone_sets=zone_sets or [])
    return splits


def _lap_beats(splits: list[SplitResult], records: list[FitRecord]) -> list[list[int]] | None:
    """Each lap's heart-rate readings over its timer seconds, [] where they cover less than ``MIN_HR_COVERAGE`` of
    them. A lap is placed by its stream offset, to the next lap's (``_set_split_zones``' window); None when any lap
    states none, or without a record."""
    if not records or not splits or any(split.stream_offset_s is None for split in splits):
        return None
    out = []
    for i, split in enumerate(splits):
        end = splits[i + 1].stream_offset_s if i + 1 < len(splits) else len(records)
        timer = [r for r in records[split.stream_offset_s:end] if not r.is_pause]
        beats = [hr for r in timer if (hr := _observed_hr(r)) is not None]
        out.append(beats if beats and len(beats) / len(timer) >= MIN_HR_COVERAGE else [])
    return out


def _strap_lap_hr(splits: list[SplitResult], records: list[FitRecord]) -> None:
    """Each lap's average and maximum from the seconds the strap measured well (``FitData.strap_hr_only``), in place,
    or None where they are too few of it: the watch's own lap figure counts the discarded seconds, possible or not."""
    laps = _lap_beats(splits, records) or [[] for _ in splits]
    for split, beats in zip(splits, laps, strict=True):
        split.avg_hr = round(sum(beats) / len(beats)) if beats else None
        split.max_hr = max(beats, default=None)


def _recorded_lap_hr(splits: list[SplitResult], records: list[FitRecord]) -> None:
    """A lap whose own average heart rate its recorded seconds rule out takes theirs, in place.

    The lap message's average can lie outside every reading its seconds hold: the watch summed a
    stream its records do not carry, or counted a missing second as 0 bpm (``_beat_rate``: 0 is no
    reading). Then the lap's average and maximum are the recorded ones, over its timer seconds'
    readings alone, when they cover at least ``MIN_HR_COVERAGE`` of the lap; otherwise, and
    whenever the lap's own figure is possible, it stands (:func:`_lap_beats`).
    """
    for split, beats in zip(splits, _lap_beats(splits, records) or (), strict=False):
        if split.avg_hr is None or not beats or min(beats) <= split.avg_hr <= max(beats):
            continue
        split.avg_hr = round(sum(beats) / len(beats))
        split.max_hr = max(beats)


def _intent_stream(fit_data: FitData, metric: IntensityMetric) -> _IntentStream:
    """The detector's stream on ``metric``, the thresholds' or, without any, the output's: one value per
    record, with its reading and pause masks beside it (:class:`_IntentStream`)."""
    # Build positionally-aligned intent stream so bout detector
    # indices match record positions; a position with no reading holds 0,
    # which no reader takes for a sample. `observed` marks the real
    # readings, `paused` the pause-fill: the work-portion mean, every
    # bout's bands, mean and peak read the readings alone (BH-46;
    # `detect_bouts` says what each mask does).
    if metric == "power":
        raw_values = [r.power for r in fit_data.records]
    elif metric == "speed":
        raw_values = [r.speed for r in fit_data.records]
    else:
        raw_values = [_observed_hr(r) for r in fit_data.records]
    intent_stream = [value if value is not None else 0 for value in raw_values]
    observed = [value is not None and not r.is_pause for value, r in zip(raw_values, fit_data.records)]
    paused = [r.is_pause for r in fit_data.records]
    is_hr_fallback = metric == "heart_rate"
    return _IntentStream(
        values=intent_stream, observed=observed, paused=paused, is_hr_fallback=is_hr_fallback
    )


def _grade_per_record(payload: StreamPayload | None, n: int) -> list[float | None] | None:
    """The stored ``grade`` channel spread over the ``n`` records it was binned from, one value per
    record (record ``i`` lies in bin ``i // step_s``, ``build_stream_payload``), None without one: the
    same series the stream payload serves, so the rep finder reads the grade a reader of the activity
    sees (``stream_builder.derive_grade`` says why it is a slope and not summed altitude)."""
    grade = payload.channels.get("grade") if payload is not None else None
    if not grade:
        return None
    step = payload.step_s
    return [grade[i // step] if i // step < len(grade) else None for i in range(n)]


def _session_output(
    fit_data: FitData, sport_type: SportType, grade: list[float | None] | None
) -> Output | None:
    """What the session's reps are read on: a ride's recorded power, a run's recorded speed as level
    speed (``rep_finder.level_speed``), a pause as 0. None for any other sport and without the
    channel: a ride's road speed says nothing about effort outdoors, and heart rate lags it."""
    records = fit_data.records
    if sport_type == SportType.BIKE and any(r.power for r in records):
        return Output([0.0 if r.is_pause else r.power for r in records], "power")
    if sport_type == SportType.RUN and any(r.speed for r in records):
        slope = grade or [None] * len(records)
        return Output([
            0.0 if r.is_pause else None if r.speed is None else level_speed(r.speed, g)
            for r, g in zip(records, slope)
        ], "speed")
    return None


def _session_bouts(
    intent: _IntentStream,
    thresholds: ResolvedThresholds | None,
    output: Output | None,
    splits: list[SplitResult],
    steps: list[WatchStep],
    zone_sets: list | None,
    sport_type: SportType,
) -> BoutDetectorResult:
    """The session's bouts and the label's reading (``bout_detector``). A swim's bouts are its typed
    laps. So are a run's or ride's when it recorded no output and the watch stated no steps: laps
    pressed and typed on heart rate can show reps, and never that the session was steady."""
    zones = _band_zones(zone_sets, thresholds.sport, thresholds.metric) if thresholds else None
    pressed = parts_from_pressed_laps(splits) if sport_type in PART_SPORTS else None
    typed = None
    if sport_type == SportType.SWIM or (output is None and pressed and not steps):
        typed = bouts_from_typed_laps(
            intent.values, thresholds, splits, zones, paused=intent.paused, observed=intent.observed
        )
    if sport_type == SportType.SWIM:
        return typed
    result = detect_bouts(
        intent.values, thresholds, output=output, pressed=pressed or (), steps=steps, zones=zones,
        paused=intent.paused, observed=intent.observed,
    )
    if typed is not None and typed.structure != "continuous":
        result.work_bouts, result.structure = typed.work_bouts, typed.structure
    return result


def _session_label(
    intent: _IntentStream,
    thresholds: ResolvedThresholds,
    bout_result: BoutDetectorResult,
    *,
    sport_type: SportType,
    normalized: dict,
    athlete_metrics: dict,
    load: _Load,
    hr_pace_decoupling: float | None,
) -> dict:
    """The session's label (``session_intent``): the band reader's verdict on the detector's bouts
    (:func:`classify_session`), its work portion and decoupling basis."""
    # Classified ONCE, after the whole-session ratio is settled, and never
    # re-run because a warm-up second was detected.
    session_intent = classify_session(
        bout_result,
        total_duration_s=int(normalized["duration_minutes"] * 60),
        intensity_ratio=load.intensity_ratio,
        is_hr_fallback=intent.is_hr_fallback,
        load_score=_volume_gate_reading(sport_type, load.load_score, load.load_basis, normalized, athlete_metrics),
    )
    # The work-portion figure (warm-up/cool-down stripped, on the
    # detector's metric) travels in the payload; `intensity_ratio`
    # stays the whole-session column.
    work = work_portion_intensity_ratio(
        intent.values, observed=intent.observed, bout_result=bout_result, thresholds=thresholds
    )
    if work is not None:
        session_intent = replace(
            session_intent,
            work_intensity_ratio=work.ratio,
            work_intensity_basis=work.basis,
            work_portion_s=work.samples,
        )
    # The decoupling basis travels in the payload beside the figure
    # (`DECOUPLING_BASIS_FOR_SPORT`), so a reader can tell this
    # writer's number from a pre-2026-09-03 whole-session one.
    if hr_pace_decoupling is not None:
        session_intent = replace(
            session_intent, decoupling_basis=DECOUPLING_BASIS_FOR_SPORT[sport_type]
        )
    return session_intent.to_dict()


def _interval_analysis(
    bout_result: BoutDetectorResult | None,
    records: list[FitRecord],
    athlete_metrics: dict,
    sport_type: SportType,
) -> dict | None:
    """The interval analytics of a session with the watch's steps or two work bouts, else None."""
    # Interval analytics enrichment
    if bout_result and (bout_result.watch_steps or len(bout_result.work_bouts) >= 2):
        analysis = compute_interval_analytics(
            records=records,
            bout_result=bout_result,
            athlete_metrics=athlete_metrics,
            sport_type=sport_type,
        )
        if analysis is not None:
            return analysis.to_dict()
    return None


def _stream_title(
    sport_type: SportType,
    normalized: dict,
    fit_data: FitData,
    splits: list[SplitResult],
    steps: list[WatchStep],
    zone_sets: list | None,
    session_intent: dict,
) -> str:
    """The title (``interval_summary``) from the session's parts, which also label a run's or ride's laps in place."""
    # The session's parts (`session_parts`: the watch's steps, the laps pressed, or
    # steady) make the title and, for a run or ride, the stored lap labels. The labels
    # are re-set only here, after every bout detection above has read the zone rule's.
    parts = None
    if sport_type in PART_SPORTS and fit_data.session_count == 1:
        parts = session_parts(
            sport_type, splits, steps, zone_sets or [],
            power=[None if r.is_pause else r.power for r in fit_data.records],
            hr=[_observed_hr(r) for r in fit_data.records],
        )
        label_laps(splits, parts)
    return generate_title(
        sport_type=sport_type,
        duration_minutes=normalized["duration_minutes"],
        splits=splits,
        session_intent=session_intent,
        avg_power=normalized.get("avg_power"),
        avg_pace=normalized.get("avg_pace"),
        parts=parts,
    )


def _peak_efforts(
    sport_type: SportType, records: list[FitRecord]
) -> tuple[dict[str, PeakWindow | None], list[dict]]:
    """``(the best power windows, every peak effort)``: a run's paces, then the power windows, each
    with its offset. A pause counts as time, with 0 W and no distance (``peak_calculator``), and never
    makes a window: a ride holds one no longer than its timer, and 0 W is no effort. A file
    that states no elapsed time reads every gap as a pause (``fit_parser``), so its bests would read slow;
    none of the 1,616 recordings the rule was measured on is one."""
    powers: dict[str, PeakWindow | None] = dict.fromkeys(POWER_WINDOWS)
    # The timer seconds before each record, and the whole timer last. Where the effort sat inside the
    # activity is unrecoverable once the stream is gone, and is what makes two peaks comparable.
    timer_s = list(accumulate((not r.is_pause for r in records), initial=0))
    for key, peak in _peak_powers([0 if r.is_pause else r.power for r in records]).items():
        if peak and peak.value > 0 and timer_s[-1] >= POWER_WINDOWS[key]:
            powers[key] = peak
    paces: dict[str, PeakWindow | None] = {}
    if sport_type == SportType.RUN:
        # Distance is the sum of the speed channel, one record per second.
        cum_dist = accumulate(0.0 if r.is_pause else r.speed or 0.0 for r in records)
        paces = compute_peak_paces([{"distance_accum": d} for d in cum_dist])
    efforts = [
        _peak_effort("pace", peak, timer_s[peak.start_index], distance_meters=PACE_DISTANCES[key])
        for key, peak in paces.items() if peak
    ] + [
        _peak_effort("power", peak, timer_s[peak.start_index], duration_seconds=POWER_WINDOWS[key])
        for key, peak in powers.items() if peak
    ]
    return powers, efforts


def _peak_effort(
    effort_type: str, peak: PeakWindow, start_offset_s: int, *,
    distance_meters: float | None = None, duration_seconds: int | None = None,
) -> dict:
    return {
        "effort_type": effort_type,
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
        "value": float(peak.value),
        "start_offset_s": start_offset_s,
    }


def _peak_power_columns(
    peak_powers: dict[str, PeakWindow | None], normalized: dict, fit_data: FitData, active_records: list[FitRecord]
) -> _PeakColumns:
    """The four peak-power columns: the stream's windows, Garmin's own where an interpolated stream reads lower."""
    columns = {
        "peak_power_5s": _peak_value(peak_powers.get("peak_power_5s")),
        "peak_power_1min": _peak_value(peak_powers.get("peak_power_1min")),
        "peak_power_5min": _peak_value(peak_powers.get("peak_power_5min")),
        "peak_power_20min": _peak_value(peak_powers.get("peak_power_20min")),
    }

    # Smart-recording fallback: a materially interpolated stream
    # understates the short windows, so the four summary columns take
    # the larger of the stream peak and Garmin's `maxAvgPower_N`.
    # `peak_efforts` stay stream-derived — they carry the start offset
    # only the stream knows, and a summary value has none. Not on a paused
    # recording: Garmin's own window may leave the pause out (D308).
    interpolated_share = fit_data.interpolated_seconds / len(active_records) if active_records else 0.0
    unpaused = _longest_pause_s(fit_data.records) <= SUMMARY_PEAK_PAUSE_S
    if unpaused and interpolated_share >= MATERIAL_INTERPOLATION_FRACTION:
        for key in ("peak_power_5s", "peak_power_1min", "peak_power_5min", "peak_power_20min"):
            summary_peak = normalized.get(key)
            if summary_peak is not None and (columns[key] is None or summary_peak > columns[key]):
                columns[key] = summary_peak
    return _PeakColumns(**columns)


def _set_split_zones(
    splits: list[SplitResult],
    fit_data: FitData,
    sport_type: SportType,
    lthr: float | int | None,
    ftp: float | int | None,
    hr_zones: list,
    power_zones: list,
) -> None:
    """Sets each split's HR and power zone minutes from its own records, in place."""
    # Per-split zone distribution
    rec_idx = 0
    use_offsets = bool(splits) and all(split.stream_offset_s is not None for split in splits)
    for i, split in enumerate(splits):
        if use_offsets:
            start = split.stream_offset_s
            end = splits[i + 1].stream_offset_s if i + 1 < len(splits) else len(fit_data.records)
        else:
            start = rec_idx
            end = rec_idx + split.duration_seconds
            rec_idx = end
        split_records = [r for r in fit_data.records[start:end] if not r.is_pause]
        if lthr:
            hr_vals = [hr for r in split_records if (hr := _observed_hr(r)) is not None]
            if hr_vals:
                split.zone_hr = compute_split_zone_distribution(hr_vals, lthr, hr_zones)
        if sport_type == SportType.BIKE and ftp:
            pwr_vals = [r.power for r in split_records if r.power is not None]
            if pwr_vals:
                split.zone_power = compute_split_zone_distribution(pwr_vals, ftp, power_zones)


def _with_pool_lengths(splits: list[SplitResult], fit_data: FitData) -> list[SplitResult]:
    """The splits with the pool lengths after the laps (#319); the laps' own list when the file has none."""
    # Pool lengths — appended LAST, after every lap consumer above
    # (classification, bout detection, the title, per-split zones) has
    # run over the laps alone: a length is not a lap, and the detector's
    # `has_typed_splits` would otherwise read 120 typed rows as a
    # manually-lapped session (#319).
    if fit_data.lengths:
        stream_t0 = fit_data.records[0].timestamp if fit_data.records else None
        return list(splits) + _build_length_splits(
            fit_data.lengths,
            pool_length_m=fit_data.session.pool_length_m,
            stream_t0=stream_t0,
            first_order=len(splits),
        )
    return splits


def _with_duration_fallback(load: _Load, normalized: dict, sport_type: SportType) -> _Load:
    """The load after the flat per-hour fallback (``_apply_duration_fallback``), which scores what no rung did."""
    fallback = {"load_score": load.load_score, "load_basis": load.load_basis}
    _apply_duration_fallback(fallback, normalized, sport_type)
    return load.model_copy(update=fallback)


def _costed_on_the_curve(
    load: _Load, normalized: dict, athlete_metrics: dict, sport_type: SportType, weighted_power: float | None
) -> _Load:
    """A ride's load on the FTP its power curve settled for the day (``athlete_metrics["curve_ftp"]``, WORKLOG D311),
    in place of whatever scored it: there once a later all-out effort is known. NP alone, never average power (E-S161),
    and otherwise as the power rung reads it on a tested FTP: a flagged or odd recording's load still counts.

    Read after the label, the zones and the ratio, which stay the day's own threshold's: hindsight says what a ride
    cost, not what it was."""
    ftp = athlete_metrics.get("curve_ftp")
    if sport_type != SportType.BIKE or not ftp or not weighted_power:
        return load
    score = curve_load(_duration_seconds(normalized), weighted_power, ftp)
    return load.model_copy(update={"load_score": score, "load_basis": LoadBasis.POWER_CURVE, "hr_load_model": None})


# ── The summary path ──────────────────────────────────────────────────────────────────────────


def _from_summary(
    normalized: dict,
    athlete_metrics: dict,
    zone_sets: list | None,
    sport_type: SportType,
    anchors: _Anchors,
    hr_zones: list,
) -> dict:
    """The fields Garmin's summary alone derives (a historical activity, or no FIT records to read)."""
    avg_hr = normalized.get("avg_hr")
    avg_power = normalized.get("avg_power")
    duration_min = normalized.get("duration_minutes", 0)
    duration_s = _duration_seconds(normalized)

    # Use Garmin-provided weighted power (normPower) when available
    wp = normalized.get("weighted_power")
    weighted_power = wp if wp else None

    load = _summary_load(sport_type, normalized, athlete_metrics, anchors, wp, avg_hr, avg_power, duration_s)
    zone_distribution = _summary_zone_distribution(avg_hr, anchors.lthr, hr_zones, duration_min)
    data_tier = _summary_data_tier(normalized, zone_distribution)

    # Missing anchors must degrade to an explicit estimate, not NULL.
    # This applies to HR-bearing partial rows as well as volume-only rows.
    load = _with_duration_fallback(load, normalized, sport_type)

    session_intent, interval_summary = _summary_label(
        sport_type, normalized, athlete_metrics, zone_sets, anchors, load, data_tier
    )
    session_intent = _with_ratio_basis(session_intent, load)
    load = _costed_on_the_curve(load, normalized, athlete_metrics, sport_type, weighted_power)
    return {
        "weighted_power": weighted_power,
        "load_score": load.load_score,
        "intensity_ratio": load.intensity_ratio,
        "zone_distribution": zone_distribution,
        "session_intent": session_intent,
        "interval_summary": interval_summary,
        # Use Garmin-provided peak powers from normalize when available
        "peak_power_5s": normalized.get("peak_power_5s"),
        "peak_power_1min": normalized.get("peak_power_1min"),
        "peak_power_5min": normalized.get("peak_power_5min"),
        "peak_power_20min": normalized.get("peak_power_20min"),
        "peak_efforts": [],
        "load_basis": load.load_basis,
        "hr_load_score": load.hr_load_score,
        "hr_load_model": load.hr_load_model,
        "data_tier": data_tier,
    }


def _summary_load(
    sport_type: SportType,
    normalized: dict,
    athlete_metrics: dict,
    anchors: _Anchors,
    wp: int | None,
    avg_hr: int | None,
    avg_power: int | None,
    duration_s: float,
) -> _Load:
    """The summary path's load, its basis and HR model, and the whole-session ratio (no duration fallback yet)."""
    lthr, ftp, resting_hr = anchors.lthr, anchors.ftp, anchors.resting_hr
    hr_max, hr_model = anchors.hr_max, anchors.hr_model
    ladder = _unscored_load()
    intensity_ratio = intensity_ratio_basis = None
    # Load keeps its precedence — runs: grade-adjusted pace first, then
    # HR, with the HR figure kept beside it (D3, `_apply_run_load`); never
    # cycling FTP; swims: the flat rate on the full time — every branch records
    # the `load_basis` it took, and the ONE whole-session intensity ratio is
    # decided separately (`_whole_session_intensity_ratio`), the same rule
    # as the stream path.
    if sport_type == SportType.RUN:
        threshold_speed = athlete_metrics.get("threshold_speed")
        avg_speed = _summary_speed_ms(normalized)
        hr_load = (
            summary_hr_load_score(avg_hr, lthr, resting_hr, duration_s, model=hr_model, hr_max=hr_max)
            if avg_hr and lthr and lthr > 0 and resting_hr is not None
            else None
        )
        _apply_run_load(ladder, _run_pace_load(normalized, avg_speed, threshold_speed), hr_load)
        intensity_ratio, intensity_ratio_basis = _whole_session_intensity_ratio(
            sport_type, output=avg_speed, output_basis=RATIO_BASIS_SPEED, output_threshold=threshold_speed,
            avg_hr=avg_hr, lthr=lthr,
        )
    elif sport_type == SportType.BIKE:
        # Garmin's NP when the summary carries it, else average power.
        output_power = wp or avg_power
        if output_power and ftp and ftp > 0:
            ir = output_power / ftp
            ladder["load_score"] = round(tss(duration_s / 3600, ir), 1)
            ladder["load_basis"] = LoadBasis.POWER
        elif avg_hr and lthr and lthr > 0 and resting_hr is not None:
            # Single-value HR load: the average HR held for the whole duration
            hr_load = summary_hr_load_score(
                avg_hr, lthr, resting_hr, duration_s, model=hr_model, hr_max=hr_max
            )
            if hr_load is not None:
                ladder["load_score"] = hr_load
                ladder["load_basis"] = LoadBasis.HR
        intensity_ratio, intensity_ratio_basis = _whole_session_intensity_ratio(
            sport_type, output=output_power, output_basis=RATIO_BASIS_NP if wp else RATIO_BASIS_AVG_POWER,
            output_threshold=ftp, avg_hr=avg_hr, lthr=lthr,
        )
    elif sport_type == SportType.SWIM:
        # 398 of 409 archive swims arrive here (one lap, no stream); the
        # intensity ratio stays None for swims.
        _apply_swim_load(ladder, normalized)
    _name_hr_model(ladder, hr_model)
    return _Load(**ladder, intensity_ratio=intensity_ratio, intensity_ratio_basis=intensity_ratio_basis)


def _summary_zone_distribution(
    avg_hr: int | None, lthr: float | int | None, hr_zones: list, duration_min: int
) -> dict | None:
    """The single-zone estimate: the whole duration in the zone of the average HR against the sport's LTHR."""
    # Zone distribution: the single-zone estimate on traen's zones, from the
    # average HR against the sport's LTHR. Garmin's own HR time in zone is the
    # watch's zones (by default % of HRmax) under the same names; it stays in
    # `garmin_hr_zones` and never stands in here, where every reader sums it
    # with sample-based minutes on traen's zones (BH-45).
    if avg_hr and lthr and lthr > 0:
        zone = _hr_to_zone(avg_hr, lthr, hr_zones)
        return {zone: float(duration_min)}
    return None


#: The data tier of an activity read from Garmin's summary alone with heart rate: its zone minutes are
#: its whole duration in its average's zone (:func:`_summary_zone_distribution`), which the dose's
#: intensity done counts apart (``traen.analytics.intensity_done``).
SUMMARY_HR_TIER = "partial"


def _summary_data_tier(normalized: dict, zone_distribution: dict | None) -> str:
    """:data:`SUMMARY_HR_TIER` for a summary that carries heart rate, else ``volume_only``."""
    # Determine tier early so we can skip classification for volume_only. Garmin's
    # zone table alone is HR data too, so it keeps the row `partial`.
    if normalized.get("avg_hr") or zone_distribution or normalized.get("garmin_hr_zones"):
        return SUMMARY_HR_TIER
    return "volume_only"


def _summary_label(
    sport_type: SportType,
    normalized: dict,
    athlete_metrics: dict,
    zone_sets: list | None,
    anchors: _Anchors,
    load: _Load,
    data_tier: str,
) -> tuple[dict, str]:
    """``(session_intent, interval_summary)`` from the summary: none on a volume-only row, else its label.

    A run or ride is labelled from its average heart rate against the sport's LTHR
    (``domain_classifier.classify_summary_average``, E-S153), and is ``unclassified`` without that
    zone, whatever load its output scored: a whole-session pace or power load is no zone reading
    (the 29b pre-review's Should 3). Any other row's label is the volume gate's on its reading
    (``_volume_gate_reading``: a swim's is its pace), and with no reading (a swim without a CSS or a
    distance, a strength session on the duration fallback) it is ``unclassified``: a label never
    rests on duration alone (E-S107, E-S156).
    """
    # Volume-only: skip classification entirely
    if data_tier == "volume_only":
        session_intent = {
            "primary": "unclassified",
            "secondary": None,
            "structure": None,
            "confidence": 0.0,
            "strain": None,
            "intensity_band_summary": None,
        }
        interval_summary = generate_title(
            sport_type=sport_type,
            duration_minutes=normalized["duration_minutes"],
            splits=[],
            session_intent=None,
            avg_power=normalized.get("avg_power"),
            avg_pace=normalized.get("avg_pace"),
        )
        return session_intent, interval_summary

    total_duration_s = normalized.get("duration_minutes", 0) * 60
    gate_reading = _volume_gate_reading(sport_type, load.load_score, load.load_basis, normalized, athlete_metrics)
    avg_hr = normalized.get("avg_hr")
    if sport_type in (SportType.RUN, SportType.BIKE):
        if avg_hr and anchors.lthr and anchors.lthr > 0:
            sport = _sport_to_resolver_key(sport_type)
            session_intent = classify_summary_average(
                avg_hr,
                hr_thresholds(sport, anchors.lthr),
                zones=_band_zones(zone_sets, sport, "heart_rate"),
                total_duration_s=total_duration_s,
                load_score=gate_reading,
                intensity_ratio=load.intensity_ratio,
            ).to_dict()
        else:
            session_intent = _unanchored_intent()
    elif gate_reading is not None:
        session_intent = classify_session(
            BoutDetectorResult(work_bouts=[], structure="continuous"),
            total_duration_s=total_duration_s,
            intensity_ratio=load.intensity_ratio,
            load_score=gate_reading,
        ).to_dict()
    else:
        session_intent = _unanchored_intent()
    interval_summary = generate_title(
        sport_type=sport_type,
        duration_minutes=normalized["duration_minutes"],
        splits=[],
        session_intent=session_intent,
        avg_power=normalized.get("avg_power"),
        avg_pace=normalized.get("avg_pace"),
    )
    return session_intent, interval_summary


class GarminTransformer(BaseTransformer):
    def transform(
        self,
        raw_data: dict,
        athlete_metrics: dict,
        fit_data: "FitData | None" = None,
        zone_sets: list | None = None,
        detail_data: dict | None = None,
        weather_data: dict | None = None,
    ) -> TransformerResult:
        """The base pipeline over the listing with its gaps filled from the detail payload
        (``_listing_with_detail``)."""
        return super().transform(
            _listing_with_detail(raw_data, detail_data),
            athlete_metrics,
            fit_data,
            zone_sets=zone_sets,
            detail_data=detail_data,
            weather_data=weather_data,
        )

    def normalize(self, raw_data: dict) -> dict:
        activity_type_dto = raw_data.get("activityType") or {}
        type_key = activity_type_dto.get("typeKey", "other")
        activity_type, type_key_unmapped = sport_of_type(activity_type_dto)

        duration_seconds = raw_data.get("duration", 0)
        # Half up, floor(x + 0.5): Python's round goes half to even and stored 60:30 as 60 min,
        # inside the volume gate's 60 min recovery cap (science pre-review 29b, Should 10).
        duration_minutes = math.floor(duration_seconds / 60 + 0.5)

        distance_m = raw_data.get("distance")
        distance_km = round(distance_m / 1000, 2) if distance_m else None

        started_at = parse_start_time_gmt(raw_data["startTimeGMT"])

        # Rounded, not truncated: 145.7 bpm is 146 (BH-71).
        avg_hr = round(raw_data["averageHR"]) if raw_data.get("averageHR") else None
        max_hr = round(raw_data["maxHR"]) if raw_data.get("maxHR") else None
        # Garmin API sends "avgPower", not "averagePower"
        avg_power = int(raw_data["avgPower"]) if raw_data.get("avgPower") else None
        weighted_power = int(raw_data["normPower"]) if raw_data.get("normPower") else None

        # Extract peak powers from Garmin summary when available (avoids needing FIT parse)
        peak_power_5s = int(raw_data["maxAvgPower_5"]) if raw_data.get("maxAvgPower_5") else None
        peak_power_1min = int(raw_data["maxAvgPower_60"]) if raw_data.get("maxAvgPower_60") else None
        peak_power_5min = int(raw_data["maxAvgPower_300"]) if raw_data.get("maxAvgPower_300") else None
        peak_power_20min = int(raw_data["maxAvgPower_1200"]) if raw_data.get("maxAvgPower_1200") else None

        # A pool swim's pace is over the time it swam, its moving time when shorter than the timer
        # (`_swum_seconds`, E-S175); a run's and any other swim's over its timer.
        swum_seconds = (
            _swum_seconds(type_key, float(duration_seconds), _num(raw_data, "movingDuration"))
            if activity_type == SportType.SWIM else None
        )
        avg_pace = (
            pace_per_km(swum_seconds or duration_seconds, distance_m)
            if activity_type in (SportType.RUN, SportType.SWIM) else None
        )

        # Garmin's HR time-in-zone (seconds per zone) when available. These are the
        # watch's OWN zones (by default % of HRmax), not traen's on the sport's LTHR, so
        # they are kept as ``garmin_hr_zones`` and never stand in for
        # ``zone_distribution`` (BH-45).
        hr_time_in_zones = {}
        for z in range(1, 6):
            key = f"hrTimeInZone_{z}"
            if raw_data.get(key) and raw_data[key] > 0:
                hr_time_in_zones[f"Z{z}"] = round(raw_data[key] / 60, 1)  # seconds → minutes

        # `indoor` means "no outdoor environment" — the readers' NOT_OUTDOOR,
        # decided from the same canonical set (`environment/resolve.py` reads it
        # too). A private two-key list here missed every Zwift `virtual_ride`.
        conditions = {"indoor": True} if type_key in NOT_OUTDOOR_TYPE_KEYS else None

        # Rich Garmin-native stats; garmin_hr_zones is the one home of the TIZ dict.
        rich = _extract_rich_summary(raw_data, activity_type, type_key)
        rich["garmin_hr_zones"] = hr_time_in_zones if hr_time_in_zones else None

        title = raw_data.get("activityName")
        if isinstance(title, str):
            title = title.strip()[:120] or None
        else:
            title = None

        return {
            **rich,
            "activity_type": activity_type,
            "started_at": started_at,
            "duration_seconds": float(duration_seconds),
            # A swim's pace clock (`_swum_seconds`), read again by its speed bound; None off a swim.
            "swum_seconds": swum_seconds,
            # Wall clock, pauses in: read by a swim's load alone (`_apply_swim_load`).
            "elapsed_seconds": _num(raw_data, "elapsedDuration"),
            "duration_minutes": duration_minutes,
            "title": title,
            "distance_km": distance_km,
            # Unrounded metres beside the 2-decimal km, for the summary's speed
            # (10 m of km rounding is 2.5 % of a 400 m effort).
            "distance_m": float(distance_m) if distance_m else None,
            "avg_hr": avg_hr,
            "max_hr": max_hr,
            "avg_power": avg_power,
            "weighted_power": weighted_power,
            "avg_pace": avg_pace,
            "peak_power_5s": peak_power_5s,
            "peak_power_1min": peak_power_1min,
            "peak_power_5min": peak_power_5min,
            "peak_power_20min": peak_power_20min,
            "conditions": conditions,
            "type_key_unmapped": type_key_unmapped,
            "multisport_listing": raw_data.get("parentId") is not None or type_key == MULTISPORT_TYPE_KEY,
        }

    def normalize_extras(self, detail_data: dict | None, weather_data: dict | None) -> dict:
        sdto = (detail_data or {}).get("summaryDTO") or {}
        feel = sdto.get("directWorkoutFeel")
        rpe = sdto.get("directWorkoutRpe")
        return {
            "feel": int(feel) if isinstance(feel, (int, float)) else None,
            "workout_rpe": int(rpe) if isinstance(rpe, (int, float)) else None,
            "weather": _convert_weather(weather_data),
        }

    def compute(
        self,
        normalized: dict,
        athlete_metrics: dict,
        fit_data: "FitData | None" = None,
        zone_sets: list | None = None,
    ) -> dict:
        """The pipeline: the sport's anchors and zones, then the stream path (a FIT with records) or the
        summary path, each the run of its named steps (the section above this class). A field neither
        path derives keeps :func:`_blank_result`'s value."""
        result = _blank_result()
        if fit_data is not None:
            result["hr_source"] = classify_hr_source(fit_data)
            # Read by `flag()`'s multisport guard (MULTISPORT_TYPE_KEY) and its clock-jump flag.
            result["fit_session_count"] = fit_data.session_count
            result["clock_jump_s"] = fit_data.clock_jump_s

        sport_type = normalized["activity_type"]
        anchors = _load_anchors(sport_type, athlete_metrics)
        hr_zones, power_zones = _sport_zone_tables(zone_sets, sport_type)

        if fit_data and fit_data.records:
            # --- Stream-based computation (deep window activities) ---
            result.update(
                _from_stream(
                    normalized, athlete_metrics, fit_data, zone_sets, sport_type, anchors, hr_zones, power_zones,
                )
            )
        else:
            # --- Summary-only computation (historical or FIT parse failure) ---
            result.update(_from_summary(normalized, athlete_metrics, zone_sets, sport_type, anchors, hr_zones))
        return result

    def flag(self, normalized: dict, computed: dict) -> list[str]:
        anomalies = []

        # A run the strap measured part of has a heart rate, with its minutes beside it (`strap_hr`).
        strap = computed.get("strap_hr")
        if (strap["measured_s"] == 0) if strap is not None else normalized.get("avg_hr") is None:
            anomalies.append("missing_hr_data")

        # A type key the map does not hold: scored by its Garmin parent's sport, or as
        # `other`, and named so a new key is seen (BH-39).
        if normalized.get("type_key_unmapped"):
            anomalies.append("unmapped_type_key")

        # A multisport FIT, leg or parent, transformed whole (MULTISPORT_TYPE_KEY, BH-40).
        if normalized.get("multisport_listing") or (computed.get("fit_session_count") or 1) > 1:
            anomalies.append("multisport_fit")

        # A forward jump of the watch's clock, which the parser cut out of the timeline
        # (`FitData.clock_jump_s`): the load and zones are the recorded seconds', but every
        # record, lap and length after the jump was moved back to close it, so the row says
        # so (BH-07). Whether it blocks threshold evidence is `BLOCKING_ANOMALIES`' call.
        if (computed.get("clock_jump_s") or 0) > 0:
            anomalies.append("clock_jump")

        if normalized.get("duration_minutes", 0) < 5:
            anomalies.append("suspiciously_short_activity")

        if normalized.get("distance_km") and normalized.get("duration_minutes"):
            speed_kmh = normalized["distance_km"] / (normalized["duration_minutes"] / 60)
            if normalized["activity_type"] == SportType.RUN and speed_kmh > 25:
                anomalies.append("unrealistic_speed")
            if normalized["activity_type"] == SportType.BIKE and speed_kmh > 80:
                anomalies.append("unrealistic_speed")
        if normalized["activity_type"] == SportType.SWIM and _swim_too_fast(normalized):
            anomalies.append("unrealistic_speed")

        if computed.get("power_spikes_detected"):
            anomalies.append("power_spikes")

        if computed.get("hr_dropouts_detected"):
            anomalies.append("hr_dropouts")

        # A normalised power below the average power is impossible over the
        # same samples (a fourth-power mean never undercuts the arithmetic
        # mean); Garmin's pair does it when its average excludes zero-power
        # samples (the "data averaging" setting) or on a paused ride. Flagged
        # whether it is the stored NP (summary-only rows keep it) or the
        # rejected Garmin value behind a stream NP.
        avg_power = normalized.get("avg_power")
        if avg_power:
            for np_value in (normalized.get("weighted_power"), computed.get("weighted_power")):
                if np_value is not None and np_value < avg_power:
                    anomalies.append("np_below_avg")
                    break

        return anomalies
