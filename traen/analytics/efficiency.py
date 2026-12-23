"""Session efficiency signals — EF, decoupling exposure, and RPE-vs-output.

One implementation read by BOTH the dashboard (``perf.efficiency``) and the MCP
surface (``activity_detail`` / ``week_review``). These are descriptive
signals in both directions: a rising perceived cost for the output produced
reads as overreach, a falling one as headroom — neither authorizes a training
change alone (the ACWR/TSB stance extends to every signal here).

Efficiency factor (EF) is sport-specific output per heartbeat and is only
meaningful within one sport: bike = weighted power / avg HR, run = speed (m/s)
/ avg HR. Swim HR is unreliable in water and strength has no continuous
output, so both yield None.

RPE-vs-output reads the one RPE module's session table the other way
(:func:`traen.rpe.expected_session_rpe`, Friel's RPE → TSS per hour): from the
executed intensity (``ActivityResult.intensity_ratio``, output vs threshold) we
derive the session RPE that intensity would normally cost, and compare with what
the athlete reported. The reported side is :func:`resolve_effort`, the one
resolution every published read takes; the watch's own rating lowers confidence.
Friel's table is read by Coggan's IF (NP over FTP), so an expected RPE reads only a
ratio whose stored basis is NP over FTP (:func:`intensity_ratio_basis`, E-S161, E-S168).
Average power over FTP reads the IF low (on the same samples AP ≤ NP: at VI 1.10 a point
of RPE). A run's speed ratio is an IF in rTSS's sense (E-S167), but no sourced mapping reads
it as a session RPE on the athlete's scale: read directly, the table expected an easy run about
two points above what was rated, and a mapping onto the power scale read it about one point
below what was rated, either one a false signal to a trend that reads the median against a
band. So a run has no expected RPE and no delta (E-S168).
An HR fraction sits above the matching output fraction at easy and moderate
intensity, and read as an IF it leans every delta towards headroom (bug hunt BH-43,
E-S142). A row transformed before the basis was stored reads by its work basis
until the retransform.
Garmin ``feel`` is deliberately NOT a fallback: it stores directWorkoutFeel on
a 0-100 wellbeing scale (higher = felt better) — a different construct with
the opposite direction, not an effort rating (PR #49 review finding).

**The EF trend is intensity-matched (audit 2.9).** EF rises with intensity —
intervals read artificially high (HR lags the work), recoveries and warm-ups
drag it down — so a median over every session tracked the week's session mix,
not aerobic fitness: a week of intervals read higher against an easy base.
Both sides of the week-vs-baseline comparison are now restricted to STEADY
AEROBIC sessions (:func:`steady_aerobic_session`): the bout detector read one
continuous effort, at least ``_EF_MIN_STEADY_MINUTES`` long, with the
whole-session ``intensity_ratio`` inside the aerobic band for the ratio's own basis
(``_AEROBIC_IR_WINDOW``, :func:`intensity_ratio_basis`); runs use Garmin's
grade-adjusted speed when the row stores one. A session's own ``efficiency_factor``
is the figure the trend would use for it, on the same basis, and ``ef_basis`` names
that basis (BH-75): the two used to differ, unstated, on every run with a
grade-adjusted speed. Its agent view also says whether the session enters the
trend. Fewer than ``_MIN_TREND_SESSIONS`` qualifying sessions on a side reads
``insufficient_steady_sessions``, never a trend. The trend's words are ``higher``, ``lower`` and
``stable`` (:data:`EfTrend`; the stable band per sport, ``_EF_STABLE_BAND``, E-S88), and each side
carries the medians of what else moves EF: its sessions' RPE and feel (:func:`resolve_effort`), their
speed or power ratio (the intensity ratio on the sport's output basis, ``_OUTPUT_BASIS``) and their
minutes (WORKLOG D235, E-S219). The easy runs' HR at pace (``traen.analytics.hr_at_pace``) is the run
reading that takes the pace mix out.

**Decoupling has a per-sport basis (audit 2.10).** The stored column keeps its
name, ``hr_pace_decoupling``, but holds Friel's (EF1 − EF2) / EF1 drift of speed per
heartbeat on a run and of power per heartbeat (Pw:Hr) on a ride (E-S160) — both over
the continuous work portion only, None on structured sessions and swims, and None for
an athlete with no threshold on file for the sport. The transformer writes the basis
into ``session_intent.decoupling_basis`` beside the figure. Every reader takes the
figure from :func:`decoupling_pct` and its basis from :func:`decoupling_basis`: a run
written before item 29b holds the cost ratio EF1/EF2 − 1 (basis ``"hr_speed"`` or
none), which :func:`decoupling_pct` converts exactly, so a window of runs never mixes
the two formulas; a ride figure with NO basis is a pre-change whole-session HR:speed
value (every ride transformed before 2026-09-03, until a ``db retransform``).
"""

from __future__ import annotations

import datetime
import statistics
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.environment import ObservedConditions, resolve_activity_conditions
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.rpe import expected_session_rpe
from traen.schemas.session_report import InternalLoad
from traen.schemas.strap_hr import strap_hr_of
from traen.transformers.domain_classifier import (
    DECOUPLING_BASIS_POWER_HR,
    DECOUPLING_BASIS_SPEED_HR,
    RATIO_BASIS_HR,
    RATIO_BASIS_NP,
    RATIO_BASIS_SPEED,
)
from traen.zone_defaults import BIKE_POWER_DEFAULTS, RUN_HR_DEFAULTS, RUN_PACE_DEFAULTS

# Product heuristic with no source (E-S08): a |median rpe_delta| ≥ 0.75 over the window reads as
# directional; inside it, reporting noise. Untuned.
RPE_DELTA_BAND = 0.75
# The week's EF median against its baseline's reads as stable inside a band per sport, set from the run-to-run
# noise measured on one athlete (E-S88): the 95th percentile of |ratio - 1| between the medians of 3 and of 10
# steady aerobic sessions drawn at random from the same pool, 4.9 % for runs and 8.3 % for rides on the 12-10
# snapshot. So a 3-session week reads higher or lower when its median lies beyond what drawing alone moves a
# median of so few that far in 95 of 100 draws: a heuristic on one athlete's sessions, not a sourced value. The
# ±2 % it replaces was passed on noise alone in 48 % of such draws for runs and 65 % for rides (E-S88).
#
# Gap 13 looked at the "heat" clause of the earlier band's comment (day-to-day EF noise from route, heat and drift)
# and concluded it cannot be checked here. Comparing uncontrolled sessions across years — different fitness,
# season, phase, route, and filtering only on `intensity_ratio` — does not estimate a temperature effect, so the
# archive can neither size one nor rule one out. (The descriptive spread it does produce, +1.7 % from the coldest
# band to the hottest, is a summary of confounded sessions and is NOT an effect estimate; an earlier version of
# this comment used it as one.)
#
# The retired heat-conditioned doctrine stated the effect itself is well supported: internal load rises for the
# same external pace and self-paced output drops. So nothing is adjusted for it and the conditions are REPORTED
# beside the comparison — not because the effect is small, but because nothing here can identify it, and a
# correction fitted to noise is worse than none.
#: A run's week-vs-baseline EF band: ±5 %, the measured 4.9 % rounded (E-S88; the comment above).
_EF_STABLE_BAND_RUN = 0.05
#: A ride's week-vs-baseline EF band: ±8 %, the measured 8.3 % rounded (E-S88; the comment above).
_EF_STABLE_BAND_BIKE = 0.08
#: Each sport's band, by the sport's value.
_EF_STABLE_BAND = {"run": _EF_STABLE_BAND_RUN, "bike": _EF_STABLE_BAND_BIKE}

_MIN_TREND_SESSIONS = 3
_EF_BASELINE_WEEKS = 8
_RPE_TREND_DAYS = 21

# The EF-trend cohort (audit 2.9; §6 item 3 puts the standard at "steady
# aerobic sessions only, >= 30-45 min continuous"). 30 rather than 45: EF is a
# whole-session MEAN, not a drift, so the settling transient that makes a short
# session unrepresentative is a fixed ~5-10 min cost and stays under a third of
# a 30 min session — and the trend needs `_MIN_TREND_SESSIONS` on EACH side, so
# a 45 min bar would leave the week side empty for an athlete whose aerobic
# sessions run 35-50 min. Readers that judge drift, not a mean, read the stored
# decoupling, which exists only above the writer's floor of paired work
# (`transformers.domain_classifier.DECOUPLING_MIN_PAIRS_PER_HALF`).
_EF_MIN_STEADY_MINUTES = 30


def _zone_bounds(table: list[dict], name: str) -> tuple[float, float]:
    zone = next(z for z in table if z["name"] == name)
    return float(zone["lower"]), float(zone["upper"])


# Below this share of LTHR an HR-based session is a recovery jog, where the HR
# intercept depresses EF for reasons that are not fitness. Friel's Z1 is
# "recovery" all the way down, so the floor is a product heuristic, not a zone.
_HR_RECOVERY_FLOOR = 0.75

# The aerobic window per intensity-ratio basis (`intensity_ratio_basis`) — where EF
# is a fitness signal rather than a function of the day's intensity. `intensity_ratio`
# is one whole-session figure, so the window is read off the same zone tables the
# dashboard draws:
#   np/ftp                     Coggan Z2 on NP/FTP                  (BIKE_POWER_DEFAULTS)
#   avg_speed/threshold_speed  Friel run-pace Z2 on speed/threshold (RUN_PACE_DEFAULTS)
#   avg_hr/lthr_run, _bike     the recovery floor up to the 0.90 tempo split both HR
#                              tables share                         (RUN_HR_DEFAULTS Z3 lower)
# A summary ride's average power over FTP has none: no summary row qualifies.
_HR_AEROBIC_WINDOW = (_HR_RECOVERY_FLOOR, _zone_bounds(RUN_HR_DEFAULTS, "Z3")[0])
_AEROBIC_IR_WINDOW: dict[str, tuple[float, float]] = {
    RATIO_BASIS_NP: _zone_bounds(BIKE_POWER_DEFAULTS, "Z2"),
    RATIO_BASIS_SPEED: _zone_bounds(RUN_PACE_DEFAULTS, "Z2"),
    **dict.fromkeys(RATIO_BASIS_HR.values(), _HR_AEROBIC_WINDOW),
}
# E-S142's reading of a ratio stored without its basis (every row transformed before
# item 29d, until the retransform): the metric half of `session_intent.work_intensity_basis`
# ("avg_power/ftp", "avg_speed/threshold_speed", "avg_hr/lthr_run", ...), the metric the
# bout detector OBSERVED on the stream, whose precedence the stream's whole-session ratio
# followed (output over its threshold when the output exists, else HR/LTHR; a ride's
# output being its NP). `upper_boundary_source` alone would mislabel an anchor on file
# whose stream is not (an FTP athlete on a bike without a meter, a treadmill run without
# speed): there the ratio is an HR ratio. Summary rows and rows with no anchor carry no
# work basis, so an older one has no known basis.
_LEGACY_BASIS_FOR_WORK_METRIC: dict[str, str] = {"avg_power": RATIO_BASIS_NP, "avg_speed": RATIO_BASIS_SPEED}
#: The basis a ratio reads as Coggan's IF (NP over FTP), which Friel's table is read by, on
#: (E-S161): an expected RPE needs it. Never average power over FTP (on the same samples
#: AP ≤ NP, so it reads the IF low), an HR ratio (E-S142), or a run's speed over threshold
#: speed, an IF in rTSS's sense that no sourced mapping reads as a session RPE (E-S168).
_IF_BASES = frozenset({RATIO_BASIS_NP})

#: Where a session's effort rating, or its feel, came from (OD-1, the owner's decision
#: in the 2026-10 pipeline bug hunt): ``athlete`` is the post-session record, the
#: athlete's deliberate statement in traen; ``athlete_log`` is a self-reported
#: activity's own log (an import, or a log written before its record), or that log's
#: rating carried onto the recording that superseded it while no record exists;
#: ``watch`` is the device's post-activity prompt.
EffortSource = Literal["athlete", "athlete_log", "watch"]
Confidence = Literal["high", "medium", "insufficient_data"]
_RPE_CONFIDENCE: dict[str, Confidence] = {"athlete": "high", "athlete_log": "high", "watch": "medium"}
DecouplingBasis = Literal["speed_hr", "power_hr"]
#: The basis a run's figure carried before item 29b: the cost ratio
#: (HR/speed)_h2 / (HR/speed)_h1 − 1. Read (:func:`decoupling_pct`), never written.
_LEGACY_RUN_DECOUPLING_BASIS = "hr_speed"
#: What a session's ``efficiency_factor`` is output OF: a ride's weighted power, or a
#: run's speed — Garmin's grade-adjusted figure when stored, else the raw speed.
EfBasis = Literal["weighted_power", "grade_adjusted_speed", "raw_speed"]
#: The week's EF median against its baseline's, in words that name the direction and not its meaning: a higher
#: EF can be fitness or overload, a lower one heat, illness, a break or a block not absorbed (E-S219; WORKLOG D235).
EfTrend = Literal["higher", "stable", "lower", "insufficient_steady_sessions"]


def _stored_decoupling_basis(a: ActivityResult) -> str | None:
    intent = a.session_intent if isinstance(a.session_intent, dict) else {}
    return intent.get("decoupling_basis")


def decoupling_basis(a: ActivityResult) -> DecouplingBasis | None:
    """What the figure :func:`decoupling_pct` serves for this row IS (audit 2.10), or None.

    A run is ``speed_hr`` whenever :func:`decoupling_pct` serves a figure — raw speed
    per heartbeat, blind to gradient, so the grade caveat applies — because that is the
    formula it serves every run's figure on, an older row's converted. A ride is
    ``power_hr`` (power per heartbeat, which terrain does not confound) ONLY when the
    stored key says so: a ride figure with no basis was written before the basis existed
    and is a whole-session HR:speed value (-100 … +290 % in the archive), which must not
    be served as a confident Pw:Hr drift — retransform pending. Every other sport, and
    every row without a served figure, is None.
    """
    if a.hr_pace_decoupling is None:
        return None
    sport = a.sport_type.value
    if sport == "run":
        return DECOUPLING_BASIS_SPEED_HR if decoupling_pct(a) is not None else None
    if sport == "bike":
        return DECOUPLING_BASIS_POWER_HR if _stored_decoupling_basis(a) == DECOUPLING_BASIS_POWER_HR else None
    return None


def decoupling_pct(a: ActivityResult) -> float | None:
    """This row's aerobic decoupling in percent, on the formula the transformer writes today:
    (EF1 − EF2) / EF1 × 100 (E-S160). The one reader of the stored ``hr_pace_decoupling``.

    A run written before item 29b (its basis ``"hr_speed"``, or none) stored the cost ratio
    X = EF1/EF2 − 1 in percent, which reads 5.26 at Friel's 5.00. It is converted exactly,
    100·X / (100 + X), so the 28-day flag window and every served figure read one formula
    until the retransform rewrites the row. A run under any other basis is no figure this
    formula knows, and reads None. Any other sport's figure is returned as stored.
    """
    value = a.hr_pace_decoupling
    if value is None:
        return None
    if a.sport_type.value != "run":
        return value
    basis = _stored_decoupling_basis(a)
    if basis == DECOUPLING_BASIS_SPEED_HR:
        return value
    if basis is None or basis == _LEGACY_RUN_DECOUPLING_BASIS:
        # EF1/EF2 > 0, so a stored cost ratio is above -100 %; a value that is not is no ratio.
        return round(100 * value / (100 + value), 2) if value > -100 else None
    return None


def served_session_intent(a: ActivityResult) -> dict | None:
    """The stored ``session_intent`` as a reader serves it whole (the dashboard's raw-data
    panel): a copy whose ``decoupling_basis`` is :func:`decoupling_basis` and whose
    ``intensity_ratio_basis`` is :func:`intensity_ratio_basis`, the bases of the figures
    served beside them, each present only when it is not None. A run written before item
    29b stores ``"hr_speed"`` (or nothing) beside a figure served converted to ``speed_hr``;
    a row written before item 29d stores no ratio basis, and is served the one it reads by.
    """
    if not isinstance(a.session_intent, dict):
        return a.session_intent
    served = {
        key: value for key, value in a.session_intent.items()
        if key not in ("decoupling_basis", "intensity_ratio_basis")
    }
    if (basis := decoupling_basis(a)) is not None:
        served["decoupling_basis"] = basis
    if (ratio_basis := intensity_ratio_basis(a)) is not None:
        served["intensity_ratio_basis"] = ratio_basis
    return served


def _run_seconds(a: ActivityResult) -> float | None:
    """The clock a run's raw speed is taken over: Garmin's moving time when stored, else
    the timer. The timer is stored in WHOLE minutes (``duration_minutes``), which on a
    30:29 run is 1.6 % of the speed, against the EF trend's stable band (±2 % when BH-75
    found it, ±5 % since, ``_EF_STABLE_BAND_RUN``); the moving time is unrounded seconds,
    the clock the overview's EF reads too."""
    if a.moving_duration_s and a.moving_duration_s > 0:
        return float(a.moving_duration_s)
    if a.duration_minutes and a.duration_minutes > 0:
        return a.duration_minutes * 60.0
    return None


def run_speed(a: ActivityResult) -> float | None:
    """A run's raw average speed in m/s: its distance over :func:`_run_seconds`; None without both. The one
    reading of it, for the run EF and the easy runs' HR at pace (``traen.analytics.hr_at_pace``)."""
    seconds = _run_seconds(a)
    if not a.distance_km or not seconds:
        return None
    return (a.distance_km * 1000.0) / seconds


def speed_beside_hr(a: ActivityResult, speed: float) -> float:
    """A run's average ``speed`` over the seconds its average HR was measured in: itself, but for a run the strap
    measured part of (``StrapHr.speed_ratio``). HR of one stretch over the speed of the whole run is no pair: with a
    slow start lost to a dry strap it reads the run as less efficient than it was (E-S287)."""
    strap = strap_hr_of(a.strap_hr)
    return speed if strap is None or strap.speed_ratio is None else speed * strap.speed_ratio


def efficiency_factor(a: ActivityResult) -> float | None:
    """Sport-specific EF for one activity; None when not derivable.

    Bike: weighted power / avg HR. Run: raw speed (m/s, :func:`run_speed`) / avg HR, both over the
    seconds the HR was measured in (:func:`speed_beside_hr`). Other
    sports: None (swim HR is unreliable in water; strength has no continuous output).
    """
    if not a.avg_hr or a.avg_hr <= 0:
        return None
    sport = a.sport_type.value
    if sport == "bike":
        if not a.weighted_power:
            return None
        return a.weighted_power / a.avg_hr
    if sport == "run":
        speed_mps = run_speed(a)
        return None if speed_mps is None else speed_beside_hr(a, speed_mps) / a.avg_hr
    return None


def trend_efficiency_factor(a: ActivityResult) -> tuple[float, bool] | None:
    """``(EF for the week trend, grade-adjusted)`` for one activity.

    A run uses Garmin's ``avg_grade_adjusted_speed_ms`` when the row stores
    one (the standard asks for grade-adjusted pace; it exists on a minority of
    runs and nothing here can derive it — see validity/grade.py), else the raw
    speed the per-session figure uses, with the grade caveat that implies.
    Bikes are :func:`efficiency_factor` unchanged.
    """
    if a.sport_type.value == "run" and a.avg_grade_adjusted_speed_ms and a.avg_hr and a.avg_hr > 0:
        return speed_beside_hr(a, a.avg_grade_adjusted_speed_ms) / a.avg_hr, True
    ef = efficiency_factor(a)
    return None if ef is None else (ef, False)


def intensity_ratio_basis(a: ActivityResult) -> str | None:
    """What the stored ``intensity_ratio`` IS (``domain_classifier.RATIO_BASIS_*``), or None:
    the one reader of its basis, for the expected RPE, the EF trend's aerobic window, the
    raw-data panel (:func:`served_session_intent`) and the overview's implied references.

    The transformer stores ``session_intent.intensity_ratio_basis`` beside every ratio
    (E-S161). A row transformed before it carries none and reads by E-S142's work-basis
    rule until the retransform (``_LEGACY_BASIS_FOR_WORK_METRIC``); reading only the key
    would take the expected RPE off every stream row not yet retransformed. A row with no
    ratio, or an older one with no work basis (a summary row), is None.
    """
    if a.intensity_ratio is None:
        return None
    intent = a.session_intent if isinstance(a.session_intent, dict) else {}
    if (stored := intent.get("intensity_ratio_basis")) is not None:
        return stored
    work_basis = intent.get("work_intensity_basis")
    if not isinstance(work_basis, str) or "/" not in work_basis:
        return None
    metric = work_basis.split("/", 1)[0]
    if metric == "avg_hr":
        return RATIO_BASIS_HR.get(a.sport_type.value)
    return _LEGACY_BASIS_FOR_WORK_METRIC.get(metric)


def steady_aerobic_session(a: ActivityResult) -> bool:
    """Whether this session enters the EF trend (audit 2.9; module docstring).

    Three gates, all read off the stored row: the bout detector's own verdict
    that this was ONE continuous effort (``session_intent.structure`` beside the
    work portion it measured, ``work_intensity_basis``: on a summary row or a row
    with no anchor, which the detector never saw, "continuous" is a placeholder), at
    least ``_EF_MIN_STEADY_MINUTES``, and the whole-session ``intensity_ratio`` inside
    ``_AEROBIC_IR_WINDOW`` for the ratio's own basis (:func:`intensity_ratio_basis`).
    """
    if not a.duration_minutes or a.duration_minutes < _EF_MIN_STEADY_MINUTES:
        return False
    intent = a.session_intent if isinstance(a.session_intent, dict) else {}
    if intent.get("structure") != "continuous" or not intent.get("work_intensity_basis"):
        return False
    window = _AEROBIC_IR_WINDOW.get(intensity_ratio_basis(a))
    if window is None:
        return False
    low, high = window
    return low <= a.intensity_ratio < high


#: The manual transformer's stamp (``transformers/manual.py``), and the ONLY writer of it:
#: ``SyncService.derive`` sends every ``provider == "manual"`` raw, and no other, through
#: that transformer, while the Garmin transformer writes ``full``, ``partial`` or
#: ``volume_only``. So on the stored row this tier IS the provider, which the resolver
#: cannot otherwise see: the raw row is not loaded beside most of its callers.
_SELF_REPORTED_TIER = "manual"


def _self_reported(a: ActivityResult) -> bool:
    return a.data_tier == _SELF_REPORTED_TIER


def _feel_1_5(stored: int | None) -> int | None:
    """``ActivityResult.feel``'s 0-100 grid (Garmin's ``directWorkoutFeel`` in steps of
    25, and the manual 1-5 mapped onto it exactly) back on the athlete-facing 1-5 scale:
    the inverse of ``transformers.manual.FEEL_1_5_TO_0_100``, read from it rather than
    restated. None for a value off the grid, rather than a guess."""
    from traen.transformers.manual import FEEL_1_5_TO_0_100

    if stored is None:
        return None
    return {v: k for k, v in FEEL_1_5_TO_0_100.items()}.get(int(stored))


class ResolvedEffort(BaseModel):
    """One session's effort rating (1-10) and feel (1-5), each with its source.

    Built only by :func:`resolve_effort`. ``watch_rpe`` is the watch's own rating, on the
    same 1-10 scale, and only when it differs from ``rpe``: the athlete's correction wins
    the number and hides nothing (OD-1).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    rpe: float | None = None
    rpe_source: EffortSource | None = None
    watch_rpe: float | None = None
    feel: int | None = None
    feel_source: EffortSource | None = None


def resolve_effort(a: ActivityResult, report: SessionReport | None = None) -> ResolvedEffort:
    """The athlete's effort and feel for one session — THE resolution, for every reader.

    ``report`` is the raw's post-session record (``session_reports``, keyed on the raw
    row) when one exists, and every caller loads it — in bulk on a list
    (``reports_by_raw_id``, one query per page). ``None`` is a statement, "this raw holds
    no record", and rung 2 below rests on it: a caller that passes None without looking
    can read a device row's carried copy the athlete has since corrected or cleared. The
    RPE is the first of (OD-1):

    1. the record's ``session_rpe`` (``athlete``) — a deliberate statement in traen, often
       a correction, and the only rating of its own a device-synced session can carry;
    2. ``ActivityResult.rpe`` where it is the athlete's log (``athlete_log``): always on a
       SELF-REPORTED row, whose column is the log's own rating (mirrored from its record),
       and on a DEVICE row only while its raw holds NO record. The Garmin transformer
       never writes the column, so on a device row it is the rating of a self-report the
       sync superseded, carried onto the recording (``strength_capture.apply_strength_capture``).
       With no record anywhere (an import, a log written without one) that copy is the
       only home the athlete's rating has, and it must survive the supersession. Once a
       record exists, even one the athlete cleared, the record is their account and the
       copy is stale: it would re-assert a rating they withdrew (bug hunt BH-11);
    3. the watch's ``workout_rpe``, stored as CR10 × 10, so ÷ 10 (``watch``).

    The feel resolves the same way: the record's 1-5 ``feel`` (``athlete``), else the
    column back on the 1-5 scale — ``athlete_log`` on a self-reported row, ``watch``
    otherwise. A feel carried onto a device row shares the column with the watch's and
    cannot be told from it, so it reads as ``watch`` (a known residual).

    Keep the order here: flipping it later is one edit in this function's two halves,
    and no reader may restate it. ``rpe-resolution`` (``scripts/harness/check_repo.py``)
    fails a published read that takes ``.workout_rpe`` or a row's ``.rpe`` itself. Feel
    is never an RPE fallback: a wellbeing scale, opposite in direction (module docstring).
    """
    rpe, rpe_source = reported_rpe(a, report)
    feel, feel_source = _resolved_feel(a, report)
    watch = a.workout_rpe / 10.0 if a.workout_rpe is not None else None
    return ResolvedEffort(
        rpe=rpe,
        rpe_source=rpe_source,
        watch_rpe=watch if watch is not None and watch != rpe else None,
        feel=feel,
        feel_source=feel_source,
    )


def effort_beyond_record(a: ActivityResult, report: SessionReport | None) -> dict[str, Any]:
    """The ratings :func:`resolve_effort` finds that the post-session record (``report``) does not
    hold, each named with its source: ``rpe`` and ``rpe_source`` where the record has no
    ``session_rpe`` (or there is no record), ``watch_rpe`` where the watch's figure differs from the
    rating that wins, and ``feel`` and ``feel_source`` where the record has no ``feel``. Empty when
    the record holds them all. What a read serves beside the record's own words:
    ``week_review(detail)``'s ``report`` (``execution.athlete_words``) and ``session_context``'s
    ``athlete_words``, so a run rated on the watch never reads as unrated (bug hunt BH-09)."""
    effort = resolve_effort(a, report)
    out: dict[str, Any] = {}
    if (report is None or report.session_rpe is None) and effort.rpe is not None:
        out |= {"rpe": effort.rpe, "rpe_source": effort.rpe_source}
    if effort.watch_rpe is not None:
        out["watch_rpe"] = effort.watch_rpe
    if (report is None or report.feel is None) and effort.feel is not None:
        out |= {"feel": effort.feel, "feel_source": effort.feel_source}
    return out


def watch_effort(a: ActivityResult, report: SessionReport | None) -> tuple[int | None, int | None]:
    """``(effort 1-10, feel 1-5)``: the watch's answers where they are what :func:`resolve_effort`
    reads while the record (``report``, the caller's load, as there) holds no answer of its own.

    The dashboard's post-session record shows these as its answers and asks only what is None
    here (WORKLOG D213: the owner rates every run on the watch, a ride or a swim rarely), so
    nothing is asked twice; an answer the athlete picks there is a record and outranks them.
    Both None on a self-reported row, whose columns are the athlete's log. The effort is None
    where rung 2 outranks the watch (a rating carried from a superseded self-report, no record
    yet; none on production on 12-02), and for a value off the watch's whole-number grid (CR10
    × 10 in steps of 10), rather than a guess, as :func:`_feel_1_5` treats the feel. A carried
    feel cannot be told from the watch's here either (the resolver's known residual)."""
    if _self_reported(a):
        return None, None
    stored = a.workout_rpe
    carried = report is None and a.rpe is not None
    on_grid = stored is not None and stored % 10 == 0 and 10 <= stored <= 100
    return (stored // 10 if on_grid and not carried else None), _feel_1_5(a.feel)


def reported_rpe(
    a: ActivityResult, report: SessionReport | None = None
) -> tuple[float | None, EffortSource | None]:
    """``(rpe, rpe_source)``: the RPE half of :func:`resolve_effort`, whose docstring is the
    rule — and the contract on ``report``, which the caller loads — for a reader that needs
    only the number (the maximality gate, the internal load, the dose). It reads no feel."""
    if report is not None and report.session_rpe is not None:
        return float(report.session_rpe), "athlete"
    # The tier is read only beside a record: a row loaded without `data_tier` lazy-loads it.
    if a.rpe is not None and (report is None or _self_reported(a)):
        return float(a.rpe), "athlete_log"
    if a.workout_rpe is not None:
        return a.workout_rpe / 10.0, "watch"
    return None, None


def _resolved_feel(a: ActivityResult, report: SessionReport | None) -> tuple[int | None, EffortSource | None]:
    """The feel half of :func:`resolve_effort`."""
    if report is not None and report.feel is not None:
        return int(report.feel), "athlete"
    if (stored := _feel_1_5(a.feel)) is not None:
        return stored, "athlete_log" if _self_reported(a) else "watch"
    return None, None


def internal_load(
    a: ActivityResult, report: "SessionReport | None" = None
) -> InternalLoad | None:
    """Session-RPE load — Foster's construct, computed on read and stored nowhere.

    Returns ``None`` when no effort rating resolves. It **replaces nothing**:
    ``load_score`` remains the spine of CTL/ATL/TSB, the forecast and
    plan comparison, and re-basing that on a field which exists for a handful of
    sessions would be a discontinuity dressed as an improvement. See
    :class:`InternalLoad` for what this number is and — at length — what it is not.
    """
    rpe_val, source = reported_rpe(a, report)
    if rpe_val is None or source is None or not a.duration_minutes:
        return None
    return InternalLoad(
        session_rpe=rpe_val,
        rpe_source=source,
        duration_minutes=a.duration_minutes,
        session_rpe_load=round(rpe_val * a.duration_minutes, 1),
    )


class SessionEfficiency(BaseModel):
    """The efficiency signals for one activity."""

    model_config = ConfigDict(extra="forbid")

    efficiency_factor: float | None = None
    ef_basis: EfBasis | None = None
    #: Whether THIS session is one the week_review EF trend medians
    #: (:func:`steady_aerobic_session`). Only set beside an EF, so a hard
    #: session's EF is never read against the trend; the rule itself lives in
    #: the `activity_detail` tool docstring, not in every payload.
    ef_trend_eligible: bool | None = None
    #: % drift over the continuous work portion (`decoupling_pct`); None on structured
    #: sessions, swims, and every session of an athlete with no threshold on file for the
    #: sport. `decoupling_basis` says what it is: speed per heartbeat on a run (grade-blind
    #: — read grade_context), Pw:Hr on a ride; a ride figure with NO basis is a
    #: pre-change whole-session HR:speed value (retransform pending).
    hr_pace_decoupling: float | None = None
    decoupling_basis: DecouplingBasis | None = None
    rpe_reported: float | None = None
    rpe_source: EffortSource | None = None
    rpe_expected: float | None = None
    rpe_delta: float | None = None  # reported − expected; + = costlier than output justifies
    confidence: Confidence = "insufficient_data"
    #: The conditions this session was performed in (gap 13), or the named reason
    #: there are none. Reported BESIDE the decoupling and the RPE delta, never
    #: folded into either: nothing here adjusts a number for the weather, and the
    #: spread measured over this archive (+1.7 %, confounded) is no effect estimate
    #: (the comment above `_EF_STABLE_BAND_RUN`).
    #:
    #: `None` only when the caller did not supply the activity's provenance —
    #: distinct from `ConditionsState.NOT_OUTDOOR`, which is an answer.
    conditions: ObservedConditions | None = None

    def agent_view(self) -> dict:
        """Token-efficient MCP shape — populated fields only.

        ``mode="json"`` is not cosmetic. `ConditionsState` is a `str` enum, so
        the plain dump leaves the ENUM OBJECT in the payload: JSON serialises it
        correctly, but `f"{state}"` renders `ConditionsState.OBSERVED` and any
        consumer that formats rather than serialises prints that. Gap 19 shipped
        exactly this as *"LegDiscipline.RUN leg"*, and gap 2 recorded the class —
        a correct model with a wrong string — four times before it.
        """
        view = self.model_dump(mode="json", exclude_none=True)
        if view.get("confidence") == "insufficient_data" and "rpe_reported" not in view:
            view.pop("confidence", None)  # EF/decoupling alone need no rpe confidence tag
        # Conditions are CONTEXT for an efficiency signal, not a signal. A block
        # holding nothing but the weather is not an efficiency block, and callers
        # collapse an empty one with `or None` — so conditions must not be what
        # keeps it alive, or every strength session acquires a block that reports
        # no efficiency and says so in thirty tokens.
        if set(view) <= {"conditions"}:
            return {}
        return view


def session_efficiency(
    a: ActivityResult,
    report: SessionReport | None = None,
    provenance: tuple | None = None,
) -> SessionEfficiency:
    """Assemble the per-session efficiency block from stored fields only.

    Passing the post-session record is what makes the athlete's own rating count on a
    DEVICE-synced session: a Garmin raw has no place for it, and the row's ``rpe``
    column (a superseded log's carried rating) is read there only while the raw holds no
    record — so a caller passes the record whenever one exists (:func:`resolve_effort`).

    An ``rpe_expected`` (and so an ``rpe_delta``) only on a ratio stored as Coggan's IF (NP over
    FTP), which Friel's table is read by (:func:`intensity_ratio_basis`); a run has neither (the
    module docstring says why, E-S168).

    ``provenance`` is ``(provider, activity_type_key, has_position)`` from
    ``db.scoped.activity_provenance_by_raw_id`` — passed in rather than queried,
    so this stays session-free. Omitting it leaves ``conditions`` unset rather
    than guessing a state: the activity type lives on the raw row and nothing on
    ``ActivityResult`` can stand in for it.
    """
    sport = a.sport_type.value
    ef: float | None = None
    ef_basis: EfBasis | None = None
    if (trend_ef := trend_efficiency_factor(a)) is not None:
        ef, grade_adjusted = trend_ef
        ef_basis = "weighted_power" if sport == "bike" else "grade_adjusted_speed" if grade_adjusted else "raw_speed"
    rpe_val, source = reported_rpe(a, report)
    exp: float | None = None
    delta: float | None = None
    confidence: Confidence = "insufficient_data"
    if rpe_val is not None and source is not None and intensity_ratio_basis(a) in _IF_BASES:
        exp = expected_session_rpe(a.intensity_ratio)
        delta = round(rpe_val - exp, 1)
        # The record and a self-report's own log are the same authored number, so
        # they share a tier; only the watch's prompt is demoted.
        confidence = _RPE_CONFIDENCE[source]
    return SessionEfficiency(
        efficiency_factor=round(ef, 3 if sport == "bike" else 4) if ef is not None else None,
        ef_basis=ef_basis,
        ef_trend_eligible=steady_aerobic_session(a) if ef is not None else None,
        hr_pace_decoupling=decoupling_pct(a),
        decoupling_basis=decoupling_basis(a),
        rpe_reported=rpe_val,
        rpe_source=source,
        rpe_expected=exp,
        rpe_delta=delta,
        confidence=confidence,
        conditions=_conditions(a, provenance),
    )


def _conditions(a: ActivityResult, provenance: tuple | None) -> ObservedConditions | None:
    if provenance is None:
        return None
    provider, type_key, has_gps = provenance
    return resolve_activity_conditions(
        type_key=type_key, provider=provider, weather=a.weather, has_gps=has_gps
    )


def _session_temp(a: ActivityResult, provenance: dict) -> tuple[float | None, bool]:
    """``(temperature, an outdoor environment existed)`` for one activity.

    The second half is the DENOMINATOR question and is why this returns a pair.
    A trainer session with no temperature is not a coverage failure — there was
    nothing to observe — while an outdoor one with no fix is. Collapsing the two
    is what makes a coverage figure meaningless (gap 3's rule that a dose
    carrying an RPE mean over 30 % of sessions is worse than one carrying none).
    """
    conditions = _conditions(a, provenance.get(a.raw_activity_id))
    if conditions is None:
        return None, False
    return conditions.temp_c, conditions.outdoor_expected


# ---------------------------------------------------------------------------
# Week-level summary (surfaced on week_review)
# ---------------------------------------------------------------------------


class SportEfficiencyWeek(BaseModel):
    """One sport's EF for the week against its trailing baseline.

    **The conditions of both sides travel with the comparison (gap 13).** This
    is an 8-week trailing baseline, so in a temperate climate it routinely spans
    a different season from the week being judged: measured against production,
    **74 of 243** of these comparisons for one athlete's running put a week
    against a baseline averaging more than 5 °C away, 20 of them more than 8 °C,
    and the widest is 13.6 °C. Nothing said so, and the stable band's own
    comment then named heat as one of the things it absorbs.

    Nothing is adjusted and no verdict changes. There is deliberately **no
    threshold and no note**: this archive cannot identify a temperature effect
    at all (see `_EF_STABLE_BAND_RUN`), so a cutoff saying "these conditions were
    too different" would be a constant with nothing behind it. The medians and
    their coverage are reported; the reader judges.

    **Both sides are the steady-aerobic cohort (audit 2.9).** `n_week` /
    `n_baseline` count the sessions that qualified
    (:func:`steady_aerobic_session`); `*_not_steady_n` are the EF-derivable
    sessions the rule excluded, so "no trend" is legible as "five runs, none
    steady" rather than as missing data; `*_gap_speed_n` say how many of
    the qualifying runs used Garmin's grade-adjusted speed (the rest are raw
    speed, with the grade caveat). The temperature fields describe the
    QUALIFYING cohort — the exact sessions the medians are over.
    """

    model_config = ConfigDict(extra="forbid")

    week_ef_median: float | None = None
    baseline_ef_median: float | None = None  # trailing complete weeks before this one
    baseline_weeks: int = _EF_BASELINE_WEEKS
    trend: EfTrend = "insufficient_steady_sessions"
    n_week: int = 0
    n_baseline: int = 0
    #: Each side's medians over the same cohort (WORKLOG D235): the RPE and the feel (1-5) where a session
    #: has one (:func:`resolve_effort`), the intensity ratio over the sessions on the sport's output basis
    #: (run speed/threshold speed, ride NP/FTP: ``_OUTPUT_BASIS``), and the minutes. None where no session
    #: of the side holds one.
    week_rpe_median: float | None = None
    baseline_rpe_median: float | None = None
    week_feel_median: float | None = None
    baseline_feel_median: float | None = None
    week_ratio_median: float | None = None
    baseline_ratio_median: float | None = None
    week_minutes_median: float | None = None
    baseline_minutes_median: float | None = None
    week_not_steady_n: int = 0
    baseline_not_steady_n: int = 0
    week_gap_speed_n: int = 0
    baseline_gap_speed_n: int = 0
    #: Median temperature of the sessions on each side, over those that record
    #: one. `None` when none does — never 0.0, which is a real temperature here.
    week_temp_c_median: float | None = None
    baseline_temp_c_median: float | None = None
    #: The share of OUTDOOR-ELIGIBLE sessions on each side that record a
    #: temperature. The denominator excludes indoor and manual sessions, on gap
    #: 9's fuelling-eligible precedent: scoring Zwift rides for missing weather
    #: reports a hole where nothing was ever observable. `None` when no session
    #: on that side was eligible at all, never 0.0.
    week_temp_described_share: float | None = None
    baseline_temp_described_share: float | None = None
    #: How many of the EF-contributing sessions had an outdoor environment at
    #: all. This is the share's DENOMINATOR, and it ships because the share
    #: alone cannot say how much of the comparison it speaks for: 1.0 over 1 of
    #: 10 sessions and 1.0 over 10 of 10 are different facts. Read it against
    #: `n_week` / `n_baseline`, which count the whole cohort.
    week_temp_eligible_n: int = 0
    baseline_temp_eligible_n: int = 0


class RpeOutputTrend(BaseModel):
    """Rolling RPE-vs-output direction for one sport.

    direction reads: above_expected = sessions cost more than their output
    justifies (overreach side); below_expected = less (headroom side). Both are
    corroborating signals, never sufficient alone.

    **The conditions travel with it (gap 13).** This is a 21-day rolling label,
    so in a temperate climate its window routinely spans a change of season, and
    an `above_expected` verdict computed across a heatwave was dropping exactly
    the context this gap resolves one function away (PR #87 review). The
    temperature summarises the SESSIONS THAT CONTRIBUTED A DELTA, not every
    session in the window — the same cohort rule the EF comparison needed.
    Nothing is adjusted for it and the direction does not depend on it.
    """

    model_config = ConfigDict(extra="forbid")

    window_days: int = _RPE_TREND_DAYS
    median_delta: float | None = None
    direction: Literal["above_expected", "as_expected", "below_expected", "insufficient_data"] = (
        "insufficient_data"
    )
    n: int = 0
    #: Median temperature over the contributing sessions that had an outdoor
    #: environment, and the share of those that recorded one. `None` (never 0.0)
    #: when none was eligible. `temp_eligible_n` is the denominator, for the
    #: same reason it ships on the EF comparison.
    temp_c_median: float | None = None
    temp_described_share: float | None = None
    temp_eligible_n: int = 0


class EfficiencySummary(BaseModel):
    """The week_review efficiency section (bike/run — EF is HR-based)."""

    model_config = ConfigDict(extra="forbid")

    by_sport: dict[str, SportEfficiencyWeek] = Field(default_factory=dict)
    rpe_vs_output: dict[str, RpeOutputTrend] = Field(default_factory=dict)
    #: Rides and runs of the week, its baseline or its RPE window left out of every figure here because
    #: their recording is flagged as a glitch (``athlete_flagged``, WP34). 0: the view says nothing.
    flagged_left_out: int = 0
    #: Those sessions' ``ActivityResult`` ids, oldest first (saved rows only), and the ``activity_key`` of each
    #: once a caller with a session resolves them (``week.get_week_summary``): the sentence names them. Neither
    #: is printed on its own.
    flagged_ids: list[str] = Field(default_factory=list)
    flagged_keys: list[str] = Field(default_factory=list)

    def agent_view(self) -> dict:
        view = {
            "by_sport": {s: v.model_dump(exclude_none=True) for s, v in self.by_sport.items()},
            "rpe_vs_output": {
                s: v.model_dump(exclude_none=True) for s, v in self.rpe_vs_output.items()
            },
            "definitions": {
                "efficiency_factor": (
                    "output per heartbeat (bike: weighted W/HR; run: m/s/HR, grade-adjusted "
                    "speed where Garmin stored one); within-sport only. Week and baseline "
                    "medians use STEADY AEROBIC sessions only: the bout detector read one "
                    f"continuous effort, >= {_EF_MIN_STEADY_MINUTES} min, whole-session "
                    "intensity_ratio inside the aerobic band for its basis (NP/FTP "
                    f"{_AEROBIC_IR_WINDOW[RATIO_BASIS_NP][0]:.2f}-{_AEROBIC_IR_WINDOW[RATIO_BASIS_NP][1]:.2f}, "
                    "run speed/threshold "
                    f"{_AEROBIC_IR_WINDOW[RATIO_BASIS_SPEED][0]:.2f}-{_AEROBIC_IR_WINDOW[RATIO_BASIS_SPEED][1]:.2f}, "
                    "HR/LTHR "
                    f"{_HR_AEROBIC_WINDOW[0]:.2f}-{_HR_AEROBIC_WINDOW[1]:.2f}). "
                    "n_week/n_baseline count those; *_not_steady_n are EF-derivable sessions the "
                    f"rule excluded; fewer than {_MIN_TREND_SESSIONS} on a side reads "
                    "insufficient_steady_sessions, never a trend. trend: higher, lower or stable "
                    f"(within {_EF_STABLE_BAND_RUN:.0%} of the baseline median for a run, "
                    f"{_EF_STABLE_BAND_BIKE:.0%} for a ride). Higher can be fitness, or "
                    "overload in trained athletes; lower can be heat, illness, a break, or a block not "
                    "absorbed. *_rpe_median, *_feel_median (1 very weak to 5 very strong), "
                    "*_ratio_median (run speed/threshold, ride NP/FTP) and *_minutes_median are each "
                    "side's, over the same sessions. NOT implemented: the EF itself "
                    "is whole-session (warm-up and cool-down are not excluded from it), and the "
                    "two sides are not matched on duration, pace or temperature — the medians and the "
                    "temperature fields report, nothing adjusts. A run whose recording says what its chest strap "
                    "measured well (from July 2026) is read over those seconds, an older one over all"
                ),
                "rpe_delta": "reported minus expected-for-intensity RPE; + = overreach side, − = headroom side",
                "temp_c_median": (
                    "median air temperature of each side of the EF comparison, over the "
                    "sessions that record one. The baseline is 8 trailing weeks, so it "
                    "can be a different season from the week; NOTHING here is adjusted "
                    "for it and no trend verdict depends on it"
                ),
                "temp_described_share": (
                    "share of OUTDOOR-eligible sessions on that side carrying a "
                    "temperature; indoor and self-reported sessions are excluded from "
                    "the denominator because no outdoor environment existed to observe"
                ),
                "caveat": "descriptive signals — corroborate before any training change, in either direction",
            },
        }
        if self.flagged_left_out:
            from traen.analytics.flagged_recording import flagged_count_sentence

            view["flagged_left_out"] = flagged_count_sentence(
                self.flagged_left_out, "left out of every efficiency figure and RPE comparison here",
                keys=self.flagged_keys or None,
            )
        return view


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _temp_summary(
    cohort: list[ActivityResult], provenance: dict
) -> tuple[float | None, float | None, int]:
    """``(median temperature, share of eligible that record one, eligible count)``.

    ``cohort`` is the EXACT list of activities that contributed to the number
    these conditions sit beside — not every activity of the sport. PR #87's
    review found the first cut passing the whole sport: one EF-derivable 30 °C
    run plus nine EF-underivable 10 °C runs reported the hot run's efficiency
    factor next to a 10 °C median and 1.0 coverage. A median over a cohort that
    is not the cohort being compared is the failure this gap exists to prevent,
    one layer in from where it was being looked for.

    The eligible COUNT is returned as well, because a share alone cannot say how
    much of the cohort it speaks for: 1.0 over 1 of 10 EF sessions and 1.0 over
    10 of 10 are different facts, and only the second means "all of them".
    """
    temps: list[float] = []
    eligible = 0
    for a in cohort:
        temp, outdoor = _session_temp(a, provenance)
        if not outdoor:
            continue
        eligible += 1
        # `is not None`, never truthiness: 0.0 °C is a temperature.
        if temp is not None:
            temps.append(temp)
    median = _median(temps)
    return (
        round(median, 1) if median is not None else None,
        # None, never 0.0, when nothing was eligible — "nobody could have
        # observed this" and "nobody did" are different answers.
        round(len(temps) / eligible, 2) if eligible else None,
        eligible,
    )


#: The intensity-ratio basis each sport's ratio median reads (the trend's speed or power ratio): a session
#: in the cohort on an HR ratio (``RATIO_BASIS_HR``) is in its EF median but not in this one.
_OUTPUT_BASIS = {"run": RATIO_BASIS_SPEED, "bike": RATIO_BASIS_NP}


def _cohort_medians(cohort: list[ActivityResult], sport: str, reports: dict) -> dict[str, float | None]:
    """The RPE, feel, output-ratio and minutes medians of one side's cohort (:class:`SportEfficiencyWeek`), keyed
    without the side's prefix."""
    efforts = [resolve_effort(a, reports.get(a.raw_activity_id)) for a in cohort]
    ratios = [a.intensity_ratio for a in cohort if intensity_ratio_basis(a) == _OUTPUT_BASIS[sport]]
    medians = {
        "rpe_median": _median([e.rpe for e in efforts if e.rpe is not None]),
        "feel_median": _median([float(e.feel) for e in efforts if e.feel is not None]),
        "ratio_median": _median(ratios),
        "minutes_median": _median([float(a.duration_minutes) for a in cohort if a.duration_minutes]),
    }
    return {key: None if value is None else round(value, 2) for key, value in medians.items()}


def _trend_cohort(
    acts: list[ActivityResult], sport: str
) -> tuple[list[tuple[ActivityResult, float, bool]], int, list[ActivityResult]]:
    """``(qualifying (activity, EF, grade-adjusted) triples, excluded count, flagged)``.

    ``flagged`` are the sessions that pass every gate here but whose recording is flagged as a glitch
    (``athlete_flagged``, WP34): left out of the cohort, and counted only because they would have been in it.

    Excluded means EF-derivable but not a steady aerobic session; a session
    with no EF at all is neither (it never was in the cohort).
    """
    qualifying: list[tuple[ActivityResult, float, bool]] = []
    excluded = 0
    flagged: list[ActivityResult] = []
    for a in acts:
        if a.sport_type.value != sport:
            continue
        ef = trend_efficiency_factor(a)
        if ef is None:
            continue
        steady = steady_aerobic_session(a)
        if athlete_flagged(a.anomalies):  # a glitch measures no efficiency, steady or not (WP34)
            if steady:
                flagged.append(a)
            continue
        if not steady:
            excluded += 1
            continue
        qualifying.append((a, ef[0], ef[1]))
    return qualifying, excluded, flagged


def weekly_efficiency_from_rows(
    week_acts: list[ActivityResult],
    baseline_acts: list[ActivityResult],
    rpe_window_acts: list[ActivityResult],
    reports: dict | None = None,
    provenance: dict | None = None,
) -> EfficiencySummary | None:
    """Pure assembly from pre-fetched rows (session-free, unit-testable).

    week_acts: the summary week. baseline_acts: the trailing baseline window
    before the week. rpe_window_acts: the trailing RPE trend window ending with
    the week. ``reports`` maps ``raw_activity_id`` to a post-session record and
    is passed in rather than queried, keeping this session-free; it holds every
    record the rows' raws have (the three windows'), because an absent key reads as
    "no record" (:func:`resolve_effort`). Returns None when nothing is derivable at all.

    ``provenance`` (gap 13) maps ``raw_activity_id`` to
    ``(provider, activity_type_key, has_position)``. **Omitting it makes every
    temperature field ``None``, which reads as "no outdoor session" rather than
    "nobody looked"** — the two are not distinguished here, and that is a
    deliberate choice rather than an oversight: the failure mode is
    under-claiming coverage, which is the same safe direction
    ``NOT_OUTDOOR_TYPE_KEYS`` takes for an unknown activity type. A caller that
    wants the conditions must pass them; `get_week_summary` does.
    """
    reports = reports or {}
    provenance = provenance or {}
    summary = EfficiencySummary()
    flagged: list[ActivityResult] = []

    for sport in ("bike", "run"):
        # The EF-contributing rows, kept as (activity, ef, grade-adjusted)
        # triples so the conditions describe EXACTLY the sessions the medians
        # are computed from. Two independent leaks came from deriving them
        # separately: an EF-underivable session inflating the temperature
        # median, and an EF-derivable INDOOR session vanishing from the
        # coverage denominator while its efficiency factor stayed in the
        # median (PR #87 review). Since audit 2.9 the cohort is further the
        # steady-aerobic one; the excluded count keeps that visible.
        week_cohort, week_not_steady, week_flagged = _trend_cohort(week_acts, sport)
        base_cohort, base_not_steady, base_flagged = _trend_cohort(baseline_acts, sport)
        flagged += week_flagged + base_flagged
        if not week_cohort and not base_cohort and not week_not_steady and not base_not_steady:
            continue
        week_efs = [ef for _a, ef, _gap in week_cohort]
        base_efs = [ef for _a, ef, _gap in base_cohort]
        week_med = _median(week_efs)
        base_med = _median(base_efs)
        trend: EfTrend = "insufficient_steady_sessions"
        if (
            len(week_efs) >= _MIN_TREND_SESSIONS
            and len(base_efs) >= _MIN_TREND_SESSIONS
            and base_med is not None
            and base_med > 0
        ):
            ratio = week_med / base_med
            if ratio >= 1 + _EF_STABLE_BAND[sport]:
                trend = "higher"
            elif ratio <= 1 - _EF_STABLE_BAND[sport]:
                trend = "lower"
            else:
                trend = "stable"
        digits = 3 if sport == "bike" else 4
        week_temp, week_share, week_eligible = _temp_summary(
            [a for a, _ef, _gap in week_cohort], provenance
        )
        base_temp, base_share, base_eligible = _temp_summary(
            [a for a, _ef, _gap in base_cohort], provenance
        )
        week_side = _cohort_medians([a for a, _ef, _gap in week_cohort], sport, reports)
        base_side = _cohort_medians([a for a, _ef, _gap in base_cohort], sport, reports)
        summary.by_sport[sport] = SportEfficiencyWeek(
            week_ef_median=round(week_med, digits) if week_med is not None else None,
            baseline_ef_median=round(base_med, digits) if base_med is not None else None,
            trend=trend,
            n_week=len(week_efs),
            n_baseline=len(base_efs),
            **{f"week_{key}": value for key, value in week_side.items()},
            **{f"baseline_{key}": value for key, value in base_side.items()},
            week_not_steady_n=week_not_steady,
            baseline_not_steady_n=base_not_steady,
            week_gap_speed_n=sum(1 for _a, _ef, gap in week_cohort if gap),
            baseline_gap_speed_n=sum(1 for _a, _ef, gap in base_cohort if gap),
            week_temp_c_median=week_temp,
            baseline_temp_c_median=base_temp,
            week_temp_described_share=week_share,
            baseline_temp_described_share=base_share,
            week_temp_eligible_n=week_eligible,
            baseline_temp_eligible_n=base_eligible,
        )

    # (delta, activity) pairs, so the conditions describe the sessions that
    # actually produced a delta rather than everything in the window.
    deltas_by_sport: dict[str, list[tuple[float, ActivityResult]]] = {}
    for a in rpe_window_acts:
        block = session_efficiency(
            a, reports.get(a.raw_activity_id), provenance.get(a.raw_activity_id)
        )
        if block.rpe_delta is None:
            continue
        if athlete_flagged(a.anomalies):  # nor an output to rate the effort against (WP34)
            flagged.append(a)
            continue
        deltas_by_sport.setdefault(a.sport_type.value, []).append((block.rpe_delta, a))
    for sport, pairs in sorted(deltas_by_sport.items()):
        deltas = [d for d, _a in pairs]
        rpe_temp, rpe_share, rpe_eligible = _temp_summary([a for _d, a in pairs], provenance)
        if len(deltas) < _MIN_TREND_SESSIONS:
            summary.rpe_vs_output[sport] = RpeOutputTrend(
                n=len(deltas), temp_c_median=rpe_temp,
                temp_described_share=rpe_share, temp_eligible_n=rpe_eligible,
            )
            continue
        med = _median(deltas)
        if med >= RPE_DELTA_BAND:
            direction = "above_expected"
        elif med <= -RPE_DELTA_BAND:
            direction = "below_expected"
        else:
            direction = "as_expected"
        summary.rpe_vs_output[sport] = RpeOutputTrend(
            median_delta=round(med, 2), direction=direction, n=len(deltas),
            temp_c_median=rpe_temp, temp_described_share=rpe_share,
            temp_eligible_n=rpe_eligible,
        )

    # Each flagged session once, by its row id (a session in two windows is one recording); an unsaved row,
    # as a unit test builds, has none yet, and is itself.
    summary.flagged_left_out = len({a.id if a.id is not None else id(a) for a in flagged})
    summary.flagged_ids = list(dict.fromkeys(
        str(a.id) for a in sorted(flagged, key=lambda a: a.started_at) if a.id is not None
    ))
    if not summary.by_sport and not summary.rpe_vs_output and not summary.flagged_left_out:
        return None
    # A week whose only inputs were flagged recordings keeps the block, which then says only that.
    return summary


def efficiency_windows(
    monday: datetime.date, sunday: datetime.date
) -> tuple[datetime.date, datetime.date, datetime.date]:
    """(baseline_start, baseline_end, rpe_start) for a week's summary fetches."""
    baseline_start = monday - datetime.timedelta(weeks=_EF_BASELINE_WEEKS)
    baseline_end = monday - datetime.timedelta(days=1)
    rpe_start = sunday - datetime.timedelta(days=_RPE_TREND_DAYS - 1)
    return baseline_start, baseline_end, rpe_start
