"""Reviewed css_400_200 — CSS recomputed from the two timed laps (#148).

The protocol reference (``b5ff3d60:.claude/skills/zones-and-testing/references/testing/protocols/css.md``)
defines the test as two maximal efforts, the 400 m then the 200 m after
10–15 min of recovery, and the result as CSS = (400 − 200) / (T400 − T200). This
module is that arithmetic over the laps that ARE the efforts, plus the gates a
machine can settle and the flags the reference itself words: a 400 whose second
200 m is more than 10 % slower than its first, a recovery shorter than the
protocol's, a pool length not on record.

The value never comes from the swim speed stream — the least trustworthy
signal this app ingests — but from two lap timer times and two nominal
distances; the pool lengths (#319) serve only the pacing flag. ``declare.
record_declared_candidate`` recomputes the same evidence at write time
(``verify_against_activity`` → ``output_review.review_output``), so the reviewed
tier for CSS is earned exactly the way FTP's is.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.bands import PLAUSIBLE_BAND, css_band_paces
from traen.analytics.threshold_state.candidates import (
    BLOCKING_ANOMALIES,
    athlete_flagged,
    lap_wall_clock_end,
    max_stored_protocol_value,
)
from traen.analytics.threshold_state.config import CSS_REVIEW_RULES, HIGH_OUTLIER_RATIO, MIN_PROTOCOL_RPE
from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.maximality import credible_maximality
from traen.analytics.threshold_state.output_review import (
    lap_inventory,
    prescribed_test_protocol,
    publish_effort,
)
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES, sport_word
from traen.db.models import ATHLETE_FLAGGED, ActivityResult, ActivitySplit, AnchorId, AnchorSport
from traen.timezone import athlete_today
from traen.transformers.base import LENGTH_IDLE_SPLIT_TYPE, LENGTH_SPLIT_TYPE, lap_splits, length_splits


class EffortEvidence(BaseModel):
    """One timed effort of the CSS test, as the lap and its pool lengths record it."""

    distance_m: float = Field(description="The effort's nominal distance — what the formula uses.")
    recorded_distance_m: float | None = Field(None, description="The lap's own distance, for the match on record.")
    split_order: int
    seconds: int = Field(description="The lap's timer time — the T the formula uses.")
    pace_s_per_100m: float
    lengths: int | None = Field(None, description="Pool lengths found inside the lap's window.")
    first_half_s: int | None = None
    second_half_s: int | None = None
    fade: float | None = Field(
        None, description="Second half over first half, minus one — positive = slowed. From the lengths."
    )


class CssEvidence(BaseModel):
    """What the laps and lengths say about one css_400_200.

    The value comes from two lap timer times and two nominal distances — never
    from the swim speed stream, the least trustworthy signal this app ingests.
    """

    protocol_id: str
    activity_id: str
    anchor_id: AnchorId | None = None
    sport: AnchorSport | None = None
    unit: str | None = None
    formula: str | None = None
    window_seconds: int | None = Field(None, description="Always None: two efforts, no single window — see efforts.")

    efforts: list[EffortEvidence] = Field(default_factory=list, description="The 400 m then the 200 m.")
    pool_length_m: float | None = Field(None, description="From the pool lengths on record; CSS is pool-specific.")
    recovery_seconds: int | None = Field(
        None, description="Wall-clock gap from the end of the 400 m to the start of the 200 m."
    )
    prescribed_protocol_id: str | None = None

    value: float | None = Field(None, description="CSS in m/s — the anchor to declare.")
    display: str | None = None
    standing_protocol_max: float | None = None

    weather: dict | None = None
    #: The athlete's effort, as every read publishes it (``output_review.publish_effort``).
    resolved_rpe: float | None = None
    resolved_rpe_source: str | None = None
    watch_rpe: float | None = None
    feel: int | None = None
    feel_source: str | None = None

    usable: bool = False
    refusals: list[str] = Field(default_factory=list, description="Why it cannot be declared. Empty when usable.")
    flags: list[str] = Field(default_factory=list, description="Advisory — worth weighing, never blocking.")

    # The provenance a reviewed declaration stores (declare.record_declared_candidate).
    def derivation_method(self) -> str:
        return f"{self.protocol_id}: {self.formula} (reviewed)"

    def evidence_ref_fields(self) -> dict:
        return {
            "computed_value": self.value,
            "efforts": [e.model_dump(mode="json", exclude_none=True) for e in self.efforts],
            "pool_length_m": self.pool_length_m,
            "recovery_seconds": self.recovery_seconds,
            "resolved_rpe": self.resolved_rpe,
        }

    def evidence_summary(self) -> str:
        efforts = "; ".join(
            f"{e.distance_m:g} m in {e.seconds} s (lap #{e.split_order}"
            + (f", halves {e.first_half_s}/{e.second_half_s} s" if e.first_half_s is not None else "")
            + ")"
            for e in self.efforts
        )
        pool = f"{self.pool_length_m:g} m pool" if self.pool_length_m else "pool length not on record"
        recovery = (
            f"{self.recovery_seconds // 60} min between" if self.recovery_seconds is not None else "recovery untimed"
        )
        rpe = f"RPE {self.resolved_rpe:g} ({self.resolved_rpe_source})" if self.resolved_rpe is not None else "no RPE"
        return f"reviewed {self.protocol_id}: {self.formula} = {self.display}; {efforts}; {recovery}; {pool}; {rpe}"


def _effort_lap(
    laps: list[ActivitySplit], distance_m: float, tolerance_m: float, refusals: list[str]
) -> ActivitySplit | None:
    """The one lap that IS this effort, by its distance.

    A pool lap's distance is an exact multiple of the pool length, so distance
    identifies the effort where a work label cannot: a swim with no CSS of its own
    types no lap (E-S169), and the laps of a file none of whose laps is in a work
    zone stay ``unclassified``. When several laps share
    the distance (a 400 m warm-up swim beside the 400 m test) the classifier's
    own ``work`` label breaks the tie, and only a single one does; otherwise the
    effort is ambiguous and refused rather than guessed.
    """
    matches = [
        lap for lap in laps
        if lap.distance_meters is not None and abs(lap.distance_meters - distance_m) <= tolerance_m
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        refusals.append(
            f"no {distance_m:g} m lap — each effort must be one lap so its time is not guessed "
            f"(laps on record: {lap_inventory(laps)})"
        )
        return None
    work = [lap for lap in matches if lap.split_type == "work"]
    if len(work) == 1:
        return work[0]
    refusals.append(
        f"{len(matches)} laps of {distance_m:g} m and no single work lap among them — lap the test "
        "effort on its own so it can be told from a warm-up swim"
    )
    return None


def _inside_lap(laps: list[ActivitySplit], lap: ActivitySplit, rows: list[ActivitySplit]) -> list[ActivitySplit]:
    """The length rows whose offsets lie inside the lap's WALL CLOCK, which ends where the next
    lap starts (``lap_wall_clock_end``): the lap's offset plus its timer fell short by every
    paused second inside the lap, so the lengths swum after a pause were missed and the halves
    went untimed (bug hunt BH-69, the WP7 review)."""
    if lap.stream_offset_s is None:
        return []
    start = lap.stream_offset_s
    end, _paused = lap_wall_clock_end(laps, lap, None)
    return [row for row in rows if row.stream_offset_s is not None and start <= row.stream_offset_s < end]


def _timed_effort(
    laps: list[ActivitySplit],
    lap: ActivitySplit,
    distance_m: float,
    lengths: list[ActivitySplit],
    pool_length_m: float | None,
) -> tuple[EffortEvidence, str | None]:
    """The effort's lap, and its halves from the pool lengths that lie inside it, with the reason
    the halves went untimed when they did (the fade flag's wording, science pre-review R2 item 5).
    The halves sum the lengths' own timer seconds."""
    effort = EffortEvidence(
        distance_m=distance_m,
        recorded_distance_m=lap.distance_meters,
        split_order=lap.split_order,
        seconds=lap.duration_seconds,
        pace_s_per_100m=round(lap.duration_seconds / (distance_m / 100.0), 1),
    )
    if lap.stream_offset_s is None or not lengths or not pool_length_m:
        # A lap without a stream offset cannot place its lengths: they are not on record for it.
        return effort, "its lengths or pool length are not on record"
    inside = _inside_lap(laps, lap, lengths)
    effort.lengths = len(inside)
    expected = round(distance_m / pool_length_m)
    if len(inside) != expected:
        return effort, f"the lap holds {len(inside)} lengths where {expected} were expected"
    if expected % 2:
        return effort, f"{expected} lengths cannot be split in half"
    half = expected // 2
    first = sum(length.duration_seconds for length in inside[:half])
    second = sum(length.duration_seconds for length in inside[half:])
    effort.first_half_s, effort.second_half_s = first, second
    if first > 0:
        effort.fade = round(second / first - 1.0, 4)
    return effort, None


#: The ending both rest flags share (science pre-review R2 item 5).
_REST_IN_LAP = "a rest inside the lap slows the 400 and understates CSS; check the lap"
#: The length-sum flag's ending when fewer lengths are on record than expected (science post-review, Must 1).
_MISSING_OR_REST = "a length missing from the record or a rest inside the lap; check the lap"


def _rest_flags(
    laps: list[ActivitySplit],
    lap: ActivitySplit,
    lengths: list[ActivitySplit],
    idles: list[ActivitySplit],
    expected_lengths: int | None,
) -> list[str]:
    """Two advisory flags for a rest the 400 m lap holds, which slows the 400 and understates
    CSS (science pre-review R2 item 5, E-S44). Neither refuses.

    (a) Any ``length_idle`` row inside the lap's wall clock is a recorded rest at the wall, with
    no tolerance. (b) The lap's timer minus the sum of its active lengths' and recorded rests'
    timers, when that exceeds 0.5 s × (lengths + 1): every one of those timers is stored in whole seconds
    (``garmin._build_length_splits``, ``ActivitySplit.duration_seconds``), so the tolerance is
    the worst case of their rounding alone (8.5 s for sixteen 25 m lengths, 4.5 s for eight 50 m
    ones). It admits about r / (T400 − T200) of CSS error, 4.1 % at a 1:40 CSS: an engineering
    heuristic, not physiology.

    The limit: a rest the watch folded into an active length (the push-off length timed through
    the wall) is invisible to both checks; the lengths beside a rest are the ones a swim watch
    mistimes most, by −13.4 % to +33.5 % (E-S38).
    """
    flags: list[str] = []
    idle = _inside_lap(laps, lap, idles)
    idle_s = sum(row.duration_seconds for row in idle)
    if idle:
        flags.append(f"a rest at the wall ({idle_s} s) is recorded inside the 400 m lap; {_REST_IN_LAP}")
    active = _inside_lap(laps, lap, lengths)
    if active:
        # The timer holds the recorded rest too: counting its seconds keeps one rest at the wall
        # from raising both flags (science post-review, Should 1).
        recorded = sum(row.duration_seconds for row in active) + idle_s
        gap = lap.duration_seconds - recorded
        if gap > 0.5 * (len(active) + 1):
            # With fewer lengths on record than the pool gives the 400, the gap may be a swum
            # length the watch did not record, which understates nothing (post-review, Must 1).
            missing = expected_lengths is not None and len(active) < expected_lengths
            ending = _MISSING_OR_REST if missing else _REST_IN_LAP
            flags.append(
                f"the 400 m lap's lengths add up to {recorded} s, {gap} s short of its {lap.duration_seconds} s "
                f"timer; {ending}"
            )
    return flags


def review_css(session: Session, activity: ActivityResult, protocol_id: str) -> CssEvidence:
    """Compute and gate CSS for one completed css_400_200 session.

    The reference's own arithmetic — CSS = (400 − 200) / (T400 − T200) — over
    the two laps that are the efforts, in the order the protocol runs them.
    Refusals: the wrong sport, a blocking transform anomaly, a session
    prescribed as another protocol, no reported effort at RPE ≥ 8, a missing or
    ambiguous effort lap, the efforts out of order, a 400 not slower than the
    200, or a CSS outside its plausible band. Flags, as the reference words
    them: a 400 whose second 200 m is more than 10 % slower than its first, a
    recovery shorter than the protocol's 10 min, and a pool length not on record;
    and a rest the 400 m lap holds (``_rest_flags``), with the reason its halves
    went untimed when they did.
    """
    rule = CSS_REVIEW_RULES.get(protocol_id)
    if rule is None:
        raise ValueError(f"{protocol_id!r} is not a CSS protocol — reviewable: {', '.join(sorted(CSS_REVIEW_RULES))}")
    long_m, short_m = rule.long_distance_m, rule.short_distance_m
    evidence = CssEvidence(
        protocol_id=protocol_id,
        activity_id=str(activity.id),
        anchor_id=rule.anchor_id,
        sport=rule.sport,
        unit=rule.unit,
        formula=f"({long_m:g} − {short_m:g}) m / (T{long_m:g} − T{short_m:g}) s",
        weather=activity.weather,
    )
    refusals = evidence.refusals
    if activity.sport_type != SPORT_TYPES[rule.sport]:
        refusals.append(
            f"{protocol_id} is a {sport_word(rule.sport)} protocol but this activity is {activity.sport_type.value}"
        )
    if athlete_flagged(activity.anomalies):
        from traen.analytics.flagged_recording import flag_reason, flagged_refusal

        refusals.append(flagged_refusal(flag_reason(session, activity)))
    # The flag is said above, in words; the transform's own codes keep their sentence.
    blocking = sorted(BLOCKING_ANOMALIES.intersection(activity.anomalies or []) - {ATHLETE_FLAGGED})
    if blocking:
        refusals.append(f"the transform flagged {', '.join(blocking)} — the file is not trustworthy")
    evidence.prescribed_protocol_id = prescribed_test_protocol(session, activity)
    if evidence.prescribed_protocol_id not in (None, protocol_id):
        refusals.append(f"this activity was prescribed as {evidence.prescribed_protocol_id}, not {protocol_id}")

    from traen.db.scoped import session_reports_by_raw_id

    stored = session_reports_by_raw_id(session, [activity.raw_activity_id]).get(activity.raw_activity_id)
    publish_effort(evidence, activity, stored)
    if not credible_maximality(activity, stored):
        refusals.append(
            f"no reported effort at or above RPE {MIN_PROTOCOL_RPE} — maximality is not established"
        )

    laps = sorted(lap_splits(activity.splits), key=lambda split: split.split_order)
    lengths = sorted(
        (split for split in length_splits(activity.splits) if split.split_type == LENGTH_SPLIT_TYPE),
        key=lambda split: split.split_order,
    )
    idles = [split for split in length_splits(activity.splits) if split.split_type == LENGTH_IDLE_SPLIT_TYPE]
    pool_lengths = {length.distance_meters for length in lengths if length.distance_meters}
    if len(pool_lengths) == 1:
        evidence.pool_length_m = pool_lengths.pop()

    long_lap = _effort_lap(laps, long_m, rule.distance_tolerance_m, refusals)
    short_lap = _effort_lap(laps, short_m, rule.distance_tolerance_m, refusals)
    if long_lap is None or short_lap is None:
        return evidence
    if short_lap.split_order < long_lap.split_order:
        refusals.append(
            f"the {short_m:g} m effort precedes the {long_m:g} m — the protocol is the {long_m:g} m first, "
            f"then the {short_m:g} m after {rule.recovery_seconds[0] // 60}–{rule.recovery_seconds[1] // 60} min "
            "of recovery"
        )
    long_effort, untimed_reason = _timed_effort(laps, long_lap, long_m, lengths, evidence.pool_length_m)
    short_effort, _ = _timed_effort(laps, short_lap, short_m, lengths, evidence.pool_length_m)
    evidence.efforts = [long_effort, short_effort]
    t_long, t_short = long_lap.duration_seconds, short_lap.duration_seconds
    if t_long <= t_short:
        refusals.append(
            f"the {long_m:g} m lap ({t_long} s) was not slower than the {short_m:g} m lap ({t_short} s) — "
            "the two efforts do not describe a pace–distance relationship"
        )
        return evidence
    css = (long_m - short_m) / (t_long - t_short)
    evidence.value = round(css, 4)
    display_value, display_unit = format_display(rule.anchor_id, evidence.value, rule.unit)
    evidence.display = f"{display_value} {display_unit}"
    lo, hi = PLAUSIBLE_BAND[rule.anchor_id]
    if not lo <= css <= hi:
        refusals.append(
            f"{evidence.display} ({css:.4f} m/s) is outside the band traen accepts for CSS "
            f"({css_band_paces()}) — most likely a lap or timing problem (a rest inside the 400 m lap, "
            "a missed lap press); check both lap times"
        )

    if untimed_reason is not None:
        evidence.flags.append(
            f"the {long_m:g} m's halves could not be timed ({untimed_reason}); its pacing is unchecked"
        )
    elif long_effort.fade is not None and long_effort.fade > rule.max_first_to_second_half_fade:
        evidence.flags.append(
            f"the {long_m:g} m faded {long_effort.fade:.0%} from its first {long_m / 2:g} m to its second "
            f"(> {rule.max_first_to_second_half_fade:.0%}) — suspect pacing; consider retesting"
        )
    expected = round(long_m / evidence.pool_length_m) if evidence.pool_length_m else None
    evidence.flags.extend(_rest_flags(laps, long_lap, lengths, idles, expected))
    if long_lap.stream_offset_s is not None and short_lap.stream_offset_s is not None:
        # The recovery runs from the END OF THE 400 m's SWIMMING, which is its offset plus its
        # timer — deliberately not the lap's wall-clock end (BH-69's rule for a window): a pause
        # inside the 400 m lap is most likely the rest itself (the watch stopped at the wall, then
        # the 200 m lapped on), and the lap's wall clock would read that rest as no recovery at
        # all. Where a pause fell inside a lap is not on record (WP7 review).
        gap = short_lap.stream_offset_s - (long_lap.stream_offset_s + long_lap.duration_seconds)
        evidence.recovery_seconds = gap
        if gap < rule.recovery_seconds[0]:
            evidence.flags.append(
                f"only {gap // 60} min between the efforts (the protocol's recovery is "
                f"{rule.recovery_seconds[0] // 60}–{rule.recovery_seconds[1] // 60} min) — residual fatigue "
                f"depresses the {short_m:g} m and understates CSS"
            )
    else:
        evidence.flags.append("the recovery between the efforts could not be timed (no stream offsets on the laps)")
    if evidence.pool_length_m is None:
        evidence.flags.append("pool length not on record — CSS is pool-length-specific; state it with the result")

    cap = max_stored_protocol_value(session, rule.sport, rule.anchor_id, athlete_today())
    evidence.standing_protocol_max = cap
    if cap is not None and evidence.value > cap * HIGH_OUTLIER_RATIO:
        evidence.flags.append(
            f"{evidence.display} is more than {HIGH_OUTLIER_RATIO - 1:.0%} above the highest stored "
            f"protocol result ({cap:g} {rule.unit}) — a breakthrough or a bad file; weigh the day before accepting"
        )
    evidence.usable = not refusals
    return evidence
