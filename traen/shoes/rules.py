"""Which run takes which shoe: the order of shoe types per kind of run, the tie and the warning (WP45, D108; WP46).

Pure functions; nothing here reads the database or calls a model. Every rule is stated once, here, as the
sport-science pre-reviews gave it (WP45 "Must change 1", 3, 4, 5; WP46 1, 3 and 4); its claims are
``science/evidence.md`` E-S45 to E-S52.

**The order is a convention, and the athlete's choice always wins.** No study prescribes a shoe type per
session type (E-S48), so the rows below are traen's convention over the kinds of run (``RuleRow``) the pick job
reads. A choice the athlete made is never overwritten by a pick (``traen.shoes.store``).

**Which run is which kind**: the pick job's model names the kind from the whole session, by the eleven kinds and
the rules the prompt states (``traen.llm.shoe_pick``, the one place they are written for the model). The plain
rule (:func:`plain_rule_row`) reads the structured fields alone: ``race_prep`` is ``race``; ``vo2max`` and
``speed`` are ``fast_intervals``; ``threshold``, ``tempo`` and ``fartlek`` are ``tempo``; a ``long`` run is
``long_quality`` with quality or hard effective intensity, else ``long``; ``easy`` and ``recovery`` are ``easy``;
``hills`` and ``mixed`` are ``hills_mixed``; ``test`` is ``test``; a run with no run workout type is
``general``.

**The order** (:data:`SHOE_ORDER`): for each kind, the shoe types tried in turn; the first type the athlete
owns an active shoe of is picked. The first type is the kind's own; every later one is a stand-in, and the line
beside the pick says so (:func:`rule_line`). A trail shoe is the last stand-in on every road kind and a road
shoe stands in on a trail run, so while the athlete owns any active shoe but ``other`` or track spikes, every
kind gets a pick. Track spikes appear on the track row only; ``other`` on none (only the ``test`` row keeps an
``other`` shoe, the one the athlete tested in).

=====================  ================================================================
Kind (``RuleRow``)     Order of shoe types
=====================  ================================================================
``race``               race, tempo, daily, max_cushion, trail
``track_intervals``    track_spikes, race, tempo, daily, max_cushion, trail
``fast_intervals``     tempo, race, daily, max_cushion, trail
``tempo``              tempo, daily, race, max_cushion, trail
``long_quality``       tempo, daily, race, max_cushion, trail
``long``               daily, max_cushion, tempo, race, trail
``easy``               max_cushion, daily, tempo, race, trail
``hills_mixed``        daily, tempo, max_cushion, race, trail
``general``            daily, tempo, max_cushion, race, trail
``trail``              trail, daily, max_cushion, tempo, race
``test``               no order: the shoe of the athlete's last test of the same protocol
=====================  ================================================================

Adding a kind is one row of :data:`SHOE_ORDER` (and its line in :data:`RULE_LINES`). Changing the table must
raise :data:`RULES_VERSION` (``tests/traen/test_shoe_rules.py::test_the_rules_version_rises_with_the_table``
pins the two together), which enters the shoes fingerprint (``traen.shoes.store.shoes_fingerprint_of``), so every
unconfirmed job pick of a run not yet done is re-made from its stored kind at the next sweep, with no model call.

**The test row keeps the shoe.** The shoe changes running economy (E-S45), so a test run in another shoe can
move the pace threshold traen derives from it: a test takes the shoe of the athlete's last test of the same
protocol (``traen.shoes.store.last_test_shoe`` finds it, counting only a shoe the athlete chose or confirmed),
whatever its type, and with none on record, or that shoe no longer active, picks nothing; the caller then shows
:data:`TEST_WITH_NO_SHOE`. The first test sets the reference, so the athlete chooses it.

**The athlete's pins** (WP46 PR 2; science pre-review 5): a pin says "this shoe for every run of that kind" and
sits in front of the order (:func:`shoe_for_kind`, the one function the card's table and the sweep's pick both go
through), any active shoe of the athlete's, an ``other`` one included; ``test`` cannot be pinned
(:data:`PINNABLE`). Retiring a shoe ends its pins for good (``traen.shoes.store``). A pin never changes the order
or :data:`RULES_VERSION`; the open pins enter the shoes fingerprint instead. The table's words: the kind's label is
the left half of its line (:func:`kind_label`), and the marks are :func:`stand_in_line`, :func:`pin_line`,
:func:`retired_line` and :func:`offer_sentence`, which say what the athlete set or lacks and never what a shoe
is good for (``tests/traen/test_shoe_wording.py`` scans every one).

``only_shoe`` is no kind of run but a marker WP45 stored for a lone general trainer, with no model call. It is no
longer written (WP46: with one shoe the model is asked too, so the stored kind is the kind read), and is still
read: its line is "Your only active shoe", and no pick is made from it (the sweep asks the model instead).

**The tie** between two active shoes of one type: the athlete's first-choice mark, then the shoe with the fewest
kilometres (a convention, not a finding: E-S46 is no reason to rotate), then the lower id so the answer never
depends on list order. The fewest-kilometres step is the ONLY place a distance is read: the TYPE a run takes is
decided without any distance or limit (pre-review "Must change 3"), so a pick is never a hidden statement about
wear, and no shoe is steered away from for having passed its limit.

**The plain rule** (:func:`plain_rule_row`) reads a planned run's structured fields alone: its ``workout_type``
(:data:`WORKOUT_TYPE_ROWS`) and, for a long run, its effective intensity. No planned-session field states a
track, a trail or a race, so the plain rule never names ``track_intervals`` or ``trail``. The pick job names a
kind from the whole session and is scored against this rule; when the model gives no kind, the job takes this
rule's (WP46 PR 3, science pre-review addendum 1), and the line beside the pick gains :data:`KIND_FROM_PLAN`
(:func:`with_kind_source`). On a trail or track session the fields cannot say trail or track, so a road pick
there is not marked as a stand-in.

**The warning** (pre-review "Must change 5"; E-S47, E-S49, E-S51, E-S52): when a shoe's distance has reached the
limit the athlete set, exactly "<name> has reached <n> km, the limit you set.", ``n`` the limit as entered: a
whole number of kilometres, never rounded (a fractional limit is refused at the boundary). It says nothing of
injury, wear, lost cushioning or speed, or replacing the shoe, and no default limit exists for any type (E-S50,
E-S51).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from enum import StrEnum
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict

from traen.enums import ShoeType
from traen.plan.schema import PlannedSession
from traen.plan.validation import effective_intensity


class RuleRow(StrEnum):
    """One row of the table above: the kind of run a pick is made for."""

    RACE = "race"
    TRACK_INTERVALS = "track_intervals"
    FAST_INTERVALS = "fast_intervals"
    TEMPO = "tempo"
    LONG_QUALITY = "long_quality"
    LONG = "long"
    EASY = "easy"
    HILLS_MIXED = "hills_mixed"
    #: A run that fits no other kind (WP46 PR 3): steady or moderate, a progression that stays below threshold,
    #: or no stated effort and not filed easy or recovery. Ordered as ``hills_mixed``.
    GENERAL = "general"
    TRAIL = "trail"
    TEST = "test"
    #: Not a kind of run: the marker WP45 stored for a lone general trainer, with no model call. No longer
    #: written (WP46) but still read: a stored value is never removed or renamed. The model never names it.
    ONLY_SHOE = "only_shoe"


_R, _T = RuleRow, ShoeType

#: The version of the table below (the module docstring). It enters the shoes fingerprint
#: (``traen.shoes.store.shoes_fingerprint_of``), so the next sweep re-makes every unconfirmed job pick of a run
#: not yet done from its stored kind, with no model call. 1 was WP45's fallback chains, 2 PR 1's table, 3 adds
#: ``general`` (PR 3).
RULES_VERSION = 3

#: The order of shoe types per kind of run (the module docstring's table): the kind's own type first, then the
#: stand-ins. ``test`` has no order (the last test's shoe); ``only_shoe`` is no kind.
SHOE_ORDER: Mapping[RuleRow, tuple[ShoeType, ...]] = MappingProxyType({
    _R.RACE: (_T.RACE, _T.TEMPO, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    _R.TRACK_INTERVALS: (_T.TRACK_SPIKES, _T.RACE, _T.TEMPO, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    _R.FAST_INTERVALS: (_T.TEMPO, _T.RACE, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    _R.TEMPO: (_T.TEMPO, _T.DAILY, _T.RACE, _T.MAX_CUSHION, _T.TRAIL),
    _R.LONG_QUALITY: (_T.TEMPO, _T.DAILY, _T.RACE, _T.MAX_CUSHION, _T.TRAIL),
    _R.LONG: (_T.DAILY, _T.MAX_CUSHION, _T.TEMPO, _T.RACE, _T.TRAIL),
    _R.EASY: (_T.MAX_CUSHION, _T.DAILY, _T.TEMPO, _T.RACE, _T.TRAIL),
    _R.HILLS_MIXED: (_T.DAILY, _T.TEMPO, _T.MAX_CUSHION, _T.RACE, _T.TRAIL),
    _R.GENERAL: (_T.DAILY, _T.TEMPO, _T.MAX_CUSHION, _T.RACE, _T.TRAIL),
    _R.TRAIL: (_T.TRAIL, _T.DAILY, _T.MAX_CUSHION, _T.TEMPO, _T.RACE),
})

#: The one line a screen shows beside a picked shoe: the row, never prose from a model.
RULE_LINES: Mapping[RuleRow, str] = MappingProxyType({
    _R.RACE: "Race or race-pace run → race shoe",
    _R.TRACK_INTERVALS: "Track session → track spikes",
    _R.FAST_INTERVALS: "Fast intervals off the track → tempo shoe",
    _R.TEMPO: "Tempo, threshold or fartlek → tempo shoe",
    _R.LONG_QUALITY: "Long run with quality → tempo shoe",
    _R.LONG: "Long run → daily shoe",
    _R.EASY: "Easy run → max-cushion shoe",
    _R.HILLS_MIXED: "Hills or mixed run → daily shoe",
    _R.GENERAL: "General run → daily shoe",
    _R.TRAIL: "Trail run → trail shoe",
    _R.TEST: "Test → the shoe of your last test",
    _R.ONLY_SHOE: "Your only active shoe",
})

#: How a line names a shoe type (:func:`rule_line`).
SHOE_TYPE_WORDS: Mapping[ShoeType, str] = MappingProxyType({
    _T.RACE: "race shoe",
    _T.TRACK_SPIKES: "track spikes",
    _T.TEMPO: "tempo shoe",
    _T.DAILY: "daily shoe",
    _T.MAX_CUSHION: "max-cushion shoe",
    _T.TRAIL: "trail shoe",
    _T.OTHER: "other shoe",
})

#: Each type's one line, as the add form offers it (pre-review "Must change 1", in the post-review's words:
#: a convention, the athlete's choice wins). ``other`` is never a target: only the ``test`` row keeps it.
SHOE_TYPE_LINES: Mapping[ShoeType, str] = MappingProxyType({
    _T.RACE: "Plated race shoe: races and race-pace work.",
    _T.TRACK_SPIKES: "Track sessions only.",
    _T.TEMPO: "Light trainer: tempo, threshold, fartlek and fast intervals off the track.",
    _T.DAILY: "General aerobic, long and hill runs.",
    _T.MAX_CUSHION: "Easy and recovery runs.",
    _T.TRAIL: "Off-road terrain.",
    _T.OTHER: "Picked for you only for a test you last ran in it.",
})

#: What a test with no earlier test of its protocol on record says, instead of a shoe.
TEST_WITH_NO_SHOE = "Pick the shoe you test in."

#: The row each run ``workout_type`` reads (``WORKOUT_TYPE_TABLE["run"]``, every key exactly once). ``long``
#: becomes ``long_quality`` when the session's effective intensity is quality or hard (:func:`plain_rule_row`).
WORKOUT_TYPE_ROWS: Mapping[str, RuleRow] = MappingProxyType({
    "recovery": _R.EASY,
    "easy": _R.EASY,
    "long": _R.LONG,
    "tempo": _R.TEMPO,
    "threshold": _R.TEMPO,
    "fartlek": _R.TEMPO,
    "vo2max": _R.FAST_INTERVALS,
    "speed": _R.FAST_INTERVALS,
    "hills": _R.HILLS_MIXED,
    "mixed": _R.HILLS_MIXED,
    "race_prep": _R.RACE,
    "test": _R.TEST,
})


class ShoeCandidate(BaseModel):
    """One of the athlete's ACTIVE shoes, as a pick sees it. ``km`` is read only by the tie rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: uuid.UUID
    shoe_type: ShoeType
    first_choice: bool
    km: float


def pick_shoe(
    rule_row: RuleRow, active_shoes: Sequence[ShoeCandidate], *, last_test_shoe_id: uuid.UUID | None = None,
) -> ShoeCandidate | None:
    """The shoe for a run of ``rule_row`` from the athlete's active shoes, or None (the module docstring's rules):
    a shoe whenever the athlete has an active shoe of a type in the kind's order.

    ``last_test_shoe_id`` is read by the ``test`` row only: the shoe of the athlete's last test of the same
    protocol, which must still be among ``active_shoes``. ``only_shoe`` has no order and picks nothing.
    """
    if rule_row is RuleRow.TEST:  # continuity, whatever the type: an `other` shoe the athlete tested in too
        return next((shoe for shoe in active_shoes if shoe.id == last_test_shoe_id), None)
    for shoe_type in SHOE_ORDER.get(rule_row, ()):
        of_type = [shoe for shoe in active_shoes if shoe.shoe_type == shoe_type]
        if of_type:
            # The tie: the first-choice mark, then the fewest kilometres (a convention), then the id.
            return min(of_type, key=lambda shoe: (not shoe.first_choice, shoe.km, shoe.id.int))
    return None


#: The kinds the athlete can pin (WP46 PR 2): every kind with an order. ``test`` keeps the last test's shoe and
#: is found by the plan's structured test fields, so it is never pinned (science pre-review addendum 3).
PINNABLE: tuple[RuleRow, ...] = tuple(SHOE_ORDER)

#: The rows of the table "Which shoe for which run", in order: every kind with an order, then ``test``.
TABLE_KINDS: tuple[RuleRow, ...] = (*SHOE_ORDER, RuleRow.TEST)

#: What the table's ``test`` row says in place of a shoe (the science post-review of WP46 PR 2: it says the
#: condition ``store.last_test_shoe`` applies). ``RULE_LINES[TEST]`` stays the line beside a shoe actually kept.
TEST_ROW_SENTENCE = "The shoe of your last test of the same kind, if you chose or confirmed it; else you pick."


#: The words beside a planned run's shoe about its kind (WP46 PR 3, part 2; science pre-review addendum 3): "Read
#: as: <label>" reports the classification, never advice; "Set by you" marks the athlete's kind; "Change kind"
#: names the control, which lists the labels of :data:`PINNABLE` (never ``test``) and "traen's reading", which takes
#: the athlete's kind off. The screen writes them (``ShoePick.svelte``); ``tests/traen/test_shoe_wording.py`` holds
#: the two to each other and scans them.
READ_AS = "Read as"
#: The line's head where the model did NOT read the kind (the science post-review of #813): the plan's workout
#: type, a test, or the athlete's own setting. "Read as" is said only of a kind the model read.
KIND_IS = "Kind: "
SET_BY_YOU = "Set by you"
CHANGE_KIND = "Change kind"
TRAENS_READING = "traen's reading"


def kind_line(rule_row: RuleRow, kind_source: str | None) -> str:
    """The line beside a planned run's shoe naming its kind: "Read as: <label>" when the model read it (``model``,
    or NULL on a pick stored before the source was), else "Kind: <label>" (the plan's workout type, a test, the
    athlete's own kind, which the screen marks "Set by you")."""
    label = kind_label(rule_row)
    if kind_source in ("model", None) and rule_row is not RuleRow.TEST:
        return f"{READ_AS}: {label}"
    return f"{KIND_IS}{label}"


def shoe_for_kind(
    rule_row: RuleRow, active_shoes: Sequence[ShoeCandidate], pins: Mapping[RuleRow, uuid.UUID], *,
    last_test_shoe_id: uuid.UUID | None = None,
) -> ShoeCandidate | None:
    """The shoe traen uses for a run of ``rule_row``: the athlete's pin of that kind while its shoe is among the
    ``active_shoes`` (any type, an ``other`` shoe included: it is the athlete's statement), else
    :func:`pick_shoe`. The one function both the table the card shows and the sweep's pick go through, so a
    pin decides both. A pin sits in front of the order and never changes it; ``test`` takes no pin."""
    pinned = pins.get(rule_row) if rule_row in PINNABLE else None
    if pinned is not None:
        shoe = next((shoe for shoe in active_shoes if shoe.id == pinned), None)
        if shoe is not None:
            return shoe
    return pick_shoe(rule_row, active_shoes, last_test_shoe_id=last_test_shoe_id)


def kind_label(rule_row: RuleRow) -> str:
    """The kind's label on a screen: exactly the left half of its line ("Easy run")."""
    return RULE_LINES[rule_row].split(" → ")[0]


def stand_in_line(rule_row: RuleRow, picked_type: ShoeType | None) -> str | None:
    """The table's mark for a shoe the ORDER picked that is not of the kind's first type: "Stand-in: you have no
    active <first type>"; on the trail row "... (a road shoe)". (The line beside a pick, :func:`rule_line`, keeps
    its own words.) None for the first type, no shoe, or a kind with no
    order. A pinned shoe is the athlete's statement, never a stand-in: the caller asks only for an order pick."""
    order = SHOE_ORDER.get(rule_row, ())
    if not order or picked_type is None or picked_type == order[0]:
        return None
    road = " (a road shoe)" if rule_row is RuleRow.TRAIL else ""
    return f"Stand-in: you have no active {SHOE_TYPE_WORDS[order[0]]}{road}"


def pin_line(rule_row: RuleRow) -> str:
    """The line beside a job pick whose shoe came from the athlete's pin: the kind's label and "set by you",
    never "you have none" (the athlete may own the first type and chose another)."""
    return f"{kind_label(rule_row)}: set by you"


def offer_sentence(rule_row: RuleRow, shoe_name: str) -> str:
    """The offer after the athlete changes a planned run's shoe: "Use <shoe> for every <label> run", the label
    as its line names it and " run" added only where the label names no run or session ("Easy run", never
    "Easy run run")."""
    label = kind_label(rule_row)
    words = set(label.lower().replace(",", " ").split())
    return f"Use {shoe_name} for every {label}{'' if words & {'run', 'session'} else ' run'}"


def retired_line(shoe_name: str) -> str:
    """The mark on a row whose last pin ended because its shoe was retired."""
    return f"Changed: {shoe_name} retired"


def plain_rule_row(planned_session: PlannedSession) -> RuleRow | None:
    """The row a fixed rule reads from a planned run's structured fields alone; ``general`` for a run that
    carries no run ``workout_type``; None for a session that is not a run. Pure: no model, no database."""
    if planned_session.sport != "run":
        return None
    info = getattr(planned_session.prescription, "general_info", None)
    row = WORKOUT_TYPE_ROWS.get(getattr(info, "workout_type", None) or "")
    if row is None:
        return RuleRow.GENERAL
    if row is RuleRow.LONG and effective_intensity(planned_session) in ("hard", "quality"):
        return RuleRow.LONG_QUALITY
    return row


#: The sentence the line beside a pick gains when its kind was read from the plan's workout type because the
#: model gave none (science pre-review addendum 1: exactly these words).
KIND_FROM_PLAN = "Kind from the plan's workout type; the session's text was not read."


def with_kind_source(line: str, kind_source: str | None, *, kind: RuleRow) -> str:
    """``line`` as a screen shows it beside a pick of ``kind`` whose kind came from ``kind_source``
    (``traen.db.shoe_models.KIND_SOURCES``): with :data:`KIND_FROM_PLAN` after it when the plan's workout type
    named the kind because the model gave none, else unchanged (``model``, or NULL on a pick stored before the
    source was). A ``test`` is the plan's word by definition, never a fallback, so its line is unchanged (the
    science reviewer, tuning round 1)."""
    return f"{line}. {KIND_FROM_PLAN}" if kind_source == "plan" and kind is not RuleRow.TEST else line


def rule_line(rule_row: RuleRow, picked_type: ShoeType | None) -> str:
    """The line a screen shows beside a pick: the kind's own line when its first type was picked (and always for
    ``test`` and ``only_shoe``), else "<kind line>; you have none, so: <picked type> (stand-in)", and on a trail
    run "...: <picked type> (a road shoe, stand-in)" (WP46 science pre-review 3: a claim of fact, never one of
    fitness; the banned words are pinned by a test over every line this can produce)."""
    line = RULE_LINES[rule_row]
    order = SHOE_ORDER.get(rule_row, ())
    if not order or picked_type is None or picked_type == order[0]:
        return line
    road = rule_row is RuleRow.TRAIL and picked_type in order
    return f"{line}; you have none, so: {SHOE_TYPE_WORDS[picked_type]} ({'a road shoe, ' if road else ''}stand-in)"


def warning_sentence(name: str, *, warn_at_km: int | None, km: float) -> str | None:
    """The warning when ``km`` has reached the athlete's limit, exactly the template with the limit as entered;
    None below it or with none."""
    if warn_at_km is None or km < warn_at_km:
        return None
    return f"{name} has reached {warn_at_km} km, the limit you set."
