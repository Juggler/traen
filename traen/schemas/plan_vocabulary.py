"""The plan's closed vocabularies that a schema below ``traen/plan`` speaks too.

A week's ``structure`` is a ``Literal``, so an invented value is refused at the
boundary with the valid ones named; ``traen/plan/schema.py``'s ``WeekFile`` is
validated against it. It sits here because a schema may not import ``traen.plan``
(schemas is at the bottom of the documented dependency direction, and the
``schemas-at-the-bottom`` harness check holds it there). The old season model's
block vocabularies left with it (plan-store package 5).

The one definition of a key session lives here too, for the same reason
(``KEY_SESSION_RULE``, ``is_key_session``): a session its block names, or a hard
one. A stored link is compared by ``traen.plan.key_sessions.entry_key``.

And the one map from a ``workout_type`` to what it intends (``WORKOUT_TYPE_TABLE``,
session stimulus W1a): the computed classes the prescription analysis accepts for it
(``traen.analytics.prescription``).

And the one shape of a planned session's id (``is_session_id``), which the plan and
the API's session routes both read.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict

# Declared microcycle shapes — how the week's hard sessions are deliberately
# arranged. A Literal, not a free str, so a typo
# fails validation at the boundary naming the valid values.
WeekStructure = Literal["alternating", "clustered", "double_day", "shock"]

#: A planned session's durable id: "s_" + ten lowercase alphanumerics. Minting draws hex
#: (``traen.plan.ids.new_session_id``), a subset; the broader shape admits an id an author
#: wrote ("s_tempo00001") and refuses a typo — a wrong prefix, uppercase, a wrong length, a
#: symbol (review M-4). ``put_sessions`` keeps a stored id, so every
#: reader holds to this one shape: the plan, a decision's ``session``, a readiness rule's
#: references and the API's session routes. A hex-only copy in the API once refused
#: sessions the plan had stored; ``tests/traen/app/test_session_id_shape.py`` holds every
#: reader and every session route to the plan's verdict.
_SESSION_ID_RE = re.compile(r"s_[a-z0-9]{10}")


def is_session_id(value: object) -> bool:
    """Whether ``value`` is a planned session's id. The whole string must match: a ``$``
    anchor would also pass an id with a trailing newline."""
    return isinstance(value, str) and _SESSION_ID_RE.fullmatch(value) is not None


#: A session id standing as its own token in a text: the same shape, not inside a longer word
#: (``xs_…``, ``s_…`` with an eleventh character, an underscore either side).
_SESSION_ID_TOKEN_RE = re.compile(rf"(?<!\w){_SESSION_ID_RE.pattern}(?!\w)")


def session_ids_in(text: str | None) -> list[str]:
    """The tokens shaped like a session id in ``text``, in order of first appearance, each once.
    What a plan write checks a reason's ids with (``traen.coach.write``); whether each names a
    session is the caller's question."""
    return list(dict.fromkeys(_SESSION_ID_TOKEN_RE.findall(text or "")))


# ── key sessions ─────────────────────────────────────────────────────────────
#
# A session is KEY when its block names it, or when it is hard (2026-09-28, a follow-up to
# the agent design's G6 and G17). The rule lives here, at the bottom of the stack, because
# more than one layer asks it: the execution report and the analyst's context
# (``traen.analytics``) and the dashboard (``traen.pages.dashboard``). Premise tracking and
# the session brief read it too, until they went with the in-app agents on 2026-10-29.
#
# A block names its key sessions as prose (``PlanBlock.key_sessions``). A session carries
# one by naming it in ``general_info.key_session``. The function reads the session alone.
# Whether the link names an entry of the block that owns the week is a question for
# ``traen.plan.key_sessions``, asked where the link is written and where the stored plan is
# validated. A stale link (the block re-worded the entry since) still makes the session
# key, so no session loses key status while its decision stands.

#: THE rule, in the words every description, refusal and brief uses. State it here only.
KEY_SESSION_RULE = (
    "a session its block names, linked by its general_info.key_session; a hard workout type for its sport, or a "
    "structure its prescription analysis reads as hard; a test; or difficulty 7 or more"
)

#: The description of ``general_info.key_session``, one for the four sports that carry it.
KEY_SESSION_LINK_DESC = (
    "The block key session this session carries: one entry of the key_sessions of the block that owns its "
    "week, as the block writes it (case and spacing aside). A linked session is key whatever its difficulty, so "
    "its owner states its decision with a progression policy. A new or changed link that names no entry is "
    "refused. Leave it out for a session the block does not name."
)


def _names_something(value: str) -> str:
    if not value.strip():
        raise ValueError("key_session names one of the block's key_sessions; leave it out rather than blank")
    return value


#: A link as authored. It is stored verbatim: the comparison normalises it, the store never does.
#: No length cap: a link must be able to hold any entry a block writes, and one that names no
#: entry is refused at the write anyway.
KeySessionLink = Annotated[str, AfterValidator(_names_something)]

#: The derived field on a run, bike or swim session's ``general_info``: its EFFECTIVE
#: intensity, the stricter of the label's and the structure's (session stimulus W1 item 4).
#: Every plan write derives it (``traen.coach.write``) against the one anchor read that write
#: makes, and the audit derives it for a draft. It is not content: an author never writes it
#: (a submitted value is refused), the round-trip reads leave it out, and its one-time
#: backfill wrote no revision. The spacing rules, the quality counts and key identity read it.
EFFECTIVE_INTENSITY_FIELD = "effective_intensity"

#: The values a plan write DERIVES onto a session's ``general_info`` rather than takes from
#: its author: the minutes the structure costs (where the ladder computes them; session
#: stimulus W3e) and the effective intensity (W1b). A derived-value-only difference is not a
#: change (``traen.coach.derived``), so a write refreshes them without a revision (on a session
#: still to come: a past or done one keeps them, ``traen.coach.past_guard``), and a read
#: that compares a live row with its revisions (``traen.plan.drift``) takes them from the
#: revision.
DERIVED_SESSION_FIELDS: tuple[str, ...] = ("estimated_duration_minutes", EFFECTIVE_INTENSITY_FIELD)

#: Its values: validation's hard / quality / easy ladder.
EffectiveIntensity = Literal["hard", "quality", "easy"]

#: The field's description, one for the three sports that carry it.
EFFECTIVE_INTENSITY_DESC = (
    "Derived at every write, never authored (a submitted value is refused): the stricter of the "
    "workout_type's intensity and the structure's, as the prescription analysis reads it."
)

# The hard workout types per sport: the intent of traen/plan/validation.py's sets, which
# answer the spacing question and stay separate from this one (#227). The spacing sets
# also hold ``test`` (decision D4); here a test is its own reason, "test".
_HARD_WORKOUT_TYPES = {
    "bike": {"threshold", "vo2max", "anaerobic", "sprint", "over_under"},
    "run": {"threshold", "vo2max", "speed", "hills"},
    "swim": {"threshold_css", "vo2_aerobic_power", "sprint_speed"},
}


def key_session_link(general_info: Mapping[str, object] | None) -> str | None:
    """The block key session a session carries: its ``general_info.key_session`` with the
    whitespace collapsed. None when it carries none (the key is absent, null or blank)."""
    link = (general_info or {}).get("key_session")
    if not isinstance(link, str):
        return None
    return " ".join(link.split()) or None


def key_session_reasons(sport: str, general_info: Mapping[str, object] | None) -> list[str]:
    """Why a session is key, by :data:`KEY_SESSION_RULE`, one short phrase per reason that
    holds, in the rule's order; empty when it is not key. The draft audit lists them before
    the put, so the author sees every session that will need a decision with a progression
    policy, and why (session stimulus W1 item 5)."""
    info = general_info or {}
    reasons: list[str] = []
    if (link := key_session_link(info)) is not None:
        reasons.append(f"linked '{link}'")
    workout_type = info.get("workout_type") or ""
    if workout_type in _HARD_WORKOUT_TYPES.get(sport, set()):
        reasons.append(f"hard type {workout_type}")
    elif workout_type != "test" and info.get(EFFECTIVE_INTENSITY_FIELD) == "hard":
        # A test's effective intensity is hard by its type (D4), never by its structure.
        reasons.append("hard by structure")
    if workout_type == "test":
        reasons.append("test")
    difficulty = info.get("difficulty")
    if isinstance(difficulty, (int, float)) and not isinstance(difficulty, bool) and difficulty >= 7:
        reasons.append(f"difficulty {difficulty:g}")
    return reasons


def is_key_session(sport: str, general_info: Mapping[str, object] | None) -> bool:
    """Whether a session is key, by :data:`KEY_SESSION_RULE`: it is linked to one of its
    block's key sessions, or it is hard (a hard workout type for its sport, a structure the
    prescription analysis reads as hard, a test, or difficulty 7 or more).

    ``general_info`` is the prescription's ``general_info`` as a mapping: a stored
    prescription's JSON, or a model's dump. It is None for a sport that has none. Every
    reader asks this one function: the execution report, the dashboard and the analyst's
    context.

    The structure's word is the derived :data:`EFFECTIVE_INTENSITY_FIELD` (session stimulus
    W1b, decision D1), which every plan write stores and the audit derives for a draft, so
    this function stays pure. It only ADDS: a session the structure makes hard becomes key,
    and no session loses key status. A session stored before the field existed, or one
    whose structure could not be read, falls back to the label alone."""
    return bool(key_session_reasons(sport, general_info))


# ── what a workout type intends: the one map (session stimulus W1a, decision D2) ──
#
# Per sport, every ``workout_type`` of its prescription model maps to the computed classes
# its prescription may read as. The computed class is the plan-side prescription analysis's
# reading of the structure (``traen.analytics.prescription``), under the band reader's own
# rules and the one intensity table (``traen.intensity_domains``). ``compatible`` is None for
# a type the class cannot check (terrain, a race's own pace, a test's protocol, a declared
# mix): ``not_checkable`` names why. No skill maps a workout type to a session type, so the rows
# are the alignment doc's reading of the (since retired) session skills (W1 item 2), which the
# owner reviews with D4. ``tempo`` keeps the running skill's sub-threshold meaning (D4).

#: The prescription analysis's computed classes: the band reader's labels plus the volume
#: gate's ``recovery`` and the mixed rule's ``mixed``.
ComputedClass = Literal["recovery", "endurance", "tempo", "threshold", "vo2max", "sprint", "mixed"]


class WorkoutTypeIntent(BaseModel):
    """Which computed classes fit one workout type of one sport."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    #: The computed classes compatible with the type; None when the class cannot check it.
    compatible: frozenset[ComputedClass] | None = None
    #: Why the class cannot check the type (set exactly when ``compatible`` is None).
    not_checkable: str | None = None


def _checks(*classes: ComputedClass) -> WorkoutTypeIntent:
    return WorkoutTypeIntent(compatible=frozenset(classes))


def _unchecked(why: str) -> WorkoutTypeIntent:
    return WorkoutTypeIntent(not_checkable=why)


#: THE table: sport -> workout_type -> intent. Every workout type of the run, bike and swim
#: prescription models is here (``tests/traen/analytics/prescription``: coverage).
WORKOUT_TYPE_TABLE: Mapping[str, Mapping[str, WorkoutTypeIntent]] = MappingProxyType({
    "run": MappingProxyType({
        "recovery": _checks("recovery", "endurance"),
        "easy": _checks("recovery", "endurance"),
        "long": _checks("endurance", "mixed"),
        "tempo": _checks("tempo"),
        "threshold": _checks("threshold"),
        "vo2max": _checks("vo2max"),
        "speed": _checks("vo2max", "sprint"),
        "hills": _unchecked("terrain sets the load, not pace"),
        "fartlek": _unchecked("effort-led by design"),
        "race_prep": _unchecked("depends on the race"),
        "test": _unchecked("a test follows its protocol"),
        "mixed": _unchecked("declared mixed"),
    }),
    "bike": MappingProxyType({
        "recovery": _checks("recovery", "endurance"),
        "endurance": _checks("recovery", "endurance"),
        "tempo": _checks("tempo"),
        "sweet_spot": _checks("tempo", "threshold"),
        "threshold": _checks("threshold"),
        "vo2max": _checks("vo2max"),
        "anaerobic": _checks("vo2max", "sprint"),
        "sprint": _checks("sprint", "vo2max"),
        "over_under": _checks("threshold", "vo2max", "mixed"),
        "skills": _unchecked("a skills session"),
        "race_prep": _unchecked("depends on the race"),
        "test": _unchecked("a test follows its protocol"),
        "mixed": _unchecked("declared mixed"),
    }),
    "swim": MappingProxyType({
        "recovery": _checks("recovery", "endurance"),
        # An aerobic set may sit in Tempo, 0.90-0.95 of CSS (Swim Smooth's steady, CSS +6 s/100 m, does for a
        # CSS faster than about 1:54/100 m; E-S42, E-S249): never a mismatch, never hard by its class, but
        # quality, not easy (WORKLOG D256, the analysis's ``_effective``).
        "aerobic_endurance": _checks("endurance", "tempo"),
        "threshold_css": _checks("threshold"),
        "vo2_aerobic_power": _checks("vo2max"),
        "sprint_speed": _checks("sprint", "vo2max"),
        "race_pace": _unchecked("race pace depends on the race"),
        "drill": _unchecked("a drill session"),
        "open_water": _unchecked("open water is paced by effort"),
        "test": _unchecked("a test follows its protocol"),
        "mixed": _unchecked("declared mixed"),
    }),
})


def workout_type_intent(sport: str, workout_type: str | None) -> WorkoutTypeIntent | None:
    """The table's row for ``workout_type`` of ``sport``; None for a sport or type it lacks."""
    if not workout_type:
        return None
    return WORKOUT_TYPE_TABLE.get(sport, {}).get(workout_type.lower())


#: The computed classes an easy workout type is checked against, and nothing above them.
_EASY_CLASSES: frozenset[ComputedClass] = frozenset({"recovery", "endurance"})


#: What an easy type may read beside an easy class and stay an easy-intent type: a run's long its finish
#: (mixed), a swim's aerobic set its Tempo zone (D256; that session reads quality, not easy). Pinned per
#: sport by ``test_easy_intent_types``.
_EASY_BESIDE: frozenset[ComputedClass] = frozenset({"mixed", "tempo"})


def _easy_intent(sport: str, types: Mapping[str, WorkoutTypeIntent]) -> frozenset[str]:
    return frozenset(
        workout_type for workout_type, intent in types.items()
        if intent.compatible is not None and intent.compatible & _EASY_CLASSES
        and intent.compatible <= _EASY_CLASSES | _EASY_BESIDE
    )


#: The workout types that intend easy work, per sport (D245): every type :data:`WORKOUT_TYPE_TABLE` checks
#: as recovery or endurance, alone or beside :data:`_EASY_BESIDE`. Run easy, recovery, long; bike
#: endurance, recovery; swim aerobic_endurance, recovery. A type the table cannot check (fartlek,
#: race_prep, mixed, a swim's race_pace) is not easy intent, whatever its label's intensity.
EASY_INTENT_TYPES: Mapping[str, frozenset[str]] = MappingProxyType({
    sport: _easy_intent(sport, types) for sport, types in WORKOUT_TYPE_TABLE.items()
})
