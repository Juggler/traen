"""What was measured of the key part of one completed session (:class:`traen.schemas.key_part.KeyPartFacts`).

The status ladder says whether a session was done, and the adherence score how closely it followed the plan.
Neither says whether it did its work: a ride can read ``completed`` while its last reps faded, and a run cut
short on the way home reads ``partial`` with every rep done. The coach judges that, and records it as an
``assessment`` plan item; this module gathers what the judgement may rest on, and judges nothing. No
published rule says when a session reached its stimulus (E-S314), so a computed "achieved" would be invented.

Built once, inside the session's execution report (``execution._session_report``), from the comparison, the
zone minutes and the set log that report already holds. The rules, each with its evidence:

- **The key part** is the plan's reps as the comparator counts them (``adherence.comparator_plan``). Where
  that turned an authored easy work step into the warm-up of a set of strides, the step is served beside the
  reps as steady work, or an easy run would be judged on its strides alone.
- **On target** is counted over the reps whose mean was compared with their target (5 %, traen's own number,
  E-S316), the mean signed deviation always beside the count; a zone target is read against the zone's own
  bounds. A heart rate, zone or percentage, is read where it settled: the rep's last 30 s, or its mean in a rep of
  10 min or more, whose end has drifted (E-S312). A rep found and not compared is counted apart: its outcome in
  the comparison is its length, and no output.
- **How it held** is one figure, half against half, of the reps with one planned size and target (E-S310):
  first against last hides a fade, because the last rep is often a spurt. Under four such reps only the list. On
  an effort or a heart rate the output is free to fall while the target is held (E-S317), and the line says so.
- **Heart rate** is compared between the ends of the first and the last such rep, both of 3 min or more
  (E-S312), always beside their output.
- **Terrain** is never read as a fade: where two halves, or the last rep and the others, climb differently, their
  pace gets no percentage.
- **A rep cut short** stays in the set it was planned in and is counted: it is often the failure itself. Only the
  watch's own step shows that it was stopped (E-S319); a rep found in the signal is "shorter in the recording".
- **Recoveries** are the time from one rep's end to the next one's start, a median beside the prescribed one.
- **A steady session** is read half against half on the stored stream, the planned warm-up and cool-down and the
  time stood still left out (E-S319) and nothing else. It is served where decoupling is refused because output and
  heart rate fell together: that is the runner who eased off. An easier end nobody planned stays in the second half
  and is named beside it.
- **Not observed** says what nobody measured. A figure left out for a reason has that reason there.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, ValidationError

from traen.analytics.adherence import (
    DISTANCE_TOLERANCE_PCT,
    DURATION_TOLERANCE_MIN_S,
    DURATION_TOLERANCE_PCT,
    TARGET_TOLERANCE_PCT,
    comparator_plan,
    prescribes_graded_stages,
    prescribes_repetitions,
)
from traen.analytics.efficiency import ResolvedEffort, decoupling_pct
from traen.analytics.execution_lines import strength_line
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.clock_text import clock_text, duration_text
from traen.db.models import ActivityResult
from traen.db.session_report_models import SessionReport
from traen.enums import HrSource, SportType
from traen.intensity_resolver import IntensityTarget, canonical_of, kind_for, offset_resolvable
from traen.intensity_resolver import resolve as resolve_intensity
from traen.schemas.execution import ZONE_METRIC_LABELS
from traen.schemas.interval_adherence import BoutComparison, BoutOutcome, PlannedBout
from traen.schemas.key_part import Evidence, KeyPartFacts
from traen.schemas.streams import StreamPayload
from traen.schemas.strength import PERFORMED, StrengthExecutionSummary, StrengthSetComparison
from traen.transformers.domain_classifier import DECOUPLING_MIN_PAIRS_PER_HALF
from traen.transformers.garmin import (
    DECOUPLING_MIN_WARMUP_S,
    MIN_HR_COVERAGE,
    decoupling_tail,
    implausible_power_w,
)

#: The shortest rep whose mean output is compared with another's, and the fewest like reps read half against
#: half (heuristics, E-S310): a shorter rep's pace is mostly its start and the watch's lag, while a power meter
#: reads a 30 s rep of a 30/15 set; two halves of one rep are two reps.
HOLD_MIN_REP_S = 60
HOLD_MIN_POWER_REP_S = 30
HOLD_MIN_REPS = 4
#: The most reps named one by one (20 x 100 m); a longer set, a 30/15's, gives the mean of each half.
LISTED_REPS = 20
#: The shortest rep whose last 30 s of heart rate say where it settled, and the shortest read on its mean instead:
#: from about 10 min heart rate drifts at a held output, and the climb is lost in the mean (E-S312, E-S65).
HOLD_MIN_HR_REP_S = 180
MEAN_HR_REP_S = 600
SETTLED_HR_S = 30
#: How far a swum rep's counted distance may be from the planned one: a missed or added length is 25 % of a 100, and
#: would read as a fade (E-S318).
SWIM_DISTANCE_TOLERANCE = 0.02
#: A yard pool swum for a plan in metres counts this share of it, and is no miscount, unless the count is a whole
#: number of 25 m lengths: 275 m for 300 is a length missed, and 274.3 is 300 yards.
YARD = 0.9144
POOL_LENGTH_M = 25
#: The fewest recoveries a median is said of.
RECOVERY_MIN_GAPS = 2
#: How far apart two halves' mean grades may be before a run's change of speed is not given: a point of grade
#: costs about 5 % of speed (E-S163), as much as the fades being read.
HALF_GRADE_DELTA_PCT = 0.5
#: The speed under which a rider at 0 W stands or walks beside the bike, and does not coast (E-S178, E-S319).
STILL_RIDE_MS = 2.0
#: The longest rep with no output target whose point is how it was moved: a stride, a sprint, a drill.
QUALITY_REP_MAX_S = 30

_KIND_WORDS = {"power": "power", "speed": "pace", "heart_rate": "heart rate"}
#: A rep's recorded artifacts that make its mean output a sensor fault.
_OUTPUT_FAULTS = frozenset({"power_spike", "speed_spike", "gps_noise"})
_HR_FAULTS = frozenset({"hr_spike", "hr_dropout"})

#: Why a figure is missing or weak, one sentence each. ``{n}`` is the count the caller fills.
_GAPS: dict[str, str] = {
    "no_recording": "No recording: a ticked session carries the plan's own minutes.",
    "totals_only": "No recording: only the session's totals are known, as for one typed into Garmin Connect.",
    "recording_flagged": "This recording was flagged as wrong.",
    "no_interval_analysis": "The recording holds no detail to find the planned reps in.",
    "no_reps_found": "The planned reps were not told apart in the recording. That does not show they were skipped.",
    "reps_not_found": "{n} of the planned reps could not be found in the recording. That does not show they were "
                      "skipped.",
    "reps_not_run": "The watch stepped through the workout, and {n} of the planned reps are not among its steps.",
    "output_not_recorded": "The recording has no {what} to compare with the target.",
    "no_anchor": "The threshold the target names had no value that day, so nothing was compared with it.",
    "anchor_not_used": "The threshold the target names was stale or provisional that day, so nothing was compared "
                       "with it.",
    "target_is_effort": "The target is an effort, which no recording measures.",
    "target_not_compared": "Reps not compared with their target: {n}.",
    "no_target": "The plan gives the work no intensity target.",
    "set_by_distance": "The work was set by distance, so its minutes were not compared by zone.",
    "zone_minutes_unread": "The recording's minutes were not kept by the zones the target names.",
    "hr_too_slow": "The reps are too short for heart rate to settle, so it was not compared with the target.",
    "target_anchor_stale": "The target rests on a stale threshold.",
    "target_anchor_provisional": "The target rests on a provisional threshold.",
    "faulty_reps": "Reps with a faulty signal: {n}. Their output is left out.",
    "hilly_reps": "Reps on steep or uneven ground are left out of the change across reps, and their pace says less "
                  "of the effort.",
    "reps_too_short": "The reps are too short to compare their output.",
    "swim_distance_off": "Reps whose recorded distance does not fit the plan: {n}. Their pace is left out.",
    "swim_timed_reps": "The reps were set by time, so a length counted wrong would read as a change of pace.",
    "swim_lap_times": "A swim watch can mistime a rep's start and end by seconds, so a small change may be the watch.",
    "pace_inferred": "Some rep times were estimated from the description, not stated.",
    "one_time_for_all_reps": "One time was given for all the reps, so no change across them is known.",
    "trainer_may_hold_power": "Indoors a trainer can hold the power, so steady power may not be the rider's pacing.",
    "treadmill_sets_speed": "On a treadmill the belt sets the speed, so a steady speed may not be the runner's pacing.",
    "pauses_unmarked": "This older recording does not mark its pauses, so its halves were not compared.",
    "cool_down_unplaced": "The planned cool-down could not be told from the work, so the halves were not compared.",
    "quality_not_observed": "How well the short reps or drills were done was not measured.",
    "wrist_heart_rate": "Heart rate came from the wrist, which reads poorly in hard efforts.",
    "hr_source_unknown": "Which sensor gave the heart rate is not known.",
    "no_set_log": "No sets were logged.",
    "no_rating": "No effort rating was given.",
    "no_words": "Nothing was written about it.",
    "no_word_at_all": "No effort rating was given and nothing was written about it.",
}


class ZoneMinutes(NamedTuple):
    """The whole recording's minutes against the zone some steady work was planned in
    (``execution._steady_zone_minutes``): one zone system, ``above`` and ``below`` None where its order is
    not known."""

    metric: str
    zone: str
    planned: float
    inside: float
    above: float | None
    below: float | None


class KeyPartInputs(BaseModel):
    """What the session's execution report already holds, handed over whole. The callables are read only where a
    rule needs them: a stream is one stored row, and most sessions need none."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True, extra="forbid")

    sport: str
    #: The plan's steps as authored, flattened (``execution._flat_plan``).
    plan: list[PlannedBout]
    declared_test: bool
    planned_minutes: float | None
    activity: ActivityResult
    #: The comparator's result (``adherence.adherence_to_dict``), None when it failed.
    adherence: Mapping[str, Any] | None
    #: The reps of the plan the recording shows as one continuous effort, 0 otherwise.
    reps_as_one_effort: int
    strength: StrengthExecutionSummary | None
    effort: ResolvedEffort
    report: SessionReport | None
    #: Whether the athlete commented on the planned session once it had begun.
    commented: bool
    #: The anchors the reps were compared on, those admitted stale or provisional by their status, and the
    #: zone sets, all of the session's own day.
    profile: Mapping[str, float]
    anchor_status: Mapping[str, str]
    zone_sets: Mapping[Any, Any]
    #: A step's estimated minutes and intensity, as the forecast reads them.
    size: Callable[[PlannedBout], tuple[float | None, float | None]]
    zone_minutes: Callable[[list[PlannedBout]], ZoneMinutes | None]
    stream: Callable[[], StreamPayload | None]


def key_part_facts(inputs: KeyPartInputs) -> KeyPartFacts:
    """The facts of one completed session's key part (the module docstring)."""
    return _KeyPart(inputs).facts()


class _KeyPart:
    """One session's facts while they are gathered: the gaps are added by whichever rule meets them, in the
    order the rules run, each once."""

    def __init__(self, inputs: KeyPartInputs) -> None:
        self.i = inputs
        self.recorded = inputs.activity.data_tier not in ("manual", "volume_only")
        self.gaps: dict[str, str] = {}
        #: Whether every part so far was read on its target's own metric (``measured``).
        self.read_whole = True
        self.hr_read = False

    def gap(self, code: str, **values: Any) -> None:
        self.gaps.setdefault(code, _GAPS[code].format(**values))

    def facts(self) -> KeyPartFacts:
        i = self.i
        work: list[str] = []
        held: list[str] = []
        recoveries: str | None = None
        strength: list[str] = []
        reps: _Reps | None = None
        if not self.recorded and not (i.sport == SportType.STRENGTH.value or i.activity.interval_analysis):
            self.gap("totals_only" if i.activity.data_tier == "volume_only" else "no_recording")
        if self.recorded and athlete_flagged(i.activity.anomalies):
            self.gap("recording_flagged")
            self.read_whole = False
        if i.sport == SportType.STRENGTH.value:
            strength = self._strength()
        elif i.sport in (SportType.RUN.value, SportType.BIKE.value, SportType.SWIM.value):
            read = comparator_plan(i.plan, declared_test=i.declared_test, zone_sets=dict(i.zone_sets))
            rep_steps = [b for b in read if b.intent == "work"]
            counted = prescribes_repetitions(rep_steps, declared_test=i.declared_test) if rep_steps else False
            rep_orders = {b.order for b in rep_steps} if counted else set()
            steady = [b for b in i.plan if b.intent == "work" and b.order not in rep_orders]
            if counted:
                reps = self._reps(rep_steps)
                if reps is not None:
                    work += self._rep_work(reps)
                    held += self._rep_hold(reps)
                    recoveries = self._recoveries(reps)
                elif not steady:
                    work += self._minutes_line()
            if steady or not counted:
                work += self._steady_work(steady, beside_reps=counted)
                if reps is not None or not counted:  # reps nobody found would be read as the steady part
                    held += self._steady_hold(steady, reps)
            self._quality(rep_steps if counted else [])
        else:
            work += self._minutes_line()
            self.read_whole = False
        effort = self._effort()
        if self.hr_read:
            if i.activity.hr_source is HrSource.WRIST_OPTICAL:
                self.gap("wrist_heart_rate")
            elif i.activity.hr_source in (None, HrSource.UNKNOWN):
                self.gap("hr_source_unknown")
        return KeyPartFacts(
            evidence=self._evidence(reps), work=work, held=held, recoveries=recoveries, strength=strength,
            effort=effort, not_observed=list(self.gaps.values()),
        )

    # ── how it is known ─────────────────────────────────────────────────────

    def _evidence(self, reps: "_Reps | None") -> Evidence:
        """The level of :data:`traen.schemas.key_part.Evidence` the session's key part is known at. A strength
        session's sets are never in its recording, so only its log or the athlete's words count."""
        i = self.i
        if i.sport == SportType.STRENGTH.value:
            if i.strength is not None and i.strength.exercises:
                return "logged"
        elif self.recorded:
            return "measured" if self.read_whole else "partly_measured"
        elif reps is not None and reps.paired and all(r.confidence == "high" for r in reps.paired):
            return "logged"  # a swim written down with its times
        elif i.activity.interval_analysis:
            return "reported"  # a swim described without them: the athlete's words, read into sets
        return "reported" if self._said_something() else "none"

    def _wrote(self) -> bool:
        i = self.i
        notes = i.report.notes if i.report is not None else None
        return bool((notes or i.activity.athlete_notes or "").strip()) or i.commented

    def _said_something(self) -> bool:
        """Words, or an answer about the hardest part. A session rating or a feel alone is not one, on a steady
        session either: RPE 3 says how hard the hour was, and nothing of what was done in it."""
        report = self.i.report
        return self._wrote() or (
            report is not None and (report.effort_label is not None or report.minutes_in_reserve is not None)
        )

    # ── reps ────────────────────────────────────────────────────────────────

    def _reps(self, rep_steps: list[PlannedBout]) -> "_Reps | None":
        """The comparator's pairs beside what the recording holds of each, or None when there are none to read
        (the reason is a gap)."""
        i = self.i
        adherence = i.adherence or {}
        analysis = i.activity.interval_analysis or {}
        if i.reps_as_one_effort:
            self.gap("no_reps_found")
        if not adherence.get("applicable"):
            self.read_whole = False
            if self.recorded:
                # A second-by-second recording has no analysis too: of a swim, or where under two efforts stood out.
                self.gap("no_reps_found" if analysis or i.activity.data_tier == "full" else "no_interval_analysis")
            return None
        try:
            comparisons = [BoutComparison.model_validate(c) for c in adherence.get("bout_comparisons") or []]
        except ValidationError:  # a stored comparison of an older shape (the fallback)
            self.read_whole = False
            self.gap("no_reps_found")
            return None
        bouts = {
            bout.get("start_sec"): bout
            for one in analysis.get("sets") or [] for bout in one.get("bouts") or []
        }
        spike = implausible_power_w(i.profile.get("ftp"))
        return _Reps(
            planned=rep_steps,
            pairs=[self._settled(_Rep.of(c, bouts, spike)) for c in comparisons if c.planned is not None],
            extras=[c for c in comparisons if c.planned is None],
            watch_steps=bool(analysis.get("watch_steps")),
            graded=prescribes_graded_stages(rep_steps, declared_test=i.declared_test),
        )

    def _settled(self, rep: "_Rep") -> "_Rep":
        """The rep with its last 30 s of heart rate read off the stored stream, where its target needs them and only
        the watch's step holds it: the detector found no rep there, so none of its figures were kept."""
        if rep.found or _target_kind(rep.planned) != "heart_rate" or not rep.lasts(HOLD_MIN_HR_REP_S) or (
                rep.actual.end_sec is None or (payload := self.i.stream()) is None):
            return rep
        end = int(rep.actual.end_sec // payload.step_s)
        beats = (payload.channels.get("hr") or [])[end - SETTLED_HR_S // payload.step_s: end]
        known = [beat for beat in beats if beat is not None]
        if not known or len(known) < MIN_HR_COVERAGE * len(beats):
            return rep
        return rep._replace(end_hr=statistics.fmean(known))

    def _rep_work(self, reps: "_Reps") -> list[str]:
        i = self.i
        extras = _beyond_drills(reps, i.plan)
        begun = _begun(reps, extras) if reps.watch_steps else []
        line = f"{len(reps.paired)} of {len(reps.planned)} planned reps found"
        # A swim's distance is a count of lengths, and says nothing of where the rep was stopped.
        if cut := sum(r.shorter(by_distance=i.sport != SportType.SWIM.value) for r in reps.paired):
            line += f", {cut} of them " + ("cut short" if reps.watch_steps else "shorter in the recording than planned")
        if begun:
            line += (f", and {len(begun)} begun and stopped before half (after "
                     f"{', '.join(duration_text(seconds) for seconds in begun)})")
        if len(extras) > len(begun):
            line += f", and {len(extras) - len(begun)} more"
        above = sum(r.outcome is BoutOutcome.NOT_REACHED for r in reps.pairs)
        if above:
            line += f"; {above} stages lie above the test's stopping point"
        lines = [line + "."]
        unfound = sum(r.outcome is BoutOutcome.MISSED for r in reps.pairs) - len(begun)
        if unfound and reps.watch_steps:
            self.gap("reps_not_run", n=unfound)
        elif unfound:
            self.gap("reps_not_found", n=unfound)
            self.read_whole = False

        on_target: list[_Rep] = []
        faulty = [r for r in reps.paired if (kind := r.target_kind or _target_kind(r.planned)) and r.faulty(kind)
                  and not (kind == "heart_rate" and i.activity.avg_hr is None)]  # no sensor is a gap of its own
        if faulty:
            self.read_whole = False
            self.gap("faulty_reps", n=len(faulty))
        if miscounted := self._miscounted(reps.paired):
            self.read_whole = False
            self.gap("swim_distance_off", n=len(miscounted))
        sound = [r for r in reps.paired if r not in faulty and r not in miscounted]
        compared: list[_Rep] = []
        for kind in dict.fromkeys(r.target_kind for r in sound if r.off_target is not None):
            same = [r for r in sound if r.off_target is not None and r.target_kind == kind]
            compared += same
            on = [r for r in same if abs(r.off_target or 0.0) <= TARGET_TOLERANCE_PCT]
            on_target += on
            under = sum((r.off_target or 0.0) < -TARGET_TOLERANCE_PCT for r in same)
            mean = 100.0 * statistics.fmean(r.off_target or 0.0 for r in same)
            lines.append(
                f"Against the target {_KIND_WORDS[kind or 'speed']}{_hr_basis(kind, same)}: {len(on)} within "
                f"{100 * TARGET_TOLERANCE_PCT:.0f} %, {under} under, {len(same) - len(on) - under} over; "
                f"the mean deviation is {mean:+.1f} %{_SPEED_NOTE if kind == 'speed' else ''}."
            )
            self._target_read(kind, same)
        for zone, same in self._zone_reps(sound).items():
            compared += [r for r, _ in same]
            on_target += [r for r, where in same if where == "in"]
            counts = {where: sum(w == where for _, w in same) for where in ("in", "below", "above")}
            how = _hr_basis(zone.kind, [r for r, _ in same])
            lines.append(
                f"Against {_KIND_WORDS[zone.kind]} zone {zone.name} ({zone.bounds(i.sport)}){how}: "
                f"{counts['in']} in it, {counts['below']} below, {counts['above']} above."
            )
            self._target_read(zone.kind, [r for r, _ in same])
        left = [r for r in sound if r not in compared]
        if left:
            self.read_whole = False
            self._why_not_compared(left)
        if minutes := _minutes_done(reps, on_target if compared else None):
            lines.append(minutes)
        return lines

    def _target_read(self, kind: str | None, reps: "list[_Rep]") -> None:
        """What weakens a comparison that was made: the anchor behind it, the sensor, a swim's estimated time."""
        if kind == "heart_rate":
            self.hr_read = True
            self.read_whole = self.read_whole and self.i.activity.hr_source is not HrSource.WRIST_OPTICAL
        elif self.i.sport == SportType.RUN.value and any(r.confidence == "low" for r in reps):
            self.read_whole = False
            self.gap("hilly_reps")
        elif self.i.sport == SportType.SWIM.value and any("inferred_pace" in r.artifacts for r in reps):
            self.gap("pace_inferred")
        self._anchor_gaps([r.planned for r in reps])

    def _anchor_gaps(self, steps: list[PlannedBout]) -> None:
        for step in steps:
            if (status := self._anchor_status(step)) is not None:
                self.gap("target_anchor_provisional" if "provisional" in status else "target_anchor_stale")

    def _anchor_status(self, step: PlannedBout) -> str | None:
        return self.i.anchor_status.get(canonical_of(step.intensity_of) or "") if step.intensity_of else None

    def _zone_reps(self, reps: "list[_Rep]") -> "dict[_Zone, list[tuple[_Rep, str]]]":
        """The reps prescribed in a zone, each below, in or above it on that day's threshold. The comparator compares
        no zone target, and grades such a rep on its length."""
        out: dict[_Zone, list[tuple[_Rep, str]]] = {}
        for rep in reps:
            if rep.deviation is not None or not rep.planned.intensity_zone:
                continue
            zone = _zone_of(rep.planned, self.i)
            value = None if zone is None else rep.value(zone.kind)
            if zone is None or value is None:
                continue
            where = "below" if value < zone.low else "above" if zone.high is not None and value >= zone.high else "in"
            out.setdefault(zone, []).append((rep, where))
        return out

    def _why_not_compared(self, reps: "list[_Rep]") -> None:
        """One gap per reason these reps' output was not compared with a target."""
        reasons: dict[str, int] = {}
        for rep in reps:
            step = rep.planned
            kind = _target_kind(step)
            if kind is None:
                reason = "target_is_effort" if step.rpe_min is not None or step.rpe_max is not None else "no_target"
            elif kind == "heart_rate" and rep.actual.avg_hr is not None and not rep.lasts(HOLD_MIN_HR_REP_S):
                reason = "hr_too_slow"
            elif rep.value(kind) is None and not (kind == "heart_rate" and self.i.activity.avg_hr is not None):
                reason = f"output:{_KIND_WORDS[kind]}"
            elif self.i.profile.get(canonical_of(step.intensity_of) or "") is None:
                reason = "no_anchor" if self._anchor_status(step) is None else "anchor_not_used"
            else:
                reason = "target_not_compared"
            reasons[reason] = reasons.get(reason, 0) + 1
        for reason, n in reasons.items():
            if reason.startswith("output:"):
                self.gap("output_not_recorded", what=reason.removeprefix("output:"))
            else:
                self.gap(reason, n=n)

    def _rep_hold(self, reps: "_Reps") -> list[str]:
        """How the like reps' output went from early to late (E-S310): the one reading of a fade. The set read is
        the reps of one planned size and target with the most planned work; never a progression, a graded ladder
        or reps with no target at all, whose output is meant to move or was left open."""
        i = self.i
        like = self._like_reps(reps)
        if len(like) < 2:
            return []
        kind = "power" if i.sport == SportType.BIKE.value else "speed"
        shortest = HOLD_MIN_POWER_REP_S if kind == "power" else HOLD_MIN_REP_S
        long = [r for r in like if r.whole_sec >= shortest]
        if len(long) < 2:
            self.gap("reps_too_short")
            return []
        sound = [r for r in long if not r.faulty(kind)]
        if len(sound) < len(long):
            self.gap("faulty_reps", n=len(long) - len(sound))
        if i.sport == SportType.SWIM.value:
            read = self._swum(sound)
            if len(read) < 2 <= len(self._miscounted(sound)) and len(sound) <= LISTED_REPS and all(
                    r.actual.distance_m for r in sound):
                self.gap("swim_lap_times")  # the counts are off, and the clock still stands
                return [f"Times of {len(sound)} reps planned at {_size(sound[0].planned)}, which the watch counted as "
                        f"{', '.join(f'{r.actual.distance_m:g}' for r in sound)} m, in order: "
                        f"{', '.join(clock_text(r.actual.duration_sec) for r in sound)}."]
        else:
            read = [r for r in sound if r.output_source == kind and r.confidence == "high" and r.value(kind)]
            if any(r.output_source == kind and r.confidence == "low" for r in sound):
                self.gap("hilly_reps")
        if len(read) < 2:
            return []
        values = [r.value(kind) or 0.0 for r in read]
        half = len(values) // 2
        what = f"{_KIND_WORDS[kind].capitalize()} of {len(read)} like reps of {_size(read[0].planned)}"
        if len(values) <= LISTED_REPS:
            lines = [f"{what}, in order: {_outputs(values, kind, i.sport)}."]
        else:
            means = [statistics.fmean(values[:half]), statistics.fmean(values[-half:])]
            lines = [f"{what}, the first half's mean and the second's: "
                     f"{_outputs(means, kind, i.sport, joiner=' and ')}."]
        halves = _climb_apart(read[:half], read[-half:]) if kind == "speed" else None
        said = [] if halves is None else [f"the first half of them climbed at {halves[0]:+.1f} % and the second at "
                                          f"{halves[1]:+.1f} %, so their change in pace is not given"]
        if len(values) >= HOLD_MIN_REPS:
            by_half, last = hold_changes(values)
            if halves is None:
                said.append(f"from the first half of them to the second {_noun(kind)} {_moved(by_half)}")
            ends = _climb_apart(read[:-1], read[-1:]) if kind == "speed" else None
            said.append(f"the last against the others, {_noun(kind)} {_moved(last)}" if ends is None else
                        f"the last climbed at {ends[1]:+.1f} % and the others at {ends[0]:+.1f} %, so its change in "
                        "pace is not given")
        if said:
            lines.append(f"{said[0][0].upper()}{'; '.join(said)[1:]}.")
        lines += _free_to_fall([read[0].planned])
        self._indoor_gap(kind)
        first, last_rep = read[0], read[-1]
        if i.sport != SportType.SWIM.value and first.settled_hr and last_rep.settled_hr:
            self.hr_read = True
            lines.append(
                "Heart rate at the end of the first and the last of them: "
                f"{_outputs([first.settled_hr, last_rep.settled_hr], 'heart_rate', i.sport, joiner=' and ')}, "
                f"at {_outputs([values[0], values[-1]], kind, i.sport, joiner=' and ')}."
            )
        return lines

    def _swum(self, reps: "list[_Rep]") -> "list[_Rep]":
        """The swum reps whose pace can be set beside another's. A watch's count is right far more often than its
        lap times (E-S38, E-S318), so its reps stand where they count one distance, with the timing said; a
        written rep where its time was stated, and not one time for them all."""
        if self.recorded:
            off = self._miscounted(reps)
            read = [r for r in reps if r.value("speed") and r.actual.distance_m and r not in off]
            if len(read) >= 2 and not read[0].planned.distance_meters:
                self.gap("swim_timed_reps")
            if len(read) >= 2:
                self.gap("swim_lap_times")
            return read
        if any("inferred_pace" in r.artifacts for r in reps):
            self.gap("pace_inferred")
            return []
        if len({r.actual.duration_sec for r in reps}) == 1:
            self.gap("one_time_for_all_reps")
            return []
        return [r for r in reps if r.value("speed")]

    def _miscounted(self, reps: "list[_Rep]") -> "list[_Rep]":
        """The reps of a watch-recorded swim whose pace is a wrong count of lengths (E-S318): those whose distance is
        neither the planned one nor the same number in yards."""
        if self.i.sport != SportType.SWIM.value or not self.recorded:
            return []
        return [r for r in reps if r.planned.distance_meters and r.actual.distance_m
                and not _fits(r.actual.distance_m, r.planned.distance_meters)]

    def _like_reps(self, reps: "_Reps") -> "list[_Rep]":
        """The paired reps of the set :meth:`_rep_hold` reads, in recorded order."""
        if reps.graded:
            return []
        groups: dict[tuple, list[PlannedBout]] = {}
        for step in reps.planned:
            if not step.is_progression and (_target_kind(step) or step.rpe_min is not None or step.rpe_max is not None):
                groups.setdefault(_likeness(step), []).append(step)
        if not groups:
            return []

        def weight(key: tuple) -> tuple[float, float]:
            sizes = [self.i.size(step) for step in groups[key]]
            return sum(minutes or 0.0 for minutes, _ in sizes), max(intensity or 0.0 for _, intensity in sizes)

        chosen = max(groups, key=weight)
        return sorted(
            (r for r in reps.paired if not r.planned.is_progression and _likeness(r.planned) == chosen),
            key=lambda r: r.actual.order if r.actual is not None else 0,
        )

    def _recoveries(self, reps: "_Reps") -> str | None:
        """The recoveries taken beside the prescribed ones (E-S313): each from a rep's end to the start of the next
        planned rep, both found and nothing between them, the plan timing every step between. Not on a swim, whose
        rests are the clock's, nor where the reps were found on heart rate, which lags both ends."""
        i = self.i
        if i.sport not in (SportType.RUN.value, SportType.BIKE.value) or not self.recorded:
            return None
        if not reps.watch_steps and any(r.output_source == "none" for r in reps.paired):
            return None
        extras = [c.actual.start_sec for c in reps.extras if c.actual is not None]
        between = [start for start in extras if start is not None]
        by_order = {r.planned.order: r for r in reps.paired}
        taken: list[float] = []
        asked: list[float] = []
        for step, following in zip(reps.planned, reps.planned[1:], strict=False):
            one, two = by_order.get(step.order), by_order.get(following.order)
            if one is None or two is None or one.actual is None or two.actual is None:
                continue
            start, end = one.actual.end_sec, two.actual.start_sec
            rests = [b.duration_seconds for b in i.plan if step.order < b.order < following.order]
            if start is None or end is None or end < start or not rests or not all(rests):
                continue
            if any(start <= extra < end for extra in between):
                continue
            taken.append(float(end - start))
            asked.append(float(sum(r or 0.0 for r in rests)))
        if len(taken) < RECOVERY_MIN_GAPS:
            return None
        return (f"Recoveries: {duration_text(statistics.median(taken))} taken against "
                f"{duration_text(statistics.median(asked))} prescribed (medians of {len(taken)}).")

    # ── steady work ─────────────────────────────────────────────────────────

    def _minutes_line(self) -> list[str]:
        done, planned = self.i.activity.duration_minutes, self.i.planned_minutes
        if not done:
            return []
        beside = f" against {planned:.0f} planned" if planned else ""
        if not self.recorded:
            return [f"{done:.0f} min entered{beside}, warm-up and cool-down included."]
        return [f"The whole recording is {done:.0f} min{beside}, warm-up and cool-down included."]

    def _steady_work(self, steps: list[PlannedBout], *, beside_reps: bool) -> list[str]:
        """The whole recording's minutes, and those in, above and below the zone the steady work was planned in.
        Whole recording against work alone, so never as a share: a warm-up is not work below target."""
        lines = self._minutes_line()
        if (asked := self._distance_line(steps)) is not None:
            lines.append(asked)
        zone = self.i.zone_minutes(steps) if steps and self.recorded else None
        if zone is not None:
            name = f"{ZONE_METRIC_LABELS.get(zone.metric, zone.metric)} {zone.zone}"
            split = "" if zone.above is None or zone.below is None else (
                f", {zone.above:.0f} above it and {zone.below:.0f} below it")
            what = "The steady part" if beside_reps else "The work"
            lines.append(f"{what} was planned for {zone.planned:.0f} min in {name}; the whole recording has "
                         f"{zone.inside:.0f} min there{split}.")
            if zone.metric == "heart_rate":
                self.hr_read = True
                self.read_whole = self.read_whole and self.i.activity.hr_source is not HrSource.WRIST_OPTICAL
            self._anchor_gaps(steps)
            return lines
        self.read_whole = False
        if steps and self.recorded:
            self._why_steady_unread(steps)
        return lines

    def _distance_line(self, steps: list[PlannedBout]) -> str | None:
        """The distance some work was set by, beside the whole recording's."""
        done = self.i.activity.distance_km
        if not steps or not done or not all(step.distance_meters for step in steps):
            return None
        asked = sum(float(step.distance_meters or 0.0) for step in steps) / 1000
        return (f"The work was planned as {asked:.2f} km; the whole {'recording' if self.recorded else 'entry'} "
                f"is {done:.2f} km.")

    def _why_steady_unread(self, steps: list[PlannedBout]) -> None:
        kinds = [kind for step in steps if (kind := _target_kind(step)) is not None]
        if not kinds:
            effort = any(step.rpe_min is not None or step.rpe_max is not None for step in steps)
            self.gap("target_is_effort" if effort else "no_target")
            return
        activity = self.i.activity
        recorded = {"power": activity.avg_power, "speed": activity.distance_km, "heart_rate": activity.avg_hr}
        if not recorded[kinds[0]] or self.i.sport == SportType.SWIM.value:
            self.gap("output_not_recorded", what=_KIND_WORDS[kinds[0]] + " by zone")
        elif all(self.i.profile.get(canonical_of(step.intensity_of) or "") is None for step in steps
                 if _target_kind(step) is not None):
            self.gap("no_anchor" if not any(map(self._anchor_status, steps)) else "anchor_not_used")
        else:
            self.gap("zone_minutes_unread" if any(step.duration_seconds for step in steps) else "set_by_distance")

    def _steady_hold(self, steps: list[PlannedBout], reps: "_Reps | None") -> list[str]:
        """The steady part's second half against its first, off the stored stream (E-S186's floors): what was
        ridden or run, and the heart rate it took. Served where decoupling is refused, because output and heart
        rate falling together is the athlete easing off, and that is the fact here."""
        i = self.i
        if not self.recorded or i.sport not in (SportType.RUN.value, SportType.BIKE.value):
            return []
        if (i.activity.duration_minutes or 0) * 60 < DECOUPLING_MIN_WARMUP_S + 2 * DECOUPLING_MIN_PAIRS_PER_HALF:
            return []
        until: float | None = None
        if reps is not None:
            first = min((r.actual.start_sec for r in reps.paired
                         if r.actual is not None and r.actual.start_sec is not None), default=None)
            if first is None or not steps or steps[-1].order > reps.planned[0].order:
                return []  # the steady part is not what ran before the first rep
            until = float(first)
        kind = "power" if i.sport == SportType.BIKE.value else "speed"
        payload = i.stream()
        if payload is None or not payload.channels.get(kind):
            return []
        if kind == "power" and payload.pause_masked is None:
            self.gap("pauses_unmarked")  # a stop stands in it as 0 W, and would read as a fade
            return []
        timed = _timed(payload, kind, until)
        placed = (len(timed), "") if until is not None else _work_end(i.plan, timed)
        if placed is None:
            self.gap("cool_down_unplaced")
            return []
        end, cool_down = placed
        part = [second for second in timed[_work_start(i.plan, timed):end] if not second.still]
        mid = len(part) // 2
        one, two = _half(part[:mid]), _half(part[mid:])
        if one is None or two is None:
            return []
        parts = [self._halves_text(kind, one, two)]
        if one.hr is not None and two.hr is not None:
            self.hr_read = True
            parts.append(f"heart rate {one.hr:.0f} to {two.hr:.0f} bpm")
        if (easier := _easier_end(part, kind)) is not None:
            parts.append(easier)
        drift = decoupling_pct(i.activity) if until is None else None
        if drift is not None:
            parts.append(f"decoupling of the recording {drift:.1f} %")
        self._indoor_gap(kind)
        lines = [f"The steady part's first half to its second, warm-up{cool_down or ''} left out: {'; '.join(parts)}."]
        if cool_down is None:
            lines.append("The recording is shorter than the plan, so some of the planned cool-down may be in the "
                         "second half.")
        return lines + _free_to_fall(steps)

    def _halves_text(self, kind: str, one: "_Half", two: "_Half") -> str:
        """The halves' output and its change. Where they climb differently a pace gets its two grades and no
        percentage; power is the rider's own on any ground, but a descent is coasted, so its grades are said."""
        text = _outputs([one.output, two.output], kind, self.i.sport, joiner=" to ")
        moved = f"{_noun(kind)} {_moved(100.0 * (two.output - one.output) / one.output)}"
        if one.grade is None or two.grade is None:
            return f"{text}: {moved}"
        grades = f"at mean grades of {one.grade:+.1f} and {two.grade:+.1f} %"
        if abs(two.grade - one.grade) < HALF_GRADE_DELTA_PCT:
            return f"{text}: {moved}" if kind == "power" else f"{text} {grades}: {moved}"
        if kind == "power":
            return f"{text} {grades}: {moved}, and the halves climb differently"
        return f"{text} {grades}: the halves climb differently, so their change in pace is not given"

    def _indoor_gap(self, kind: str) -> None:
        if self.i.sport != SportType.SWIM.value and _indoors(self.i.activity):
            self.gap("trainer_may_hold_power" if kind == "power" else "treadmill_sets_speed")

    def _quality(self, reps: list[PlannedBout]) -> None:
        technique = any(b.intent in ("technique", "activation") for b in self.i.plan)
        short = any(b.duration_seconds is not None and b.duration_seconds <= QUALITY_REP_MAX_S
                    and _target_kind(b) is None for b in reps)
        if technique or short:
            self.gap("quality_not_observed")

    # ── strength and the athlete's word ─────────────────────────────────────

    def _strength(self) -> list[str]:
        """The set log's counts, the sets ticked apart from those entered (a tick says the plan was done, and
        nothing of what was left), and the reps left beside the planned range."""
        summary = self.i.strength
        if summary is None or not summary.exercises:
            self.gap("no_set_log")
            return []
        rows = [s for exercise in summary.exercises for s in exercise.sets]
        done = [s for s in rows if s.actual is not None and s.actual.status in PERFORMED]
        ticked = sum(s.actual is not None and s.actual.status == "as_prescribed" for s in done)
        lines = [strength_line(summary) + "."]
        if done:
            lines.append(f"Sets ticked as planned: {ticked}; entered with their own numbers: {len(done) - ticked}.")
        for exercise in summary.exercises:
            if (line := _reps_left(exercise.title, exercise.sets)) is not None:
                lines.append(line)
        return lines

    def _effort(self) -> list[str]:
        """What the athlete said of the effort, each about what it was asked about: the rating of the whole
        session, the rest of its hardest part. Never beside an expected rating: none is known for a session."""
        i = self.i
        lines: list[str] = []
        if i.effort.rpe is not None:
            by = "on the watch" if i.effort.rpe_source == "watch" else "by the athlete"
            lines.append(f"The whole session was rated {i.effort.rpe:g} of 10 {by}.")
        report = i.report
        if report is not None:
            hardest = [text for text in (
                f"effort {report.effort_label.replace('_', ' ')}" if report.effort_label else None,
                None if report.fresh is None else f"{'rested' if report.fresh else 'not rested'} when it began",
                None if report.minutes_in_reserve is None
                else f"could have held it {report.minutes_in_reserve} min more",
            ) if text]
            if hardest:
                lines.append(f"The hardest part, by the athlete: {', '.join(hardest)}.")
        if self._wrote():
            lines.append("The athlete wrote about it.")
        if i.effort.rpe is None:
            self.gap("no_rating" if self._wrote() else "no_word_at_all")
        elif not self._wrote():
            self.gap("no_words")
        return lines


# ── the reps ────────────────────────────────────────────────────────────────

#: Beside a mean deviation of a pace target, whose sign reads the other way round on a clock.
_SPEED_NOTE = " in speed, plus for faster"


class _Rep(NamedTuple):
    """One planned rep, what was found of it, and how well its output was recorded."""

    planned: PlannedBout
    actual: Any
    outcome: BoutOutcome
    deviation: float | None
    target_kind: str | None
    output_source: str
    confidence: str
    artifacts: frozenset[str]
    end_hr: float | None
    grade: float | None
    #: Whether the detector found the rep, so its own figures were kept; False on a watch's step it made none of.
    found: bool

    @classmethod
    def of(cls, comparison: BoutComparison, bouts: Mapping[Any, Mapping[str, Any]], spike_w: float) -> "_Rep":
        actual = comparison.actual
        bout = bouts.get(actual.start_sec, {}) if actual is not None and actual.start_sec is not None else {}
        quality = bout.get("quality") or {}
        artifacts = set(quality.get("artifacts") or []) - {"power_spike"}  # twice FTP is a sprint, or a hard start
        if (bout.get("max_power") or 0) > spike_w:
            artifacts.add("power_spike")
        if quality.get("hr_valid"):
            artifacts.discard("hr_dropout")  # a pause's few seconds: the rep's heart rate was read all the same
        hr = bout.get("end_hr") if quality.get("hr_valid") and not artifacts & _HR_FAULTS else None
        return cls(
            planned=comparison.planned, actual=actual, outcome=comparison.outcome,
            deviation=comparison.target_delta_pct, target_kind=comparison.target_metric,
            output_source=quality.get("output_source") or "none",
            confidence=quality.get("output_confidence") or "none", artifacts=frozenset(artifacts),
            end_hr=hr, grade=quality.get("avg_grade_pct"), found=bool(bout),
        )

    def faulty(self, kind: str | None) -> bool:
        """Whether the sensor behind this metric failed in the rep, so its mean is a fault and no output."""
        return kind is not None and bool(self.artifacts & (_HR_FAULTS if kind == "heart_rate" else _OUTPUT_FAULTS))

    def lasts(self, seconds: float) -> bool:
        """Whether the rep ran this long, a lap's rounding allowed for (E-S131)."""
        return self.actual is not None and self.actual.duration_sec + DURATION_TOLERANCE_MIN_S >= seconds

    def shorter(self, *, by_distance: bool) -> bool:
        """Whether the rep is under its planned size by more than the comparator allows (E-S131)."""
        asked, metres = self.planned.duration_seconds, self.planned.distance_meters
        if asked:
            return not self.lasts(asked) and self.actual.duration_sec < asked * (1 - DURATION_TOLERANCE_PCT)
        return bool(by_distance and metres and self.actual.distance_m) and (
            self.actual.distance_m < metres * (1 - DISTANCE_TOLERANCE_PCT))

    @property
    def whole_sec(self) -> float:
        """How long the rep was planned to take: a distance's time is the one its recorded pace gives the whole."""
        metres, done = self.planned.distance_meters, self.actual.distance_m
        return self.planned.duration_seconds or self.actual.duration_sec * (metres / done if metres and done else 1)

    @property
    def settled_hr(self) -> float | None:
        """Where the rep's heart rate settled: its last 30 s, of a rep long enough to settle in (E-S312)."""
        return self.end_hr if self.lasts(HOLD_MIN_HR_REP_S) else None

    @property
    def off_target(self) -> float | None:
        """How far the rep was from its target, as a share of it: the comparator's figure, a heart rate's read
        again on where it settled, since the comparator reads the rep's whole mean."""
        if self.deviation is None or self.target_kind != "heart_rate":
            return self.deviation
        settled, mean = self.value("heart_rate"), self.actual.avg_hr
        return None if settled is None or not mean else settled * (1 + self.deviation) / mean - 1

    def value(self, kind: str) -> float | None:
        """The rep's output on one metric: its mean, and for a heart rate where it settled, or its mean in a rep
        long enough to drift (E-S312)."""
        if self.actual is None:
            return None
        if kind == "heart_rate":
            return self.actual.avg_hr if self.lasts(MEAN_HR_REP_S) else self.settled_hr
        return self.actual.avg_power if kind == "power" else self.actual.avg_speed


class _Reps(NamedTuple):
    planned: list[PlannedBout]
    pairs: list[_Rep]
    extras: list[BoutComparison]
    watch_steps: bool
    graded: bool

    @property
    def paired(self) -> list[_Rep]:
        return [r for r in self.pairs if r.actual is not None]


class _Zone(NamedTuple):
    kind: str
    name: str
    low: float
    high: float | None

    def bounds(self, sport: str) -> str:
        if self.high is None:
            return f"from {_outputs([self.low], self.kind, sport)}"
        return _outputs([self.low, self.high], self.kind, sport, joiner=" to ")


def _target_kind(step: PlannedBout) -> str | None:
    """The metric the step's intensity target is on, None when it states none a recording can be held to."""
    if not step.intensity_of or all(
        mode is None for mode in (step.intensity_percent, step.intensity_zone, step.intensity_offset)
    ):
        return None
    if step.intensity_offset is not None and not offset_resolvable(step.intensity_of):
        return None
    try:
        return kind_for(canonical_of(step.intensity_of) or step.intensity_of)
    except KeyError:
        return None


def _zone_of(step: PlannedBout, inputs: KeyPartInputs) -> _Zone | None:
    """A zone target's bounds in its metric's own unit on the session's day, None without the anchor or its zones."""
    try:
        resolved = resolve_intensity(
            IntensityTarget(zone=step.intensity_zone, of=step.intensity_of or ""), dict(inputs.profile),
            dict(inputs.zone_sets),
        )
    except (ValueError, KeyError):
        return None
    upper = resolved.get("upper")
    return _Zone(str(resolved["kind"]), str(step.intensity_zone), float(resolved["lower"]),
                 float(upper) if upper is not None else None)


def _likeness(step: PlannedBout) -> tuple:
    """What makes two planned reps the same work: size and target."""
    return (step.duration_seconds, step.distance_meters, step.intensity_zone, step.intensity_percent,
            step.intensity_of, step.intensity_offset, step.rpe_min, step.rpe_max)


def _beyond_drills(reps: _Reps, plan: list[PlannedBout]) -> list[Any]:
    """What was recorded beyond the reps, each planned drill taking the first one of its size: the comparator pairs
    the work alone, so a drill run as planned comes back as an extra."""
    drills = [step for step in plan if step.intent in ("technique", "activation")]
    beyond = []
    for extra in (c.actual for c in reps.extras):
        run = next((d for d in drills if abs(_share(d, extra) - 1) <= DURATION_TOLERANCE_PCT), None)
        if run is None:
            beyond.append(extra)
        else:
            drills.remove(run)
    return beyond


def _begun(reps: _Reps, extras: list[Any]) -> list[int]:
    """The seconds of each planned rep the watch stepped into and the athlete left before half. The comparator pairs no
    rep under half its planned size, so each is a step of its own beside a rep that was not run: matched on size, since
    among like reps nothing says which one it was. ``extras`` holds no planned drill, which is that short."""
    missing = [r.planned for r in reps.pairs if r.outcome is BoutOutcome.MISSED]
    begun: list[int] = []
    for extra in extras:
        for step in missing:
            if 0 < _share(step, extra) < 0.5:
                missing.remove(step)
                begun.append(extra.duration_sec)
                break
    return begun


def _share(step: PlannedBout, actual: Any) -> float:
    """How much of a step's planned size a recorded one holds, 0 where either's is not known."""
    if step.duration_seconds:
        return actual.duration_sec / step.duration_seconds
    return (actual.distance_m or 0.0) / step.distance_meters if step.distance_meters else 0.0


def _fits(counted: float, planned: float) -> bool:
    """Whether a swum rep's counted distance is the planned one, or the same number in yards (:data:`YARD`)."""
    if abs(counted / planned - 1) <= SWIM_DISTANCE_TOLERANCE:
        return True
    in_metres = abs(counted - POOL_LENGTH_M * round(counted / POOL_LENGTH_M)) < 0.5
    return not in_metres and abs(counted / (planned * YARD) - 1) <= SWIM_DISTANCE_TOLERANCE


def _hr_basis(kind: str | None, reps: list[_Rep]) -> str:
    """What a heart rate held against a target was read on (:meth:`_Rep.value`), empty for any other metric."""
    if kind != "heart_rate":
        return ""
    long = [r.lasts(MEAN_HR_REP_S) for r in reps]
    return ", by each rep's " + ("mean" if all(long) else "last 30 s, or its mean from 10 min on" if any(long)
                                 else "last 30 s")


def _climb_apart(one: list[_Rep], two: list[_Rep]) -> tuple[float, float] | None:
    """The mean grades of two groups of reps, where they differ enough to move the pace; None where they do not, or
    either's is not known."""
    grades = [statistics.fmean(known) for part in (one, two)
              if (known := [r.grade for r in part if r.grade is not None])]
    if len(grades) < 2 or abs(grades[1] - grades[0]) < HALF_GRADE_DELTA_PCT:
        return None
    return grades[0], grades[1]


def _free_to_fall(steps: list[PlannedBout]) -> list[str]:
    """The sentence that stands beside a fall in output where holding the target asks for one (E-S317): work all set
    on a heart rate, or all on an effort."""
    kinds = {_target_kind(step) or ("effort" if step.rpe_min is not None or step.rpe_max is not None else None)
             for step in steps}
    word = {"heart_rate": "a heart rate", "effort": "an effort"}.get(kinds.pop() or "") if len(kinds) == 1 else None
    return [] if word is None else [f"The target was {word}, so the output may fall while the target is held."]


def hold_changes(values: list[float]) -> tuple[float, float]:
    """``(half to half, last against the others)``, in percent of what each is compared with, minus for output
    that fell: THE reading of how a set held, over :data:`HOLD_MIN_REPS` or more like reps in order (E-S310).
    An odd set's middle rep is in neither half."""
    half = len(values) // 2
    first, second = statistics.fmean(values[:half]), statistics.fmean(values[-half:])
    rest = statistics.fmean(values[:-1])
    return 100.0 * (second - first) / first, 100.0 * (values[-1] - rest) / rest


def _minutes_done(reps: _Reps, on_target: list[_Rep] | None) -> str | None:
    """The planned work the found reps hold, in minutes, or in metres where the plan states no time."""
    actual = [r.actual for r in reps.paired]
    if all(b.duration_seconds for b in reps.planned):
        planned = sum(b.duration_seconds or 0.0 for b in reps.planned)
        found = sum(a.duration_sec for a in actual)
        done = f"The reps found hold {duration_text(found)} of the {duration_text(planned)} planned"
    elif all(b.distance_meters for b in reps.planned) and all(a.distance_m for a in actual):
        planned = sum(float(b.distance_meters or 0) for b in reps.planned)
        done = f"The reps found hold {sum(float(a.distance_m) for a in actual):,.0f} of the {planned:,.0f} m planned"
    else:
        return None
    if not actual:
        return None
    if on_target is None:
        return done + "."
    seconds = sum(r.actual.duration_sec for r in on_target)
    return f"{done}, {duration_text(seconds) if seconds else 'none'} of it on target."


# ── the steady halves ───────────────────────────────────────────────────────


class _Second(NamedTuple):
    """One second of the watch's timer off the stored stream, as ``decoupling_tail`` reads a recording's."""

    hr: float | None
    output: float | None
    grade: float | None
    #: Metres covered since the start, as the watch counted them.
    distance: float | None
    #: Whether the athlete stood while the timer ran.
    still: bool


class _Half(NamedTuple):
    output: float
    hr: float | None
    grade: float | None


def _timed(payload: StreamPayload, kind: str, until: float | None) -> list[_Second]:
    """The recording's seconds on the watch's timer, up to ``until`` (the first rep of a set that follows the steady
    part), and to the last one in motion. A planned minute is a minute of the timer, so the plan's steps are placed on
    these. A stop with the timer running is stored as 0, no output and no speed, and would read as a fade in the half
    it fell in (E-S319), so it is marked; a rider who coasts has a speed, and that second counts."""
    output = payload.channels[kind]
    blank: list[float | None] = [None] * len(output)
    hr, grade, distance, speed = (
        payload.channels.get(name) or blank for name in ("hr", "grade", "distance", "speed"))
    end = len(output) if until is None else min(len(output), int(until // payload.step_s))
    timed: list[_Second] = []
    for beat, value, slope, metres, pace in zip(
            hr[:end], output[:end], grade[:end], distance[:end], speed[:end], strict=True):
        if beat is None and (value is None or (value == 0 and payload.pause_masked is None)):
            continue  # a pause holds neither, and one in an old recording holds 0
        still = not value and (value == 0 or pace == 0) and (pace or 0.0) < STILL_RIDE_MS
        read = value if value is not None and (kind == "power" or value > 0) else None
        timed += [_Second(beat, read, slope, metres, still)] * payload.step_s
    while timed and timed[-1].still:
        timed.pop()  # stood at the door before the watch was stopped
    return timed


def _steps_end(steps: list[PlannedBout], timed: list[_Second], at: int) -> int | None:
    """The timer second at which ``steps``, begun at ``at``, were planned to end: each by its time, or by its
    distance on the watch's count. None where a step has neither to read, or the recording stops counting."""
    for step in steps:
        if at >= len(timed):
            return at  # stopped before this step began
        if step.duration_seconds:
            at += int(step.duration_seconds)
            continue
        here = timed[at].distance
        if not step.distance_meters or here is None:
            return None
        goal = here + float(step.distance_meters)
        at = next((n for n in range(at, len(timed)) if (timed[n].distance or 0.0) >= goal), len(timed))
    return at


def _work_start(plan: list[PlannedBout], timed: list[_Second]) -> int:
    """Where the steady part begins: after the planned warm-up, and after 10 min at least (E-S186)."""
    warm_up = _steps_end([b for b in plan if b.intent == "warmup"], timed, 0)
    return max(DECOUPLING_MIN_WARMUP_S, warm_up or 0)


def _steps_start(steps: list[PlannedBout], timed: list[_Second]) -> int | None:
    """The timer second at which ``steps``, ended with the recording, began: :func:`_steps_end` read backwards."""
    at = len(timed)
    for step in reversed(steps):
        if at <= 0:
            return 0
        if step.duration_seconds:
            at -= int(step.duration_seconds)
            continue
        here = timed[at - 1].distance
        if not step.distance_meters or here is None:
            return None
        goal = here - float(step.distance_meters)
        at = next((n for n in range(at - 1, -1, -1)
                   if (metres := timed[n].distance) is not None and metres <= goal), 0)
    return max(0, at)


def _work_end(plan: list[PlannedBout], timed: list[_Second]) -> tuple[int, str | None] | None:
    """Where the steady part ends, and what the line says was left out with the warm-up: " and cool-down", nothing,
    or None where a planned cool-down may partly be in it. The planned cool-down leaves as far as the recording runs
    past the planned warm-up and work, so that one never done takes nothing off the work. An athlete who added to the
    work keeps what they added. The whole recording when no cool-down is planned: an easier end is then part of how
    the session went. None when a cool-down is planned and the plan's sizes cannot place it."""
    cool_down = [b for b in plan if b.intent == "cooldown"]
    if not cool_down:
        return len(timed), ""
    work = _steps_end([b for b in plan if b.intent == "warmup"], timed, 0)
    if work is not None:
        work = _steps_end([b for b in plan if b.intent not in ("warmup", "cooldown")], timed, work)
    begins = _steps_start(cool_down, timed)
    if work is None or begins is None:
        return None
    end = max(begins, min(work, len(timed)))
    whole = len(timed) - end >= (1 - DURATION_TOLERANCE_PCT) * (len(timed) - begins)
    return end, " and cool-down" if whole else None


def _easier_end(part: list[_Second], kind: str) -> str | None:
    """The easier minutes that end the part at a lower heart rate (``decoupling_tail``), as a clause: a cool-down
    nobody planned and a runner who gave in look the same, and only the athlete knows which it was."""
    tail = decoupling_tail(part, lambda second: second.output)
    rest, end = ([s.output for s in seconds if s.output is not None]
                 for seconds in (part[: len(part) - tail], part[len(part) - tail:]))
    if not tail or not rest or not end:
        return None
    lower = 100.0 * (1 - statistics.fmean(end) / statistics.fmean(rest))
    if lower < 1:
        return None  # easier than the part's median, and no easier than its mean
    return f"its last {duration_text(60 * round(tail / 60) or tail)} are {lower:.0f} % " + (
        "lower in power" if kind == "power" else "slower") + " than the rest, at a lower heart rate than just before"


def _half(seconds: list[_Second]) -> _Half | None:
    outputs = [s.output for s in seconds if s.output is not None]
    if len(outputs) < DECOUPLING_MIN_PAIRS_PER_HALF:
        return None
    beats = [s.hr for s in seconds if s.hr]
    grades = [s.grade for s in seconds if s.grade is not None]
    mean = statistics.fmean(outputs)
    return _Half(
        output=mean,
        hr=statistics.fmean(beats) if beats and len(beats) >= MIN_HR_COVERAGE * len(seconds) else None,
        grade=statistics.fmean(grades) if grades and len(grades) >= MIN_HR_COVERAGE * len(seconds) else None,
    ) if mean > 0 else None


# ── words ───────────────────────────────────────────────────────────────────


def _outputs(values: list[float], kind: str, sport: str, *, joiner: str = ", ") -> str:
    """Values with their unit once: "250, 248 W", "4:02, 4:05 /km", "1:38, 1:40 /100 m", "150 bpm"."""
    if kind == "speed":
        per, unit = (100.0, "/100 m") if sport == SportType.SWIM.value else (1000.0, "/km")
        return joiner.join(clock_text(per / v) if v > 0 else "0" for v in values) + f" {unit}"
    return joiner.join(f"{v:.0f}" for v in values) + (" W" if kind == "power" else " bpm")


def _noun(kind: str) -> str:
    return "power" if kind == "power" else "speed"


def _moved(change: float) -> str:
    """A change in words: a minus sign beside a pace reads both ways."""
    size = round(abs(change), 1)
    return "did not change" if not size else f"{'fell' if change < 0 else 'rose'} {size:.1f} %"


def _size(step: PlannedBout) -> str:
    if step.duration_seconds:
        return duration_text(step.duration_seconds)
    return f"{step.distance_meters:g} m" if step.distance_meters else "one planned size"


def _indoors(activity: ActivityResult) -> bool:
    return isinstance(activity.conditions, dict) and bool(activity.conditions.get("indoor"))


def _reps_left(title: str, sets: list[StrengthSetComparison]) -> str | None:
    """One exercise's reps left as stated, set by set, each against its own set's planned range (a top set and its
    back-off sets are planned apart); an RPE as 10 less it."""
    stated = [
        (f"{10 - said.value if said.mode == 'rpe' else said.value:g}", _range(s.target_reps_left_range))
        for s in sets
        if s.actual is not None and (said := s.actual.actual_effort) is not None and s.outcome != "extra"
    ]
    if not stated:
        return None
    if len({planned for _, planned in stated}) == 1:
        beside = f" against {stated[0][1]} planned" if stated[0][1] else ""
        return f"{title}: {', '.join(left for left, _ in stated)} reps left stated{beside}."
    each = ", ".join(f"{left} ({planned} planned)" if planned else left for left, planned in stated)
    return f"{title}: reps left stated, set by set: {each}."


def _range(bounds: tuple[float, float] | None) -> str:
    return "" if bounds is None else "-".join(f"{bound:g}" for bound in dict.fromkeys(bounds))
