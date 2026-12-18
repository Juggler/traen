"""Reviewed multi-trial batteries — CP/W' and CS/D' fitted from the complete
set of trial activities (#148).

The protocol references (``b5ff3d60:.claude/skills/zones-and-testing/references/testing/protocols/cp_wprime.md``,
``cs_dprime.md`` beside it) define the battery
as three maximal trials, one session each, at least 48 h apart inside a 7–10
day window, and the fit as ordinary least squares on the form they state —
``W = W' + CP·t`` on the bike (CP the slope, W' the intercept), ``d = CS·t + D'``
on the run. Two trials are the reference's hand determination and produce no
modelled curve; a lone trial is one maximal effort, never a fit (it was a
capability observation until the ledger went in WP30). So this review takes the set of
trial activities the registry requires (``plan/test_protocols.BATTERY_TRIALS``),
holds them to the spacing it declares, matches one lap per activity to one
trial, and refuses a partial or ambiguous battery with the missing piece named.

The fitted anchors are declared against the battery-level id
(``declare_threshold(..., protocol="cp_multi_trial", activity_keys=[...])``);
``declare.verify_battery`` recomputes this evidence at write time and refuses
a value that disagrees, so the tier is earned, never asserted.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, tzinfo

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.bands import PLAUSIBLE_BAND
from traen.analytics.threshold_state.candidates import (
    BLOCKING_ANOMALIES,
    athlete_flagged,
    lap_wall_clock_end,
    max_stored_protocol_value,
    pacing_profile,
    protocol_window,
    run_course_is_credible,
)
from traen.analytics.threshold_state.config import (
    BATTERY_REVIEW_RULES,
    HIGH_OUTLIER_RATIO,
    MIN_PROTOCOL_RPE,
    TrialRule,
)
from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.maximality import credible_maximality, resolve_maximality_rpe
from traen.analytics.threshold_state.output_review import (
    lap_inventory,
    not_sustained_refusal,
    prescribed_test_protocol,
    stream_for,
    zeros_read_as_pause_flag,
)
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES, anchor_name, sport_word
from traen.db.models import ActivityResult, ActivitySplit, AnchorId, AnchorSport
from traen.refusal import Refused
from traen.schemas.streams import StreamPayload
from traen.timezone import athlete_day, athlete_local, athlete_today, athlete_zone
from traen.transformers.base import lap_splits


def _ols(xs: list[float], ys: list[float]) -> tuple[float, float, float | None] | None:
    """(slope, intercept, r_squared), or None when x has no variance.

    Three points give one residual degree of freedom, so r² is real; below
    three the line is exact and r² is None. **No standard error is reported,
    deliberately**: an OLS covariance on the work–time form is uncalibrated (a constant power-domain error grows
    with duration, so the residuals are heteroscedastic by construction), and
    the same holds for the distance–time form, where the measured error sits
    in ``t``. Karsten et al.'s 2.9 % standard error of a fitted CP is a
    published precision for the method, quoted by the protocol reference — not
    something one battery can recompute honestly.
    """
    n = len(xs)
    if n < 2:
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx <= 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / sxx
    intercept = mean_y - slope * mean_x
    if n < 3:
        return slope, intercept, None
    sse = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys, strict=True))
    sst = sum((y - mean_y) ** 2 for y in ys)
    return slope, intercept, (1.0 - sse / sst if sst > 0 else None)


class TrialEvidence(BaseModel):
    """One trial of a battery: the activity, the lap that is the trial, and the
    point it contributes to the fit."""

    protocol_id: str = Field(description="The per-trial id this activity was matched to.")
    activity_id: str
    #: The trial's day on the athlete's calendar, and its start on their clock, offset included.
    date: date
    started_at: datetime
    split_order: int
    started_after_seconds: int | None = Field(
        None, description="The lap's stream offset — how much of the session preceded the trial."
    )
    duration_seconds: int
    distance_m: float | None = Field(None, description="Run: the nominal trial distance the fit uses.")
    recorded_distance_m: float | None = None
    mean_power_w: float | None = Field(None, description="Bike: mean power over the lap, from the stream.")
    zero_share: float | None = Field(
        None,
        description=(
            "Bike: share of the lap's readings at 0 W (coasting), counted in the mean. None when a 0 could not "
            "be told from a pause (see flags)."
        ),
    )
    samples: int | None = None
    block_means: list[float] = Field(default_factory=list, description="Bike: the quarter means — the pacing picture.")
    fade: float | None = Field(
        None,
        description=(
            "Bike: first-half mean minus second-half mean over the first half (positive = faded). "
            "Run: second-half split time over first-half, minus one (positive = slowed)."
        ),
    )
    first_half_s: float | None = None
    second_half_s: float | None = None
    fit_t_s: float | None = Field(None, description="The point's x: the trial's duration.")
    fit_y: float | None = Field(None, description="The point's y: total work in J (bike) or distance in m (run).")
    prescribed_protocol_id: str | None = None
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None
    weather: dict | None = None


class BatteryFit(BaseModel):
    model: str
    points: list[tuple[float, float]] = Field(description="(t s, y) per trial, chronological.")
    slope: float
    intercept: float
    r_squared: float | None = Field(None, description="Three points leave one residual degree of freedom.")


class BatteryEvidence(BaseModel):
    """What a complete multi-trial battery says about its two fitted anchors."""

    protocol_id: str
    activity_ids: list[str] = Field(
        default_factory=list, description="The trial activities, chronological once matched."
    )
    activity_id: str | None = Field(None, description="The closing trial — the activity the battery completed on.")
    sport: AnchorSport | None = None
    anchor_ids: list[AnchorId] = Field(default_factory=list)
    units: dict[AnchorId, str] = Field(default_factory=dict)
    formula: str | None = None
    window_seconds: int | None = Field(None, description="Always None: three trials, no single window — see trials.")

    trials: list[TrialEvidence] = Field(default_factory=list)
    spacing: dict = Field(default_factory=dict, description="separations_hours between consecutive trials, span_days.")
    fit: BatteryFit | None = None
    values: dict[AnchorId, float] = Field(default_factory=dict, description="Per anchor, canonical unit.")
    displays: dict[AnchorId, str] = Field(default_factory=dict)
    standing_protocol_max: float | None = None

    usable: bool = False
    refusals: list[str] = Field(default_factory=list, description="Why it cannot be declared. Empty when usable.")
    flags: list[str] = Field(default_factory=list, description="Advisory — worth weighing, never blocking.")

    def derivation_method(self) -> str:
        labels = ", ".join(_label_of(t.protocol_id) for t in self.trials)
        return f"{self.protocol_id}: OLS {self.formula} over {labels} trials (reviewed)"

    def evidence_ref_fields(self) -> dict:
        return {
            "activity_ids": list(self.activity_ids),
            "trials": [
                t.model_dump(mode="json", exclude_none=True, exclude={"weather", "block_means"}) for t in self.trials
            ],
            "spacing": self.spacing,
            "fit": self.fit.model_dump(mode="json") if self.fit is not None else None,
            "computed_values": {k.value: v for k, v in self.values.items()},
        }

    def evidence_summary(self) -> str:
        trials = "; ".join(
            f"{_label_of(t.protocol_id)} {t.date.isoformat()}: "
            + (f"{t.mean_power_w:g} W" if t.mean_power_w is not None else f"{t.duration_seconds} s")
            + (f", RPE {t.resolved_rpe:g}" if t.resolved_rpe is not None else ", no RPE")
            for t in self.trials
        )
        values = ", ".join(f"{k.value} {self.displays.get(k, '?')}" for k in self.anchor_ids)
        r2 = f", r² {self.fit.r_squared:g}" if self.fit is not None and self.fit.r_squared is not None else ""
        span = self.spacing.get("span_days")
        spacing = f"; {len(self.trials)} sessions over {span:g} days" if span is not None else ""
        return f"reviewed {self.protocol_id}: OLS {self.formula} — {values}{r2}; {trials}{spacing}"


def _namer(activities: list[ActivityResult], zone: tzinfo) -> Callable[[ActivityResult], str]:
    """How the refusals name an activity: its day on the athlete's calendar, never the UTC date
    (BH-59), and its local start (HH:MM) when another activity passed shares that day, so two
    trials of one day read apart (review of item 16)."""
    distinct = {activity.id: activity for activity in activities}.values()
    per_day = Counter(athlete_day(activity.started_at, zone) for activity in distinct)

    def name(activity: ActivityResult) -> str:
        day = athlete_day(activity.started_at, zone)
        if per_day[day] > 1:
            return f"{day.isoformat()} {athlete_local(activity.started_at, zone):%H:%M}"
        return day.isoformat()

    return name


def _label_of(trial_protocol_id: str) -> str:
    for rule in BATTERY_REVIEW_RULES.values():
        for trial in rule.trials:
            if trial.protocol_id == trial_protocol_id:
                return trial.label
    return trial_protocol_id


def _trial_laps(laps: list[ActivitySplit], trial: TrialRule) -> list[ActivitySplit]:
    """Work laps that match this trial — by duration (bike) or distance (run)."""
    out = []
    for lap in laps:
        if lap.split_type != "work" or lap.stream_offset_s is None:
            continue
        if trial.target_duration_seconds is not None:
            if abs(lap.duration_seconds - trial.target_duration_seconds) <= trial.duration_tolerance_seconds:
                out.append(lap)
        elif lap.distance_meters is not None and trial.target_distance_m is not None:
            if abs(lap.distance_meters - trial.target_distance_m) <= trial.distance_tolerance_m:
                out.append(lap)
    return out


def _distance_halves(
    stream: StreamPayload | None, laps: list[ActivitySplit], lap: ActivitySplit, distance_m: float
) -> tuple[float, float] | str:
    """Time to cover the first half of the trial's distance, and the rest, from the cumulative
    distance channel — linearly interpolated between bins, so a 5 s bin does not turn a 3 % pacing
    rule into a 5 % one — or why they cannot be timed.

    Both halves on the lap's timer. The half is found on the stream's wall clock, which a pause
    runs on and the timer does not, so the halves are timed only on a lap that held no pause
    (``lap_wall_clock_end``): there the two clocks agree. Timed across a pause, the half in it read
    slower and the other faster by the pause, which can hide a fast start (survey C-9)."""
    series = stream.channels.get("distance") if stream is not None and stream.step_s > 0 else None
    if not series or lap.stream_offset_s is None:
        return "no distance channel over the lap"
    _end, paused = lap_wall_clock_end(laps, lap, stream)
    if paused is not False:
        return "the lap held a pause" if paused else "whether the lap held a pause cannot be read"
    start = max(0, round(lap.stream_offset_s / stream.step_s))
    bins = max(1, round(lap.duration_seconds / stream.step_s))
    window = [
        (i * stream.step_s, float(v))
        for i, v in enumerate(series[start : start + bins + 1])
        if v is not None
    ]
    if len(window) < 2:
        return "no distance channel over the lap"
    origin_t, origin_d = window[0]
    target = origin_d + distance_m / 2.0
    for (t_prev, d_prev), (t, d) in zip(window, window[1:]):
        if d >= target:
            t_half = t_prev + ((target - d_prev) / (d - d_prev)) * (t - t_prev) if d > d_prev else t
            first = t_half - origin_t
            return round(first, 1), round(lap.duration_seconds - first, 1)
    return "the distance channel does not reach half the trial's distance inside the lap"


def review_battery(session: Session, activities: list[ActivityResult], protocol_id: str) -> BatteryEvidence:
    """Recompute a complete multi-trial battery from one activity per trial.

    The registry's battery (``BATTERY_TRIALS``) and spacing are the contract:
    every trial present exactly once, each in its own session, consecutive
    trials at least 48 h apart, the whole set inside 10 days. Each trial is one
    unambiguous work lap of the trial's duration (bike) or distance (run), with
    a reported effort at RPE ≥ 8, a trustworthy file, a duration inside the
    2–15 min window the model holds in, and — on the bike — a well-covered power
    stream over the lap. The fit is the form the reference states: OLS of total
    work on duration (CP the slope, W' the intercept) or of distance on duration
    (CS, D'). A fitted value outside its plausible band refuses the battery: the
    trials then do not describe a power–duration relationship at all.

    A lone trial stays what it already is — one maximal effort — and never
    becomes a fitted result here; a two-trial set is the reference's hand determination and is refused
    as a partial battery, with the missing trial named.
    """
    rule = BATTERY_REVIEW_RULES.get(protocol_id)
    if rule is None:
        raise Refused(
            f"{protocol_id!r} is not a multi-trial battery — batteries: {', '.join(sorted(BATTERY_REVIEW_RULES))}"
        )
    evidence = BatteryEvidence(
        protocol_id=protocol_id,
        activity_ids=[str(a.id) for a in activities],
        sport=rule.sport,
        anchor_ids=list(rule.anchor_ids),
        units={rule.slope_anchor: rule.slope_unit, rule.intercept_anchor: rule.intercept_unit},
        formula=rule.model,
    )
    refusals = evidence.refusals
    labels = ", ".join(t.label for t in rule.trials)

    # Every refusal names an activity by its day, never by its analytics id: the caller passed
    # activity keys, and the next transform re-mints the id. Every day a trial is named by, and
    # its published start, are the athlete's (BH-59, BH-38). The spacing is measured between
    # instants, which no calendar moves.
    zone = athlete_zone()
    name_of = _namer(activities, zone)
    unique: list[ActivityResult] = []
    for activity in activities:
        if any(activity.id == seen.id for seen in unique):
            refusals.append(f"the activity of {name_of(activity)} was passed twice")
        else:
            unique.append(activity)
    if not unique:
        refusals.append(f"no trial activities passed — the battery is {labels}, one session each")
    if refusals:
        return evidence

    assigned: dict[str, tuple[ActivityResult, ActivitySplit, TrialRule]] = {}
    for activity in unique:
        day = name_of(activity)
        if activity.sport_type != SPORT_TYPES[rule.sport]:
            refusals.append(
                f"{protocol_id} is a {sport_word(rule.sport)} battery but the activity of {day} is "
                f"{activity.sport_type.value}"
            )
            continue
        if athlete_flagged(activity.anomalies):
            from traen.analytics.flagged_recording import flag_reason, flagged_refusal

            refusals.append(f"the trial of {day}: " + flagged_refusal(flag_reason(session, activity)))
            continue
        blocking = sorted(BLOCKING_ANOMALIES.intersection(activity.anomalies or []))
        if blocking:
            refusals.append(
                f"the transform flagged {', '.join(blocking)} on the activity of {day} — not trustworthy"
            )
            continue
        laps = sorted(lap_splits(activity.splits), key=lambda split: split.split_order)
        hits = {trial.protocol_id: (trial, _trial_laps(laps, trial)) for trial in rule.trials}
        hits = {pid: (trial, found) for pid, (trial, found) in hits.items() if found}
        if not hits:
            refusals.append(
                f"the activity of {day} holds no single work lap matching a trial of {labels} — "
                f"each trial must be one lap so its window is not guessed (laps on record: {lap_inventory(laps)})"
            )
            continue
        if len(hits) > 1:
            found = ", ".join(trial.label for trial, _ in hits.values())
            refusals.append(
                f"the activity of {day} holds laps matching {len(hits)} trials ({found}) — the battery "
                "is one trial per session on its own day; the single-session variant is declared, not reviewed"
            )
            continue
        (trial, found), = hits.values()
        if len(found) > 1:
            refusals.append(
                f"the activity of {day} holds {len(found)} work laps matching the {trial.label} trial — "
                "which one is the trial is not decidable"
            )
            continue
        if trial.protocol_id in assigned:
            other = assigned[trial.protocol_id][0]
            refusals.append(
                f"two activities hold a {trial.label} trial (of {name_of(other)} and of {day}) — one "
                "session per trial; pass the battery's own three"
            )
            continue
        assigned[trial.protocol_id] = (activity, found[0], trial)

    missing = [t for t in rule.trials if t.protocol_id not in assigned]
    if missing:
        names = ", ".join(f"{t.label} ({t.protocol_id})" for t in missing)
        refusals.append(
            f"partial battery: no {names} trial among the activities passed — the fit needs all "
            f"{len(rule.trials)}: {labels}; two trials are the reference's hand determination, declared with the "
            "protocol alone and never a modelled curve"
        )
    if refusals:
        return evidence

    ordered = sorted(assigned.values(), key=lambda item: item[0].started_at)
    evidence.activity_ids = [str(a.id) for a, _, _ in ordered]
    evidence.activity_id = evidence.activity_ids[-1]
    separations = [
        (later.started_at - earlier.started_at).total_seconds() / 3600.0
        for (earlier, _, _), (later, _, _) in zip(ordered, ordered[1:])
    ]
    span_days = (ordered[-1][0].started_at - ordered[0][0].started_at).total_seconds() / 86400.0
    evidence.spacing = {"separations_hours": [round(s, 1) for s in separations], "span_days": round(span_days, 2)}
    for hours, (earlier, _, t1), (later, _, t2) in zip(separations, ordered, ordered[1:]):
        if hours < rule.min_trial_separation_hours:
            refusals.append(
                f"the {t2.label} trial ({name_of(later)}) came {hours:.0f} h after the "
                f"{t1.label} trial ({name_of(earlier)}) — trials are at least "
                f"{rule.min_trial_separation_hours} h apart"
            )
    if span_days > rule.max_span_days:
        refusals.append(
            f"the battery spans {span_days:.1f} days ({name_of(ordered[0][0])} → "
            f"{name_of(ordered[-1][0])}) — all trials inside {rule.max_span_days} days, "
            "or fitness itself may have moved between them"
        )

    from traen.db.scoped import session_reports_by_raw_id

    reports = session_reports_by_raw_id(session, [a.raw_activity_id for a, _, _ in ordered])
    lo_s, hi_s = rule.trial_duration_bounds_s
    for activity, lap, trial in ordered:
        day = name_of(activity)
        stored = reports.get(activity.raw_activity_id)
        rpe, rpe_source = resolve_maximality_rpe(activity, stored)
        trial_evidence = TrialEvidence(
            protocol_id=trial.protocol_id,
            activity_id=str(activity.id),
            date=athlete_day(activity.started_at, zone),
            started_at=athlete_local(activity.started_at, zone),
            split_order=lap.split_order,
            started_after_seconds=lap.stream_offset_s,
            duration_seconds=lap.duration_seconds,
            recorded_distance_m=lap.distance_meters,
            prescribed_protocol_id=prescribed_test_protocol(session, activity),
            resolved_rpe=rpe,
            resolved_rpe_source=rpe_source,
            weather=activity.weather,
        )
        evidence.trials.append(trial_evidence)
        if trial_evidence.prescribed_protocol_id not in (None, trial.protocol_id, protocol_id):
            refusals.append(
                f"the {trial.label} trial ({day}) was prescribed as {trial_evidence.prescribed_protocol_id}, "
                f"not {trial.protocol_id}"
            )
        if not credible_maximality(activity, stored):
            refusals.append(
                f"no reported effort at or above RPE {MIN_PROTOCOL_RPE} on the {trial.label} trial ({day}) — "
                "maximality is not established"
            )
        if not lo_s <= lap.duration_seconds <= hi_s:
            refusals.append(
                f"the {trial.label} trial ({day}) took {lap.duration_seconds} s, outside the {lo_s}–{hi_s} s "
                "window the model holds in — it cannot enter the fit"
            )
        stream = stream_for(session, activity.id)
        if rule.output_channel == "power":
            if stream is None:
                refusals.append(f"no stored power stream for the {trial.label} trial ({day})")
                continue
            end_seconds, paused = lap_wall_clock_end(activity.splits, lap, stream)
            window = protocol_window(
                stream, channel="power", start_seconds=lap.stream_offset_s, end_seconds=end_seconds,
                active_seconds=lap.duration_seconds, paused=paused,
            )
            if window is None:
                refusals.append(
                    f"power samples over the {trial.label} trial ({day}) are missing or below the coverage floor"
                )
                continue
            values = window.values
            trial_evidence.zero_share = window.zero_share
            if (flag := zeros_read_as_pause_flag(window, "W", f"the {trial.label} trial ({day})")) is not None:
                evidence.flags.append(flag)
            trial_evidence.mean_power_w = round(statistics.mean(values), 1)
            trial_evidence.samples = len(values)
            if not window.sustained:
                # F7: a trial this much at 0 W is no maximal effort, and its work is no point on
                # the power-duration curve.
                refusals.append(not_sustained_refusal(window.zero_share, "W", f"the {trial.label} trial ({day})"))
                continue
            profile = pacing_profile(values, step_s=stream.step_s)
            if profile is not None:
                trial_evidence.block_means = [round(b, 1) for b in profile.block_means]
                trial_evidence.fade = round(profile.fade, 4)
            trial_evidence.fit_t_s = float(lap.duration_seconds)
            trial_evidence.fit_y = round(statistics.mean(values) * lap.duration_seconds, 1)
        else:
            if rule.sport is AnchorSport.RUNNING and not run_course_is_credible(lap):
                refusals.append(
                    f"the {trial.label} trial ({day}) climbs or descends more than 15 m (gain "
                    f"{lap.elevation_gain_m}, loss {lap.elevation_loss_m}) — a critical-speed trial needs a flat track"
                )
            trial_evidence.distance_m = trial.target_distance_m
            trial_evidence.fit_t_s = float(lap.duration_seconds)
            trial_evidence.fit_y = trial.target_distance_m
            halves = _distance_halves(stream, activity.splits, lap, trial.target_distance_m or 0.0)
            if isinstance(halves, str):
                evidence.flags.append(
                    f"the {trial.label} trial's halves could not be timed ({halves}) — its pacing is unchecked"
                )
            else:
                first, second = halves
                trial_evidence.first_half_s, trial_evidence.second_half_s = first, second
                if first > 0:
                    trial_evidence.fade = round(second / first - 1.0, 4)
                    if rule.max_first_half_faster is not None and trial_evidence.fade > rule.max_first_half_faster:
                        evidence.flags.append(
                            f"the {trial.label} trial's first half was {trial_evidence.fade:.1%} faster than its "
                            f"second (> {rule.max_first_half_faster:.0%}) — suspect pacing"
                        )

    points = [(t.fit_t_s, t.fit_y) for t in evidence.trials if t.fit_t_s is not None and t.fit_y is not None]
    if len(points) == len(rule.trials):
        fitted = _ols([x for x, _ in points], [y for _, y in points])
        if fitted is None:
            refusals.append("the trials' durations do not differ — no line can be fitted through them")
        else:
            slope, intercept, r2 = fitted
            evidence.fit = BatteryFit(
                model=rule.model,
                points=[(round(x, 1), round(y, 1)) for x, y in points],
                slope=round(slope, 4),
                intercept=round(intercept, 3),
                r_squared=round(r2, 4) if r2 is not None else None,
            )
            resolved = {
                rule.slope_anchor: slope,
                rule.intercept_anchor: intercept / 1000.0 if rule.intercept_unit == "kJ" else intercept,
            }
            for anchor_id, raw in resolved.items():
                unit = evidence.units[anchor_id]
                value = round(raw, 3)
                evidence.values[anchor_id] = value
                display_value, display_unit = format_display(anchor_id, value, unit)
                evidence.displays[anchor_id] = f"{display_value} {display_unit}"
                lo, hi = PLAUSIBLE_BAND[anchor_id]
                if not lo <= raw <= hi:
                    refusals.append(
                        f"fitted {anchor_name(anchor_id)} = {value:g} {unit} is outside the plausible "
                        f"{lo:g}–{hi:g} {unit} band — the trials do not describe a power–duration relationship "
                        "(a longer trial at a higher mean than a shorter one, or a mistimed lap)"
                    )
            cap = max_stored_protocol_value(session, rule.sport, rule.slope_anchor, athlete_today())
            evidence.standing_protocol_max = cap
            slope_value = evidence.values[rule.slope_anchor]
            if cap is not None and slope_value > cap * HIGH_OUTLIER_RATIO:
                evidence.flags.append(
                    f"{evidence.displays[rule.slope_anchor]} is more than {HIGH_OUTLIER_RATIO - 1:.0%} above the "
                    f"highest stored protocol result ({cap:g} {rule.slope_unit}) — a breakthrough or a bad file; "
                    "weigh the days before accepting"
                )
    evidence.usable = not refusals
    return evidence
