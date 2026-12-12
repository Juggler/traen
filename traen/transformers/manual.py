"""Manual-activity transformer — self-reported sessions to ActivityResult fields.

The manual counterpart of :class:`GarminTransformer`: ``RawActivity`` rows with
``provider="manual"`` hold a validated :class:`ManualActivityLog` as their
``raw_data``, and this module derives the ``TransformerResult`` from it. The
sync service dispatches on ``raw.provider``, so ``traen db retransform`` replays
manual rows through here exactly like Garmin rows through the FIT pipeline.

**A swim's load is its logged minutes times the flat rate** (``traen/swim_load.py``;
WORKLOG D146, E-S107), whatever the log states: a report, a distance, an RPE, a frozen
plan estimate and a stated load stay in the payload, unread here, with one exception. A
parsed swim's minutes are its stated total (``sync/manual.py::materialize_completion``);
one that states none keeps the log's minutes, and its load counts at least what its sets
swam, rests included (``swim_report.scored_seconds``).

For every other sport load estimation deliberately errs LOW (owner decision 2026-07-09): a
self-reported session carries no device evidence, and an easy 60 min yoga
should barely move the load curve. The ladder (:func:`estimate_manual_load`)
keeps the order of authority said once in
``traen/sync/manual.py::mirror_report_into_manual_raw``; its rungs:

1. ``load_score`` frozen in the payload (athlete/coach explicit, or the linked
   planned session's estimate resolved at log time by traen/sync/manual.py,
   which freezes none beside an RPE the athlete reported).
2. RPE given → an RPE estimate (Friel's table: the one RPE module's RPE → TSS
   per hour) with its STATED DISCOUNT (session stimulus W2a, decision D4):
   the rating is read ``traen.rpe.MANUAL_RPE_DISCOUNT_POINTS`` (3) points
   lower, IF capped at 1.0 from 60 min, TSS = hours · IF² · 100. RPE 2, 5 and 8
   for 60 min ≈ 6, 30 and 60 (Friel's own table: 30, 60 and 100; finish list
   D106, science pre-review R2 item 2; E-S108).
3. Nothing → a low per-hour sport default (below the planned-session
   estimators' constants on purpose).

The transform is pure and reads no threshold: a retransform rescores a stored log
without touching its payload.
"""

from __future__ import annotations

from traen.clock_text import clock_text
from traen.enums import LoadBasis, SportType
from traen.rpe import manual_session_if
from traen.schemas.manual_activity import ManualActivityLog, ManualLoadRung
from traen.schemas.swim_report import SwimReport
from traen.swim_load import swim_load
from traen.transformers.base import TransformerResult
from traen.transformers.swim_report import ResolvedSet, resolve_report, scored_seconds, timed_swim
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR, tss

#: The manual ladder's rungs (the vocabulary frozen in stored payloads) mapped onto the
#: column vocabulary every transformer shares. The sport default and a swim are the flat
#: per-hour constant, so each says so under the shared name. ``swim_report`` and
#: ``swim_totals`` are names only a swim's payload written before the flat rule holds.
LOAD_BASIS_FOR_RUNG: dict[ManualLoadRung, LoadBasis] = {
    "explicit": LoadBasis.EXPLICIT,
    "swim_report": LoadBasis.DURATION,
    "swim_totals": LoadBasis.DURATION,
    "planned_session": LoadBasis.PLANNED,
    "rpe": LoadBasis.RPE,
    "sport_default": LoadBasis.DURATION,
}

# Per-hour TSS when the athlete gave neither a load nor an RPE. Kept low for run and
# bike: an unquantified report is most often an easy session. Strength and "other"
# read the executed table, as the planned estimate does (E-S94), so a tick, a log and
# a recording of one session score alike. No swim: `traen/swim_load.py`.
DEFAULT_TSS_PER_HOUR: dict[SportType, float] = {
    SportType.RUN: 35.0,
    SportType.BIKE: 35.0,
    SportType.STRENGTH: DURATION_FALLBACK_TSS_PER_HOUR[SportType.STRENGTH],
    SportType.OTHER: DURATION_FALLBACK_TSS_PER_HOUR[SportType.OTHER],
}


def _rpe_load(log: ManualActivityLog, rpe: int) -> float:
    """The RPE rung's value: the discounted RPE estimate on Friel's table (module docstring, rung 2)."""
    intensity = manual_session_if(rpe, log.duration_minutes)
    # IF squared on every sport it scores: Friel's table gives TSS per hour with no sport
    # exponent (E-S108; R2 item 2). RPE 5 for 60 min is 30. A swim never gets here.
    return round(tss(log.duration_minutes / 60.0, intensity), 1)


def estimate_manual_load(log: ManualActivityLog) -> tuple[float, ManualLoadRung]:
    """Resolve a manual log's load → ``(load_score, rung)``; the rung is the ladder's own
    name, ``LOAD_BASIS_FOR_RUNG`` gives the column's.

    A swim stands outside the ladder: its minutes times the flat rate (a described one with
    no total at least what it swam), named
    ``sport_default`` (the duration basis). Otherwise rung 1 (explicit / planned_session)
    is honoured when frozen in the payload and the rest re-derive on every transform, so
    a formula change replays over stored manual raws via ``traen db retransform``.
    """
    if log.sport == SportType.SWIM:
        seconds = log.duration_minutes * 60.0
        if log.swim_report is not None:
            seconds = scored_seconds(log.duration_minutes, log.swim_report, resolve_report(log.swim_report))
        return swim_load(seconds), "sport_default"
    if log.load_score is not None:
        return round(float(log.load_score), 1), log.load_basis or "explicit"
    if log.rpe is not None:
        return _rpe_load(log, log.rpe), "rpe"
    return round(log.duration_minutes / 60.0 * DEFAULT_TSS_PER_HOUR[log.sport], 1), "sport_default"


#: The athlete's 1-5 feel, on the 0-100 scale ``ActivityResult.feel`` documents.
#:
#: ``feel`` is Garmin's ``directWorkoutFeel``: 0-100, higher = felt better, in
#: 25-point steps. The manual log collects the same construct on the 1-5 scale
#: the capture form shows ("1 - Poor" … "5 - Great"), and until now the
#: transformer wrote that 1-5 value into the 0-100 column unconverted — so a
#: self-reported feel of 4 rendered as "4/100" on the activity detail. The
#: mapping is exact and reversible in both directions, so one column keeps one
#: meaning and the athlete's own number stays in ``session_reports.feel``.
FEEL_1_5_TO_0_100: dict[int, int] = {1: 0, 2: 25, 3: 50, 4: 75, 5: 100}


def normalize_feel(feel_1_5: int | None) -> int | None:
    """Map the athlete's 1-5 feel onto the stored 0-100 scale; None passes through."""
    if feel_1_5 is None:
        return None
    return FEEL_1_5_TO_0_100.get(int(feel_1_5))


def _run_pace(log: ManualActivityLog) -> str | None:
    """min:sec per km, the seconds rounded (``clock_text``): 7 km in 33 min is 4:43, where
    truncating wrote 4:42 (BH-65)."""
    if log.sport != SportType.RUN or not log.distance_km:
        return None
    return clock_text((log.duration_minutes * 60) / log.distance_km)


def _swim_pace(report: SwimReport, resolved: list[ResolvedSet]) -> str | None:
    """min:sec per KM — ``ActivityResult.avg_pace``'s one unit, for a swim as for a run
    (BH-13: this wrote per 100 m into the column a Garmin swim fills per km; the
    dashboard shows a swim per 100 m, from either).

    Computed over the reps' own times (``swim_report.timed_swim``): not elapsed (which
    carries the minutes the coach spent explaining the set), not the in-water envelope
    (which carries rest at the wall), and not a time the parse estimated. None unless the
    athlete timed every rep.
    """
    timed = timed_swim(report, resolved)
    if timed is None:
        return None
    seconds, metres = timed
    return clock_text(seconds * 1000.0 / metres)


class ManualTransformer:
    """``ManualActivityLog`` payload → ``TransformerResult``. Pure — no DB, no
    thresholds, no plan reads (the planned-session load rung is frozen into the
    payload at write time)."""

    def transform(self, raw_data: dict) -> TransformerResult:
        log = ManualActivityLog.model_validate(raw_data)
        load, rung = estimate_manual_load(log)

        # A parsed swim carries the same structure a device sync would have
        # written: per-rep laps and a detected-interval analysis. Both are
        # rebuilt here from the frozen report, so `traen db retransform` replays
        # them without a model.
        splits = []
        interval_analysis = None
        distance_km = log.distance_km
        avg_pace = _run_pace(log)
        if log.swim_report is not None:
            from traen.transformers.swim_report import build_interval_analysis, build_splits

            resolved = resolve_report(log.swim_report)
            splits = build_splits(resolved)
            interval_analysis = build_interval_analysis(resolved)
            distance_m = log.swim_report.distance_m
            if distance_km is None and distance_m:
                distance_km = round(distance_m / 1000.0, 3)
            avg_pace = _swim_pace(log.swim_report, resolved)

        return TransformerResult(
            sport_type=log.sport,
            started_at=log.started_at_utc(),
            duration_minutes=log.duration_minutes,
            title=log.title,
            distance_km=distance_km,
            avg_hr=log.avg_hr,
            avg_pace=avg_pace,
            load_score=load,
            splits=splits,
            interval_analysis=interval_analysis,
            data_tier="manual",
            load_basis=LOAD_BASIS_FOR_RUNG[rung],
            rpe=log.rpe,
            athlete_notes=log.notes,
            strength_sets=(
                [strength_set.model_dump(mode="json") for strength_set in log.strength_sets]
                if log.strength_sets is not None
                else None
            ),
            feel=normalize_feel(log.feel),
            # `workout_rpe` is Garmin's OWN copy of the effort rating, on the
            # CR10 x 10 scale (10-100) its transformer writes. A self-report has
            # no device, so the manual path leaves it unset: writing the 1-10
            # value here read a reported RPE 8 as the watch's 0.8 (every reader divides it by 10),
            # and duplicated a number `rpe` already holds. The one resolution
            # chain is `analytics/efficiency.py::reported_rpe`.
        )
