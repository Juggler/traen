"""The swim fill — a vague description completed to meet the totals the athlete stated.

An athlete who writes "lots of 25s flat out, roughly 18 sec each, easy swimming for
the rest, a few breaks; 1800 m in an hour" has described a session in words where a
set table needs numbers. The parse transcribes what was said and marks what is
missing (``llm/swim_parse.py``): a count left to a word (``count_word``), a part
with no distance, breaks without a length (``breaks``), and the stated totals. The
model never invents a number. This module completes the sets, deterministically,
so the laps, the set table and the gate read the sprints as sprints rather than as
a longer steady rep:

1. A count left to a word takes one fixed table: few 4, some 8, many 16.
2. Against a stated total distance, the parts with neither a distance nor a time
   share the metres left, in whole pool lengths (the report's own; else the
   planned session's 25 m or 50 m pool when the metres left are whole lengths
   of it; else 25 m), weighted by the same
   table; a part with no word counts as some. Every rep takes at least one
   length, and the parts above one length a rep give back what that floor costs,
   so the shares never pass the total. With no such part, the easiest set counted
   by a word takes the metres left, in whole reps: the total is the athlete's
   number and outranks the table. Easiest is read on the one effort scale
   (``EFFORT_RANK``), an unlabelled set at its intent's effort (``_INTENT_EFFORT``),
   and of two alike the later set takes it.
3. A set with a distance and no time takes one from its effort word against CSS
   (``transformers/swim_report.fallback_rep_seconds``, the existing inference),
   never longer than its stated send-off.
4. A max effort (sprint) with no stated rest or send-off rests twice its swim
   time.
5. Against a stated total time: when the sets run long, the easy parts the fill
   timed speed up by one factor, none past the top of the easiest swim zone
   (``zone_defaults.SWIM_PACE_DEFAULTS``); if even that cannot fit, the gate's
   overrun finding stands. When breaks were mentioned, the time left over is
   breaks, shared equally after every set but the last, and charged as rest by the
   gate's measure; otherwise it stays dead time, as for any swim.

A total the rules cannot meet (metres that are not whole lengths, word counts that
leave no room) is left unmet, and the gate asks about it (``TOTAL_DISTANCE_UNMET``).

**Stated numbers never move, and every filled one says so.** The fill writes only
into a number that was open, and names each one it wrote in the set's
``estimated``, so :func:`unfill_report` recovers the parse exactly. ``fill_report``
starts from that parse every time: filling a filled report changes nothing, and
the confirm route can unfill a draft, apply the athlete's answers and fill again.
The result is frozen in the report with ``FILL_VERSION``; a retransform reads the
filled sets and runs neither the model nor this module.

**A written-out swim is returned as it came.** With no count left to a word, no
open part against a stated distance and no breaks mentioned, nothing here runs: a
fully written-out swim parses exactly as before, its unstated rest and its dead
time included.

Pure: no model, no database, no clock.
"""

from __future__ import annotations

import math
from statistics import fmean

from traen.schemas.swim_report import CountWord, EstimatedField, IntensityLabel, SetIntent, SwimReport, SwimSet
from traen.transformers.swim_report import EFFORT_RANK, fallback_rep_seconds, intensity_for, resolve_set
from traen.zone_defaults import SWIM_PACE_DEFAULTS

#: The rules above. Raise it with any change to what they produce, so a stored
#: report says which rules filled it.
#: 4: the easiest word count is read on the one effort scale: hard and race tie, as do
#: threshold, hard and race, and an unlabelled set reads its intent's effort (round 2 item 18).
FILL_VERSION = 4

#: The one table a count left to a word is read by.
COUNT_FOR_WORD: dict[CountWord, int] = {"few": 4, "some": 8, "many": 16}
#: How much a part with no word for its amount weighs when open parts share metres.
UNWORDED: CountWord = "some"
#: The pool length metres are shared in when neither the athlete nor the plan names one.
DEFAULT_POOL_M = 25
#: The planned session's ``general_info.pool_length`` values that set the lengths the fill shares
#: metres in (science pre-review R2 item 4, F10). A 25-yard pool and open water are absent: they
#: keep the default, since a yard length is not whole metres and open water has no length.
_PLANNED_POOL_M: dict[str, int] = {"25m": 25, "50m": 50}


def planned_pool_m(pool_length: str | None) -> int | None:
    """The pool length in metres a planned session's ``general_info.pool_length`` gives the fill,
    or None when it gives none."""
    return _PLANNED_POOL_M.get(pool_length) if pool_length is not None else None
#: The labels that make a set a max effort, and what such a set rests for each rep. Not
#: "race": a race's sustained pace sits near CSS, not at a max effort (E-S145).
MAX_EFFORT: frozenset[IntensityLabel] = frozenset({"sprint"})
MAX_EFFORT_REST_RATIO = 2.0
#: The top of the easiest swim zone, as a fraction of CSS speed: the fastest an
#: easy part may be filled in to fit the stated time.
EASY_ZONE_TOP = float(SWIM_PACE_DEFAULTS[0]["upper"])  # type: ignore[arg-type]

#: What each number the fill may supply reads as while it is open.
_OPEN: dict[EstimatedField, object] = {
    "reps": 1,
    "rep_distance_m": None,
    "rep_seconds": None,
    "rep_seconds_each": None,
    "rest_seconds": None,
    "break_after_seconds": None,
}
#: The effort an unlabelled set reads as, by its intent, on the one scale a label reads on
#: (``EFFORT_RANK``). The table times any unlabelled set at 0.72 of CSS, between easy and moderate
#: (``swim_report._DEFAULT_SPEED_RATIO``). Unlabelled work is steady aerobic swimming: the parse
#: prompt's steady row (CSS pace x 1.1-1.25, 0.80-0.91 of CSS speed) and Swim Smooth's steady at
#: CSS +6 s/100 m (E-S42) put it above easy and below CSS, read here as moderate; the table's 0.72
#: default is unsupported (E-S162). Technique keeps the moderate it read before, and the ends and
#: recoveries easy.
_INTENT_EFFORT: dict[SetIntent, IntensityLabel] = {
    "recovery": "easy", "warmup": "easy", "cooldown": "easy", "technique": "moderate", "work": "moderate",
}


def _ceiling(field: str) -> float:
    """The schema's own upper bound on a set field, so a filled number always validates."""
    return next(m.le for m in SwimSet.model_fields[field].metadata if getattr(m, "le", None) is not None)


def _whole(value: float) -> float:
    """Whole units, half up: the same input gives the same number on every machine."""
    return float(math.floor(value + 0.5))


def _word_count(s: SwimSet) -> bool:
    """The count was a word, and no number was given for it."""
    return s.count_word is not None and s.reps == 1


def _open_part(s: SwimSet) -> bool:
    """A part with neither a distance nor a time. A part with a time and no
    distance is a pause, or a swim the athlete timed: it is left as it is."""
    return s.rep_distance_m is None and s.rep_seconds is None and s.rep_seconds_each is None


def needs_fill(report: SwimReport) -> bool:
    """Is anything open that the fill completes? A count left to a word, a part
    with neither a distance nor a time against a stated total distance, or breaks
    without a length. A swim with none of them is written out, and left alone."""
    return (
        any(_word_count(s) for s in report.sets)
        or (report.total_distance_m is not None and any(_open_part(s) for s in report.sets))
        or report.breaks
    )


def unfill_report(report: SwimReport) -> SwimReport:
    """The parse the fill started from: every number it supplied opened again."""
    if report.fill_version is None and not any(s.estimated for s in report.sets):
        return report
    sets = [
        {**s.model_dump(), **{field: _OPEN[field] for field in s.estimated}, "estimated": []}
        for s in report.sets
    ]
    return SwimReport.model_validate({**report.model_dump(), "sets": sets, "fill_version": None})


class _Fill:
    """The sets while the fill completes them, and what it supplied to each."""

    def __init__(self, sets: list[SwimSet]) -> None:
        self.sets = list(sets)
        self.marks: list[set[EstimatedField]] = [set() for _ in sets]

    def put(self, index: int, field: EstimatedField, value) -> None:
        self.sets[index] = self.sets[index].model_copy(update={field: value})
        self.marks[index].add(field)


def fill_report(report: SwimReport, *, planned_pool_m: int | None = None) -> SwimReport:
    """Complete a vague description against its stated totals, by the module's rules.

    Starts from the parse (:func:`unfill_report`), so the same transcription always
    gives the same sets, whatever was filled into the report it arrived as.
    ``planned_pool_m`` is the report's planned session's pool (:func:`planned_pool_m`): it
    sets the lengths rule 2 shares metres in when the parse has none, and goes nowhere
    else, never into ``report.pool_length_m``, so the gate's multiple-of-pool check never
    asks on the plan's say-so.
    """
    parse = unfill_report(report)
    if not needs_fill(parse):
        return parse
    fill = _Fill(parse.sets)
    _counts(fill)
    if parse.total_distance_m is not None:
        _distances(fill, parse.total_distance_m, parse.pool_length_m, planned_pool_m)
    css = parse.css_seconds_per_100m
    if css is not None:
        _times(fill, css)
    _max_effort_rests(fill)
    if css is not None and parse.total_minutes is not None:
        _fit_time(fill, css, parse.total_minutes * 60.0, breaks=parse.breaks)
    if not any(fill.marks):
        return parse
    sets = [{**s.model_dump(), "estimated": sorted(marks)} for s, marks in zip(fill.sets, fill.marks, strict=True)]
    return SwimReport.model_validate({**parse.model_dump(), "sets": sets, "fill_version": FILL_VERSION})


# ── the rules ────────────────────────────────────────────────────────────────


def _counts(fill: _Fill) -> None:
    """Rule 1. A part with no distance names an amount, not a count: its word
    weighs its share of the metres instead (rule 2)."""
    for i, s in enumerate(fill.sets):
        if s.count_word is not None and s.reps == 1 and s.rep_distance_m is not None:
            fill.put(i, "reps", COUNT_FOR_WORD[s.count_word])


def _effort(s: SwimSet) -> int:
    """A set's rank on the effort scale: its hardest label, else its intent's (:data:`_INTENT_EFFORT`)."""
    return max(EFFORT_RANK[label] for label in (s.intensity or [_INTENT_EFFORT[s.intent]]))


def _distances(fill: _Fill, total: int, pool: int | None, planned_pool: int | None) -> None:
    """Rule 2: the metres the stated total leaves, to the open parts or else to
    the easiest word count. Short or over is left as it is, for the gate to ask.

    ``pool`` is the report's own pool length. Without one, the planned session's is used only
    when the metres left are whole lengths of it, else 25 m: the plan never moves the total the
    athlete stated (science post-review, Must 3)."""
    left = total - sum(s.distance_m for s in fill.sets if s.rep_distance_m is not None)
    if pool is None:
        pool = planned_pool if planned_pool and left % planned_pool == 0 else DEFAULT_POOL_M
    open_parts = [i for i, s in enumerate(fill.sets) if _open_part(s)]
    if open_parts:
        _share_lengths(fill, open_parts, left, pool)
        return
    worded = [i for i, marks in enumerate(fill.marks) if "reps" in marks]
    if not worded:
        return
    # The easiest effort, and the later set of two alike.
    j = min(worded, key=lambda i: (_effort(fill.sets[i]), -i))
    s = fill.sets[j]
    reps = math.floor((left + s.distance_m) / (s.rounds * s.rep_distance_m) + 0.5)
    fill.put(j, "reps", int(min(max(1, reps), _ceiling("reps"))))


def _share_lengths(fill: _Fill, open_parts: list[int], left: float, pool: int) -> None:
    """Whole pool lengths to every rep of every open part, weighted by the count
    table, the lengths that do not divide given out largest share first.

    Every rep gets at least one length, so a part with many reps and a small share can
    take more than its share: the lengths that floor costs are taken back from the parts
    above one length a rep, the smallest remainder first (the reverse of the hand-out), so
    the parts never pass the stated total (version 3; version 2 overran it)."""
    lengths = math.floor(left / pool + 0.5)
    reps = {i: fill.sets[i].total_reps for i in open_parts}
    if lengths < sum(reps.values()):
        return  # no room for a length each: the parts stay open, and the gate asks
    weight = {i: COUNT_FOR_WORD[fill.sets[i].count_word or UNWORDED] for i in open_parts}
    scale = sum(weight[i] * reps[i] for i in open_parts)
    ideal = {i: lengths * weight[i] / scale for i in open_parts}
    per_rep = {i: max(1, math.floor(ideal[i])) for i in open_parts}
    spare = lengths - sum(per_rep[i] * reps[i] for i in open_parts)
    order = sorted(open_parts, key=lambda i: (-(ideal[i] - math.floor(ideal[i])), i))
    spare = _give_back(per_rep, reps, order, spare)
    placed = True
    while spare > 0 and placed:
        placed = False
        for i in order:
            if 0 < reps[i] <= spare:
                per_rep[i] += 1
                spare -= reps[i]
                placed = True
    for i in open_parts:
        fill.put(i, "rep_distance_m", float(min(per_rep[i] * pool, _ceiling("rep_distance_m"))))


def _give_back(per_rep: dict[int, int], reps: dict[int, int], order: list[int], spare: int) -> int:
    """The lengths the one-length floor costs, taken back from the parts above one length a
    rep, the smallest remainder first; the spare left (never below 0). Room for a length each
    was checked before, so a part above one length a rep is left while the parts are over.
    Version 3's rule: without it (version 2) the shares could pass the stated total."""
    while spare < 0:
        for i in reversed(order):
            if spare < 0 and per_rep[i] > 1:
                per_rep[i] -= 1
                spare += reps[i]
    return spare


def _times(fill: _Fill, css: float) -> None:
    """Rule 3: a time for every set with a distance and none, inside its send-off."""
    for i, s in enumerate(fill.sets):
        if s.rep_distance_m is None or s.rep_seconds is not None or s.rep_seconds_each is not None:
            continue
        each = []
        for round_index in range(1, s.rounds + 1):
            for rep_index in range(1, s.reps + 1):
                seconds = fallback_rep_seconds(s, intensity_for(s, round_index, rep_index), css)
                if s.send_off_seconds is not None:
                    seconds = min(seconds, s.send_off_seconds)
                each.append(min(max(1.0, _whole(seconds)), _ceiling("rep_seconds")))
        if len(set(each)) == 1:
            fill.put(i, "rep_seconds", each[0])
        else:
            fill.put(i, "rep_seconds_each", each)


def _max_effort_rests(fill: _Fill) -> None:
    """Rule 4: a max effort with no stated rest or send-off rests twice its swim."""
    for i, s in enumerate(fill.sets):
        if not s.intensity or not set(s.intensity) <= MAX_EFFORT:
            continue
        if s.total_reps < 2 or s.rest_seconds is not None or s.send_off_seconds is not None:
            continue
        swim = s.rep_seconds
        if swim is None and s.rep_seconds_each:
            swim = fmean(s.rep_seconds_each)
        if swim is not None:
            fill.put(i, "rest_seconds", min(_whole(MAX_EFFORT_REST_RATIO * swim), _ceiling("rest_seconds")))


def _fit_time(fill: _Fill, css: float, envelope: float, *, breaks: bool) -> None:
    """Rule 5. Only when every set is timed: a part nobody could time has minutes
    nobody knows, and fitting around them would hand those minutes to the rest."""
    if any(len(resolve_set(s, css).reps) != s.total_reps for s in fill.sets):
        return
    swum = _swum(fill, css)
    if swum > envelope:
        _speed_up(fill, css, envelope, swum)
        swum = _swum(fill, css)
    if breaks and swum < envelope:
        _place_breaks(fill, envelope - swum)


def _swum(fill: _Fill, css: float) -> float:
    return sum(resolve_set(s, css).block_seconds for s in fill.sets)


def _ratio(s: SwimSet, css_speed: float) -> float:
    return (s.rep_distance_m / s.rep_seconds) / css_speed


def _speed_up(fill: _Fill, css: float, envelope: float, swum: float) -> None:
    """The easy parts the fill timed, sped up by the least common factor that fits
    the stated time, none past ``EASY_ZONE_TOP``; at the top when nothing fits. A
    part on a send-off is not one of them: its clock, not its pace, sets its time."""
    css_speed = 100.0 / css
    easy = [
        i for i, s in enumerate(fill.sets)
        if "rep_seconds" in fill.marks[i] and s.send_off_seconds is None and _ratio(s, css_speed) < EASY_ZONE_TOP
    ]
    if not easy:
        return
    start = {i: _ratio(fill.sets[i], css_speed) for i in easy}
    reps = {i: fill.sets[i].total_reps for i in easy}
    distance = {i: fill.sets[i].rep_distance_m for i in easy}
    others = swum - sum(reps[i] * fill.sets[i].rep_seconds for i in easy)

    def times(factor: float) -> dict[int, float]:
        return {i: distance[i] / (min(start[i] * factor, EASY_ZONE_TOP) * css_speed) for i in easy}

    def total(factor: float) -> float:
        return others + sum(reps[i] * t for i, t in times(factor).items())

    top = EASY_ZONE_TOP / min(start.values())
    factor = top
    if total(top) < envelope:
        low, high = 1.0, top
        for _ in range(60):
            middle = (low + high) / 2
            if total(middle) > envelope:
                low = middle
            else:
                high = middle
        factor = high
    for i, seconds in times(factor).items():
        # Rounded to whole seconds, never to a pace past the top of the zone.
        fastest = math.ceil(distance[i] / (EASY_ZONE_TOP * css_speed))
        fill.put(i, "rep_seconds", max(_whole(seconds), float(fastest)))


def _place_breaks(fill: _Fill, left: float) -> None:
    """The time left, in whole seconds, shared equally after every set but the
    last (after the only set, when there is one); the earlier gaps take a spare second."""
    seconds = math.floor(left)
    if seconds <= 0:
        return
    gaps = list(range(len(fill.sets) - 1)) or [0]
    each, spare = divmod(seconds, len(gaps))
    for n, i in enumerate(gaps):
        share = each + (1 if n < spare else 0)
        if share > 0:
            fill.put(i, "break_after_seconds", float(min(share, _ceiling("break_after_seconds"))))
