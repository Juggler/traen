"""The prescription analysis: what a planned session prescribes, read by the band reader's
own rules (session stimulus W1a, decision D2).

A planned session is an exact specification, so its prescribed exposure under the app's
conventions is arithmetic (the alignment doc's P2). This module computes it; it never
claims what the session will do to the athlete. The same external load produces
different internal loads between athletes and from day to day, and only the response
observed after the session says what the session did.

**The render.** The flattened bouts (``plan_flattener``) become a relative-unit stream,
one sample per second at the bout's fraction of its anchor (1.0 = the anchor), with one
typed lap per bout (``warmup`` / ``work`` / ``cooldown``, the rest ``recovery``). The
executed side's bout detector reads it on its manual-lap path and bands it through
``bout_detector.band_cuts`` over the one intensity table (:mod:`traen.intensity_domains`,
W4a): the served zone system for the stream's anchor, the athlete's zone set where one is
declared. The session classifier (``domain_classifier.classify_session``) then applies its
own rules (minimum minutes, weights, the mixed rule, the volume gate), with the
forecast's load (``estimate_session_tss``) for the volume gate. A swim's flat load says
nothing about intensity, so on a swim the gate reads the bouts' pace-weighted reading
instead (``estimator.swim_pace_weighted_reading``). No band cut or label is restated
here.

The render is anchor-free for percent and zone targets (W3a): a fraction needs no anchor
value. A distance bout needs the speed anchor for its duration, as the forecast does;
without it the bout cannot be timed, and a work bout that cannot be timed leaves the
session ``unresolved``.

A session mixing anchors (an HR-capped warm-up before pace reps) renders on the anchor
carrying most of its work minutes; a bout on another anchor keeps its own zone's label
and is placed in that label's band of the rendered system, with no cross-anchor
conversion. ``mixed_anchors`` says so, and the audit row names it. Minutes per domain
and label are always counted in each bout's own zone system.

**The computed class is the band reader's**, exactly as ``classify_session`` returns it,
volume gate included. A session whose only work is a few seconds at or above the anchor
(6 x 8 s sprints, an easy run with strides, a ride with openers) reads recovery or
endurance here as it does on the executed side, so planned against executed compares
like with like, and such a session is never structure-hard or key by its class. An
``unresolved`` session has no class: with a work bout the analysis cannot time, what it
could render is the warm-up, the cool-down and the rests, and their class is not the
structure's (the phase 3 review, P3-04).

The band reader reads the laps typed ``work``; when no lap is, it reads the whole stream
(the detector's stream fallback), or for a swim, whose laps are always trusted, nothing
but the volume gate. The label check's arithmetic reads the same bouts, so a session its
author typed without a work lap is still explained, never a crash (P3-01).

**The short-work reading** (``_short_work_reading``, the field ``short_work``). When every
prescribed work bout sits at or near the anchor and the band reader still reads recovery
or endurance (its volume gate, or no band reaching its 3-minute primary floor), the reps'
weighted-dominant band is recorded beside the class when it reads vo2max or sprint. Only
the label check reads it: a label compatible with that reading is compatible (a 6 x 10 s
session labelled sprint). It never works the other way: an easy label is compatible with
a recovery or endurance class whatever the reps read, so an easy run with strides is
never flagged by it. A few seconds of threshold work get no reading: sprint and VO2max
sessions can be legitimately that short, a threshold session cannot, so a threshold label
over them flags (the design session named sprint and vo2max; P3-03).

**The label check.** The computed class is compared with the declared ``workout_type``
through the compatibility table (``plan_vocabulary.WORKOUT_TYPE_TABLE``), softened at
two known seams: work at 1.00-1.08 of threshold power or speed passes as either
threshold or VO2max (critical power sits near 1.03 x FTP and varies between athletes),
with rep length shown as the tie-break; and the shared easy band is symmetric, so a
recovery reading never contradicts an endurance label nor an endurance reading a
recovery label (swim's ``aerobic_endurance`` row included). Only a ``clean`` resolution
is checked.

**The effective intensity** (item 4 of W1) is the stricter of the label's
(``validation.session_intensity``) and the structure's. The structure is hard when the
class is threshold, VO2max or sprint, or at least 10 min sit in the high domain, or at
least 20 min in the threshold label band; a declared sweet spot whose structure reads
tempo or threshold stays quality (#227). The structure counts only when its resolution
is ``clean``, the mismatch flag's own evidence bar (``structure_counts``): an
``approximate`` session (an RPE-authored one) keeps its label's word, and its row still
shows the class and minutes its RPE reads, for information; an unresolved structure
leaves the label's word standing too.

**Hard work authored by RPE is hard** (WORKLOG D255, :func:`_authored_hard`). An
``approximate`` session whose work bouts authored at RPE ``HARD_AUTHORED_RPE`` (7) or more
total ``HARD_HIGH_MINUTES`` (10) or more is structure-hard: the author's own rating, a range
read at its midpoint (``rpe.authored_rpe``), never the RPE table's reading of it
(``rpe.bout_level``), which moves with conventions. Warm-up, cool-down and recovery bouts
never count. Below 7 the label's word stands, so RPE-authored aerobic swims stay easy; the
class its RPE reads still binds nothing (no VO2max count, no mismatch).
"""

from __future__ import annotations

from dataclasses import dataclass

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT, FALLBACK_BUDGET, LOOSE_INTENTS
from traen.analytics.forecast.estimator import (
    bout_duration_hours,
    bout_if,
    estimate_session_tss,
    implicit_rest,
    send_off_rest_hours,
    swim_pace_weighted_reading,
)
from traen.analytics.prescription.models import (
    ClassSource,
    EffectiveBy,
    Intensity,
    IntensitySource,
    PrescriptionAnalysis,
    Resolution,
    ShortWork,
    WorkSet,
)
from traen.analytics.response.expected import expect_bout
from traen.enums import SportType
from traen.intensity_domains import DomainBand, ZoneSchemaKey, band_at, domain_bands
from traen.intensity_resolver import anchor_zone_key, canonical_of
from traen.plan.schema import PlannedSession
from traen.plan.validation import session_intensity
from traen.rpe import authored_rpe, shown_rpe
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.plan_vocabulary import ComputedClass, workout_type_intent
from traen.transformers.base import SplitResult
from traen.transformers.bout_detector import BoutDetectorResult, detect_bouts
from traen.transformers.domain_classifier import (
    BAND_WEIGHTS,
    band_to_product_label,
    classify_session,
)
from traen.transformers.plan_flattener import flatten_plan
from traen.transformers.threshold_resolver import ResolvedThresholds, resolve_thresholds

ANALYSED_SPORTS = ("run", "bike", "swim")

_LAP_TYPE = {"work": "work", "warmup": "warmup", "cooldown": "cooldown"}

#: The resolver inputs behind each served zone system's relative render: the sport the
#: threshold resolver reads, the anchor's profile key and its individual LT1 key.
_RENDER_ANCHORS: dict[ZoneSchemaKey, tuple[str, str, str | None]] = {
    ("bike", "power"): ("bike", "ftp", "lt1_power"),
    ("bike", "heart_rate"): ("bike", "lthr_bike", None),
    ("run", "pace"): ("run", "threshold_speed", "lt1_speed"),
    ("run", "heart_rate"): ("run", "lthr_run", None),
    ("swim", "pace"): ("swim", "css", "lt1_swim_speed"),
}

#: Bands at or near the anchor (the classifier's own "above the upper anchor" set; the
#: near-threshold band starts below the anchor, at 0.94 of threshold speed or 0.90 of FTP).
_AT_OR_NEAR_ANCHOR = ("near_threshold", "above_threshold", "sprint")
#: The reps' readings the label check takes: only work that can be legitimately a few
#: seconds long. Threshold work never is, so it gets no reading.
_SHORT_WORK_LABELS: dict[str, ShortWork] = {"vo2max": "vo2max", "sprint": "sprint"}

#: The threshold/VO2max seam (W1 item 2): work at 1.00-1.08 of threshold power or speed
#: passes as either; reps of 10 min or more lean threshold, 3-8 min lean VO2max.
SEAM_LOW, SEAM_HIGH = 1.00, 1.08
_SEAM_METRICS = ("power", "pace")

#: Structure-hard (W1 item 4): a starting policy the replay census calibrates.
HARD_CLASSES: frozenset[str] = frozenset({"threshold", "vo2max", "sprint"})
HARD_HIGH_MINUTES = 10.0
HARD_THRESHOLD_MINUTES = 20.0
#: The authored rating at which an ``approximate`` session's work is hard (WORKLOG D255, E-S247):
#: CR10 7 is about the respiratory compensation point in trained cyclists (7.2 +/- 1.0) and the
#: bottom of the session-RPE high zone (7-10), so work authored at 7 or more sits above the second
#: threshold for most people. Its minutes are held to ``HARD_HIGH_MINUTES``, the clean path's bar
#: (unsourced, a heuristic).
HARD_AUTHORED_RPE = 7.0

_LEVEL: dict[Intensity, int] = {"easy": 0, "quality": 1, "hard": 2}

#: How a fraction's anchor is named in a readout.
_ANCHOR_WORD = {
    "ftp": "FTP", "threshold_speed": "threshold", "css": "CSS", "lthr_run": "LTHR", "lthr_bike": "LTHR",
}
_SPORT_ANCHOR = {"bike": "ftp", "run": "threshold_speed", "swim": "css"}


@dataclass
class _Bout:
    """One flattened bout, resolved: its time, its intensity and its band."""

    bout: PlannedBout
    seconds: float | None
    fraction: float
    schema: ZoneSchemaKey
    band: DomainBand
    source: IntensitySource | None  # None for a loose non-work bout (clean by nature)
    of: str | None

    @property
    def is_work(self) -> bool:
        return self.bout.intent == "work"


def _bands(key: ZoneSchemaKey, zone_sets: dict) -> tuple[tuple[DomainBand, ...], list | None]:
    """The served zone system for ``key`` and the athlete's zone list to hand the band
    reader; a set whose zone names the table does not know reads the defaults."""
    declared = (zone_sets or {}).get(key)
    try:
        return domain_bands(key, zone_sets), (declared or None)
    except KeyError:
        return domain_bands(key), None


def _relative_thresholds(key: ZoneSchemaKey, profile: dict) -> ResolvedThresholds:
    """The render's thresholds for ``key``: the anchor at 1.0, the lower boundary as the
    individual LT1 anchor's fraction of it where both are usable, else the proxy."""
    sport, upper_key, lt1_key = _RENDER_ANCHORS[key]
    metrics: dict[str, float] = {upper_key: 1.0}
    upper, lt1 = profile.get(upper_key), profile.get(lt1_key) if lt1_key else None
    if upper and lt1:
        metrics[lt1_key] = float(lt1) / float(upper)
    resolved = resolve_thresholds(sport, metrics)
    assert resolved is not None  # an anchor of 1.0 always resolves
    return resolved


def lower_boundary(key: ZoneSchemaKey, profile: dict) -> tuple[float, str]:
    """The lower boundary the render of ``key`` reads, as a fraction of the anchor, and its
    source: the individual LT1 anchor's field, or the labelled proxy
    (``ftp_fraction_0.75``). A prediction records it (session stimulus W2c)."""
    resolved = _relative_thresholds(key, profile)
    return round(resolved.lower_boundary, 4), resolved.lower_source


def _resolved(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict) -> list[_Bout]:
    """``bout`` resolved, with the rest a swim send-off leaves after it as its own rest bout
    (D178), so a send-off set reads as the same set written with explicit rests. Without a
    speed anchor no pace splits the share into swim and rest, so the bout is untimed here, as
    it was before send-offs were read (the label's word stands); its minutes still count the
    send-off (``estimator.session_duration_minutes``)."""
    if bout.send_off_share_seconds is None or bout.duration_seconds is not None:
        return [_resolve(bout, sport, profile, zone_sets)]
    without = bout.model_copy(update={"send_off_share_seconds": None})
    if bout_duration_hours(without, bout_if(without, profile, zone_sets, sport)[0], profile, sport) is None:
        return [_resolve(without, sport, profile, zone_sets)]
    resolved = _resolve(bout, sport, profile, zone_sets)
    rest = send_off_rest_hours(bout, resolved.seconds / 3600.0 if resolved.seconds is not None else None)
    if rest <= 0:
        return [resolved]
    return [resolved, _resolve(implicit_rest(bout, rest), sport, profile, zone_sets)]


def _resolve(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict) -> _Bout:
    if_value, reason = bout_if(bout, profile, zone_sets, sport)
    target = reason in (None, "anchor_unusable", "implausible_intensity_capped")
    if target and bout.intensity_of:
        of = canonical_of(bout.intensity_of)
        schema = anchor_zone_key(of)
        source: IntensitySource | None = "target"
    else:
        of = None
        schema = DEFAULT_REFERENCE_FOR_SPORT[sport]
        rpe = authored_rpe(bout.rpe_min, bout.rpe_max)
        if bout.intent in LOOSE_INTENTS and rpe is None:
            source = None
        else:
            source = "rpe" if rpe is not None else "open"
    hours = bout_duration_hours(bout, if_value, profile, sport)
    bands, _ = _bands(schema, zone_sets)
    return _Bout(
        bout=bout,
        seconds=hours * 3600.0 if hours is not None else None,
        fraction=if_value,
        schema=schema,
        band=band_at(bands, if_value),
        source=source,
        of=of,
    )


def reads_easy(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict) -> bool:
    """Whether all of ``bout`` sits in the low domain, read on whatever it is written in: a power, a heart rate, an
    RPE."""
    return all(b.band.domain == "low" for b in _resolved(bout, sport, profile, zone_sets))


def _render_value(b: _Bout, render_key: ZoneSchemaKey, render_bands, render_lower: float, profile: dict) -> float:
    """The bout's sample value in the rendered system: its own fraction on its own anchor;
    on another anchor, a value in the band of its own zone's label (below the rendered
    lower boundary when it sat below its own)."""
    if b.schema == render_key:
        return b.fraction
    own_lower = _relative_thresholds(b.schema, profile).lower_boundary
    if b.fraction < own_lower:
        return render_lower * 0.95
    for band in render_bands:
        if band.label != b.band.label or (band.upper is not None and band.upper <= render_lower):
            continue
        lower = max(band.lower, render_lower)
        return (lower + band.upper) / 2.0 if band.upper is not None else lower * 1.02
    return b.fraction


def _render(bouts: list[_Bout], sport: str, profile: dict, zone_sets: dict) -> tuple[BoutDetectorResult, int]:
    """Render the timed bouts as a relative stream with typed laps and run the bout
    detector on it. Returns the detector's result and the stream's length in seconds."""
    by_schema: dict[ZoneSchemaKey, float] = {}
    for b in bouts:
        if b.is_work and b.source == "target" and b.seconds:
            by_schema[b.schema] = by_schema.get(b.schema, 0.0) + b.seconds
    render_key = max(by_schema, key=by_schema.__getitem__) if by_schema else DEFAULT_REFERENCE_FOR_SPORT[sport]
    render_bands, zones = _bands(render_key, zone_sets)
    thresholds = _relative_thresholds(render_key, profile)

    stream: list[float] = []
    splits: list[SplitResult] = []
    for b in bouts:
        seconds = int(round(b.seconds or 0.0))
        if seconds <= 0:
            continue
        value = _render_value(b, render_key, render_bands, thresholds.lower_boundary, profile)
        splits.append(
            SplitResult(
                split_order=len(splits),
                duration_seconds=seconds,
                distance_meters=b.bout.distance_meters,
                split_type=_LAP_TYPE.get(b.bout.intent, "recovery"),
                lap_trigger="manual",
                stream_offset_s=len(stream),
            )
        )
        stream.extend([value] * seconds)
    result = detect_bouts(stream, thresholds, splits, SportType(sport), zones=zones)
    return result, len(stream)


def _short_work_reading(result: BoutDetectorResult) -> ShortWork | None:
    """What the reps of a session read, when every prescribed work bout sits at or near
    the anchor: the product label of their weighted-dominant band (the classifier's own
    weights), when it is vo2max or sprint. None when any work bout sits below the band,
    or when the reps read threshold. The caller asks only when the band reader read
    recovery or endurance, and only the label check reads it."""
    if not result.work_bouts or any(b.dominant_band not in _AT_OR_NEAR_ANCHOR for b in result.work_bouts):
        return None
    weighted: dict[str, float] = {}
    for bout in result.work_bouts:
        for band, seconds in bout.band_time.items():
            weighted[band] = weighted.get(band, 0.0) + seconds * BAND_WEIGHTS.get(band, 1.0)
    label = band_to_product_label(max(weighted, key=weighted.__getitem__))
    return _SHORT_WORK_LABELS.get(label)


def _work_sets(bouts: list[_Bout], sport: str, profile: dict, zone_sets: dict) -> list[WorkSet]:
    """Consecutive identical work bouts as one set (recovery bouts between them skipped),
    each with what it is expected to cost (W2b)."""
    sets: list[WorkSet] = []
    for b in bouts:
        if not b.is_work:
            continue
        rpe = shown_rpe(b.bout.rpe_min, b.bout.rpe_max)
        item = WorkSet(
            count=1,
            seconds=round(b.seconds, 1) if b.seconds is not None and b.bout.duration_seconds is not None else None,
            distance_meters=b.bout.distance_meters if b.bout.duration_seconds is None else None,
            fraction=round(b.fraction, 3),
            of=b.of,
            label=b.band.label,
            source=b.source or "open",
            rpe=rpe if b.source == "rpe" else None,
            recovery_seconds=b.bout.recovery_seconds_after,
            expected=expect_bout(b.bout, sport, profile, zone_sets),
        )
        last = sets[-1] if sets else None
        if last is not None and last.model_copy(update={"count": 1}) == item:
            sets[-1] = last.model_copy(update={"count": last.count + 1})
        else:
            sets.append(item)
    return sets


def _range(fractions: list[float]) -> str:
    low, high = min(fractions), max(fractions)
    return f"{low:.2f}" if abs(high - low) < 0.005 else f"{low:.2f}-{high:.2f}"


def _anchor_word(bouts: list[_Bout], sport: str) -> str:
    ofs = {b.of for b in bouts if b.of}
    return _ANCHOR_WORD.get(ofs.pop() if len(ofs) == 1 else _SPORT_ANCHOR[sport], "threshold")


def _amount(minutes: float) -> str:
    return f"{minutes:.0f} min" if minutes >= 1 else f"{minutes * 60:.0f} s"


def _arithmetic(computed: str, read: list[_Bout], sport: str, *, work: bool) -> str:
    """The numbers behind a class: how many of the minutes the band reader read sit where,
    as fractions. ``read`` is what it read: the work bouts, or (``work`` False) every timed
    bout when no lap is typed work. An easy class that none of those minutes sits in is
    the band reader's too-little-to-read verdict (its volume gate, or no band reaching its
    3-minute floor), and the text says so rather than naming the reps with that class."""
    noun = "work minutes" if work else "minutes"
    total = sum(b.seconds or 0.0 for b in read) / 60.0
    label = "endurance" if computed == "recovery" else computed
    if computed == "mixed":
        by_label: dict[str, float] = {}
        for b in read:
            by_label[b.band.label] = by_label.get(b.band.label, 0.0) + (b.seconds or 0.0) / 60.0
        top = sorted(by_label.items(), key=lambda kv: kv[1], reverse=True)[:2]
        split = " and ".join(f"{m:.0f} min {name}" for name, m in top)
        return f"its {total:.0f} {noun} split between {split} (mixed)"
    matching = [b for b in read if b.band.label == label]
    if not matching and computed in ("recovery", "endurance"):
        where = f"{_range([b.fraction for b in read])} of {_anchor_word(read, sport)}"
        if not work:
            return f"no lap is typed work, so its {_amount(total)} at {where} reads {computed}"
        return f"its {_amount(total)} of work at {where} is too little to read a band, so it reads {computed}"
    matching = matching or read
    minutes = sum(b.seconds or 0.0 for b in matching) / 60.0
    where = f"{_range([b.fraction for b in matching])} of {_anchor_word(matching, sport)}"
    return f"{minutes:.0f} of its {total:.0f} {noun} sit at {where} ({computed})"


def _seam(computed: str, compatible: frozenset[str], work: list[_Bout]) -> str | None:
    """The threshold/VO2max seam: a threshold-or-VO2max dispute whose disputed work sits
    at 1.00-1.08 of threshold power or speed passes; the note shows rep length's lean."""
    if computed not in ("threshold", "vo2max") or not compatible & {"threshold", "vo2max"}:
        return None
    disputed = [b for b in work if b.band.label in ("threshold", "vo2max")]
    if not disputed or any(
        b.schema[1] not in _SEAM_METRICS or not SEAM_LOW <= round(b.fraction, 3) <= SEAM_HIGH for b in disputed
    ):
        return None
    reps = sorted(b.seconds or 0.0 for b in disputed)
    rep = reps[len(reps) // 2]
    lean = "threshold" if rep >= 600 else "vo2max" if 180 <= rep <= 480 else "neither"
    return (
        f"threshold/vo2max seam: work at {_range([b.fraction for b in disputed])} passes as either; "
        f"{rep / 60:.0f}-min reps lean {lean}"
    )


def _check(
    workout_type: str | None, sport: str, computed: str | None, resolution: Resolution,
    approximate_share: float, untimed_work: int, read: list[_Bout], short_work: ShortWork | None = None,
    *, work: bool = True,
) -> tuple[str, list[ComputedClass] | None, str | None]:
    """The label check. ``read`` are the bouts the band reader read (the work bouts, or
    every timed bout when ``work`` is False: no lap is typed work)."""
    intent = workout_type_intent(sport, workout_type)
    if intent is None or intent.compatible is None:
        return "not_checkable", None, (intent.not_checkable if intent else "no workout_type")
    compatible = sorted(intent.compatible)
    if resolution == "unresolved":
        if not untimed_work:
            why = "nothing to analyse"
        elif sport == "bike":
            why = f"{untimed_work} work bout(s) cannot be timed: a bike distance has no speed anchor"
        else:
            why = f"{untimed_work} work bout(s) cannot be timed without the {_ANCHOR_WORD[_SPORT_ANCHOR[sport]]} anchor"
        return "not_checked", compatible, f"not checked: {why}"
    if resolution == "approximate":
        return "not_checked", compatible, (
            f"not checked: {approximate_share:.0%} of its minutes resolve from RPE or open fallback "
            f"(budget {FALLBACK_BUDGET:.0%})"
        )
    if computed is None:
        return "not_checked", compatible, "not checked: the structure reads no class"
    if computed in intent.compatible:
        return "compatible", compatible, None
    easy = frozenset({"recovery", "endurance"})
    if computed in easy and intent.compatible & easy:
        return "compatible", compatible, None  # the shared easy band, both ways: never on duration alone
    if short_work is not None and short_work in intent.compatible:
        return "compatible", compatible, f"short work reads {short_work}"
    seam = _seam(computed, intent.compatible, read)
    if seam is not None:
        return "compatible", compatible, seam
    return "mismatch", compatible, _arithmetic(computed, read, sport, work=work)


def _structure_hard(
    computed: str | None, domain_minutes: dict[str, float], label_minutes: dict[str, float]
) -> tuple[bool, str | None]:
    if computed in HARD_CLASSES:
        return True, f"class {computed}"
    high = domain_minutes.get("high", 0.0)
    if high >= HARD_HIGH_MINUTES:
        return True, f"{high:.0f} min in the high domain"
    threshold = label_minutes.get("threshold", 0.0)
    if threshold >= HARD_THRESHOLD_MINUTES:
        return True, f"{threshold:.0f} min in the threshold band"
    return False, None


def _authored_hard(bouts: list[_Bout]) -> tuple[bool, str | None]:
    """An ``approximate`` session's structure-hard (WORKLOG D255): its timed work bouts authored at
    ``HARD_AUTHORED_RPE`` or more (a range at its midpoint) total ``HARD_HIGH_MINUTES`` or more."""
    minutes = sum(
        b.seconds for b in bouts
        if b.is_work and b.seconds and (authored_rpe(b.bout.rpe_min, b.bout.rpe_max) or 0.0) >= HARD_AUTHORED_RPE
    ) / 60.0
    if minutes >= HARD_HIGH_MINUTES:
        return True, f"{minutes:.0f} min of work authored at RPE {HARD_AUTHORED_RPE:g} or more"
    return False, None


def _effective(
    label: Intensity, workout_type: str | None, sport: str, computed: str | None, counts: bool, hard: bool
) -> tuple[Intensity, EffectiveBy]:
    if not counts:
        # An approximate session's structure only ever raises its label, through its authored RPE.
        if hard:
            return "hard", ("both" if label == "hard" else "structure")
        return label, "label"
    if sport == "bike" and workout_type == "sweet_spot" and computed in ("tempo", "threshold"):
        return "quality", "label"  # #227: a declared sweet spot that reads sweet spot stays quality
    if sport == "swim" and workout_type == "aerobic_endurance" and computed == "tempo" and not hard:
        # An aerobic set swum in Tempo (0.90-0.95 of CSS) is above the first threshold, heavy work, so
        # quality, never easy (D256; E-S240, E-S249, E-S250); its class stays compatible.
        return "quality", "structure"
    structure: Intensity = "hard" if hard else "easy"
    if _LEVEL[structure] == _LEVEL[label]:
        return label, "both"
    return (label, "label") if _LEVEL[label] > _LEVEL[structure] else (structure, "structure")


def analyse_session(
    session: PlannedSession, profile: dict, zone_sets: dict, *, tss: float | None = None
) -> PrescriptionAnalysis | None:
    """The prescription analysis of one planned run, bike or swim session; None for any
    other sport. ``profile`` and ``zone_sets`` are the athlete's usable anchors and zone
    sets in resolver form (``zones_view.resolver_inputs``); ``tss`` is the forecast load
    when the caller already has it (else it is estimated here)."""
    if session.sport not in ANALYSED_SPORTS:
        return None
    sport = session.sport
    dump = session.prescription.model_dump()
    info = dump.get("general_info") or {}
    workout_type = info.get("workout_type")
    label = session_intensity(session)
    load = tss if tss is not None else estimate_session_tss(session, profile, zone_sets).tss
    structure = dump.get("session_structure") or []

    bouts = [r for b in flatten_plan(SportType(sport), structure) for r in _resolved(b, sport, profile, zone_sets)]
    timed = [b for b in bouts if b.seconds]
    untimed_work = sum(1 for b in bouts if b.seconds is None and b.is_work)

    domain_minutes: dict[str, float] = {}
    label_minutes: dict[str, float] = {}
    fallback_s = 0.0
    for b in timed:
        minutes = b.seconds / 60.0
        domain_minutes[b.band.domain] = domain_minutes.get(b.band.domain, 0.0) + minutes
        label_minutes[b.band.label] = label_minutes.get(b.band.label, 0.0) + minutes
        if b.source in ("rpe", "open"):
            fallback_s += b.seconds
    timed_minutes = sum(b.seconds for b in timed) / 60.0
    stored = info.get("estimated_duration_minutes")
    untimed_other = any(b.seconds is None and not b.is_work for b in bouts)
    gap = max(0.0, float(stored) - timed_minutes) if (stored is not None and untimed_other) else 0.0
    whole = timed_minutes + gap
    approximate_share = (fallback_s / 60.0 + gap) / whole if whole > 0 else 0.0

    resolution: Resolution
    if not timed or untimed_work:
        resolution = "unresolved"
    elif approximate_share > FALLBACK_BUDGET:
        resolution = "approximate"
    else:
        resolution = "clean"

    computed: str | None = None
    class_source: ClassSource | None = None
    short_work: ShortWork | None = None
    if resolution != "unresolved":  # an untimed work bout leaves only the rests to read
        result, length = _render(timed, sport, profile, zone_sets)
        gated = swim_pace_weighted_reading(session, profile, zone_sets) if sport == "swim" else load
        intent = classify_session(result, total_duration_s=length, load_score=gated)
        computed = intent.primary if intent.primary != "unclassified" else None
        class_source = intent.label_source if intent.label_source in ("bands", "volume_gate") else None
        if computed in ("recovery", "endurance"):
            short_work = _short_work_reading(result)
    mixed_anchors = len({b.schema for b in timed if b.source == "target"}) > 1

    work = [b for b in timed if b.is_work]
    check, compatible, reason = _check(
        workout_type, sport, computed, resolution, approximate_share, untimed_work, work or timed, short_work,
        work=bool(work),
    )
    counts = resolution == "clean" and computed is not None  # PrescriptionAnalysis.structure_counts
    if counts:
        hard, hard_reason = _structure_hard(computed, domain_minutes, label_minutes)
    elif resolution == "approximate":
        hard, hard_reason = _authored_hard(timed)
    else:
        hard, hard_reason = False, None
    effective, by = _effective(label, workout_type, sport, computed, counts, hard)

    return PrescriptionAnalysis(
        sport=sport,
        workout_type=workout_type,
        minutes=round(timed_minutes, 1),
        domain_minutes={k: round(v, 1) for k, v in domain_minutes.items()},
        label_minutes={k: round(v, 1) for k, v in label_minutes.items()},
        shares={k: round(v / timed_minutes, 3) for k, v in domain_minutes.items()} if timed_minutes else {},
        work_minutes=round(sum(b.seconds for b in work) / 60.0, 1),
        work=_work_sets(bouts, sport, profile, zone_sets),
        computed_class=computed,
        class_source=class_source,
        short_work=short_work,
        mixed_anchors=mixed_anchors,
        resolution=resolution,
        approximate_share=round(approximate_share, 3),
        untimed_work_bouts=untimed_work,
        check=check,
        compatible=compatible,
        reason=reason,
        label_intensity=label,
        structure_hard=hard,
        structure_hard_reason=hard_reason,
        effective_intensity=effective,
        effective_by=by,
        tss=round(load, 1),
    )
