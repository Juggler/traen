"""Sports-science invariant checks for traen planned sessions.

CHECKS IMPLEMENTED
==================
Each check is a pure function over sessions, one at a time:

    check_<name>(weeks: list[WeekFile]) -> list[Violation]

The checks over a whole plan (unique weeks, the old season row's blocks, races, injuries and
availability windows, the week-to-week ramp, the hard/easy spacing, the taper, an undeclared
fuelling plan) left with ``run_all_checks``, their one caller, in plan-store package 5: a
restore validates what it restores as ``put_sessions`` validates what it writes. Their code is
in git history.

Checks are grouped into:

5. Authoring quality (severity: "error" — the hard gate)
   a. structure_in_prose     — a work leaf whose `description` or
                               `open_instruction` carries prescribed set
                               structure: a rep scheme ("6x800m @ 3:20/km"),
                               prescribed rest ("90s jog recovery"), or a
                               compound '+'-joined set. A leaf with no intent,
                               and the session's own `description` when its
                               structure is empty or only warm-up, cool-down and
                               rest steps, are read for a rep scheme or a
                               compound set only, never for rest prose.
                               Violates the Structured Authoring Contract; renders
                               as one opaque row and cannot be exported per-rep.
                               Warm-up, cool-down, recovery, technique and
                               activation leaves may summarise drills in prose.
                               Blocks every put.

5b. Fuelling authoring (gap 12)
   a. fuelling_in_prose      — advisory (warning): a QUANTIFIED fuelling rate
                               ("~60 g carbs/h", "500-750 ml/h") in prescription
                               prose. Advisory over the stored corpus because the
                               violation pre-exists there; NEW writes are refused
                               by require_fuelling_structured (the hard half of
                               the same detector, run on the submission only).

5c. Strength time realism
   a. strength_duration_realism
                             — advisory (warning): a strength session whose
                               authored estimated_duration_minutes sits outside
                               a tolerance band around what its own blocks tree
                               costs (work + per-set set-up + rest between sets
                               + a minute moving between exercises). The
                               estimate carries TWO totals: the full cost, and
                               the DECLARED minimum inside it (declared work +
                               declared rest, no allowance this estimator
                               invented). More than
                               STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES short of
                               the declared minimum is
                               STRENGTH_DURATION_UNDERESTIMATED; short of the
                               full estimate by the same margin while the
                               declared minimum still fits is
                               STRENGTH_DURATION_OPTIMISTIC; more than
                               STRENGTH_DURATION_OVER_TOLERANCE_MINUTES above the
                               full estimate is STRENGTH_DURATION_OVERESTIMATED.
                               The band is asymmetric because the cost model is a
                               FLOOR by construction — the wide over-side absorbs
                               its own under-reading. Advisory over the stored
                               corpus because the underestimate pre-exists there;
                               NEW writes are refused on the same band by
                               require_strength_duration_realistic, run on the
                               submission only — and only on the two verdicts
                               argued from a number the estimator did not invent
                               (issue #261), so a heuristic shortfall is reported
                               and never enforced.

6. Duration resolvability (severity: "warning")
   a. duration_unresolved    — an open-mode leaf step with no fixed time. The
                               session total is structure-derived, so such a
                               step contributes no reliable duration. Distance
                               steps derive from the sport's speed reference
                               and are never flagged.

7. Intensity sanity — enforced in the prescription models, not here: each
   sport's IntensityTarget hard-rejects a percent outside its physiological
   band (bike 20-300, run 20-170, swim 20-150) with a fraction-typo hint,
   so a bad percent can never reach the stored plan.

8. Athlete-facing leakage (severity: "warning")
   a. athlete_facing_leak    — coach-internal strings that reach the dashboard:
                               a title beginning with a `D`-day code
                               ("D03 AM — …") or a description ending in a
                               "Full detail: …/*.md" pointer. Kept in LOCKSTEP
                               with the display-side strippers in
                               web/src/lib/words.js.

11. Intensity targets (session stimulus W2a)
   a. intensity_targets      — advisory (warning) over the stored corpus: a
                               target whose `of` anchor is another sport's
                               (TARGET_ANCHOR_WRONG_SPORT), a zone name its
                               anchor's zone set does not hold
                               (TARGET_ZONE_UNKNOWN), an RPE outside 1-10
                               (TARGET_RPE_OUT_OF_RANGE), or an offset whose
                               anchor is not a pace (TARGET_OFFSET_NOT_PACE;
                               the owner's ruling on P1-04, 2026-10-02). NEW writes are
                               refused by require_intensity_targets_valid.

SUBMISSION-ONLY GUARDS
======================
Four of the checks above carry a HARD half that runs on the sessions a write
SUBMITS or restores and never over the stored corpus — `require_test_protocol_markers`,
`require_fuelling_structured`, `require_strength_duration_realistic`,
`require_intensity_targets_valid` (gap 2's rule: a violation already ON RECORD must not
deadlock an unrelated write, while a session being re-authored has to meet the current
guard). Advisory over the corpus, refusal on the submission — one detector, two
spendings of it.

`submission_blockers` returns those refusals as DATA instead of raising, so a
read-only caller (`plan_audit` over the sessions of its weeks and a draft) can show every one at once. It shares the
enumerators the gates raise from, so a preview and the refusal it predicts cannot
disagree about what is wrong.

SESSION INTENSITY CLASSIFICATION (per sport)
=============================================
`session_intensity` answers ONE question — what does this session cost to
recover from, and does it train the phase — in three values, and the callers
pick the one they actually mean. Issue #227: reading a single HARD/not-HARD
label as the answer to both is how a week with three prescribed sweet-spot
rides came to be described as "all-easy" with "zero hard sessions".

  hard    — at/above threshold. Drives the RECOVERY-SPACING rules (48 h between
            hard runs, no consecutive hard days, same-day stacks). `is_hard_session`.
  quality — a deliberate sub-threshold quality stimulus whose recovery cost does
            NOT warrant the hard-session spacing rules. Counts as QUALITY EXPOSURE
            ("did this week train what the phase is for") and against the weekly
            per-sport quality cap. `is_quality_session` covers hard + quality.
  easy    — everything else.

Defined precisely to avoid false positives. Mixed/race_prep are excluded from
both sets (effort unknown without a full session read). A test is HARD in every
sport (the owner's decision D4 of 2026-10-03): a maximal effort whose protocol
wants rested legs, which is what the spacing rules protect. It is not a VO2max
session for the VO2max count, and the compatibility table does not check it.

  HARD     Bike:  threshold, vo2max, anaerobic, sprint, over_under, test
           Run:   threshold, vo2max, speed, hills, test
           Swim:  threshold_css, vo2_aerobic_power, sprint_speed, test
  QUALITY  Bike:  sweet_spot, tempo
           Run:   tempo (WORKLOG D255(a), E-S240)
           Swim:  —

Strength and Other: always "easy" here (no workout_type intensity signal) —
which is a statement about this classifier, not about the session.

Those sets are the LABEL's word (`session_intensity`). The rules read the
EFFECTIVE intensity (`effective_intensity`, session stimulus W1b): the stricter
of the label's word and the structure's, which every plan write derives into
`general_info.effective_intensity` from the prescription analysis. A mixed,
fartlek or easy-labelled session whose structure is hard is spaced and counted
as hard; the structure never lowers what the label says, and a declared sweet
spot that reads sweet spot stays quality (#227).

NEITHER set is the answer to "how much time is above threshold": that is a
zone-domain question, answered by minutes in the one intensity table,
`traen/intensity_domains.py::DOMAIN_TABLE`, where bike Z3/Z4
(sweet spot included) is the MIDDLE domain and only Z5+ is high.

CHECKS SKIPPED (with rationale)
=================================
- Day-level ISO date cross-check: PlannedSession.day can be a weekday name
  (mon–sun) or an ISO date. Mapping a weekday name to an absolute date
  requires the week's start date; the schema stores only the iso_week string.
  Implementing this correctly is possible but the schema validator already
  rejects days that don't parse, so the incremental value is low.
- Consecutive-week continuity: whether every calendar week is covered is
  a planning decision, not an invariant — gaps are intentional (off-seasons).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from traen.plan.prescriptions.strength import (
    STRENGTH_DEFAULT_REST_SECONDS,
    STRENGTH_REP_SET_WORK_SECONDS,
    STRENGTH_TRANSITION_SECONDS,
    StrengthDurationEstimate,
    estimate_strength_duration,
)
from traen.plan.schema import (
    PlannedSession,
    WeekFile,
)

# ─── Session intensity classification ────────────────────────────────────────

#: The three answers `session_intensity` gives. "hard" is a recovery-cost claim,
#: "quality" a phase-stimulus claim; neither is a claim about zone minutes.
SessionIntensity = Literal["hard", "quality", "easy"]

# ─── HARD workout type sets per sport ────────────────────────────────────────
# Only explicitly high-intensity Literals from the prescription models are
# included, plus `test` (the owner's D4, 2026-10-03): a test is a maximal effort
# whose protocol wants the athlete rested, which is what the spacing protects.
# See docstring above for the rationale.

_HARD_BIKE = frozenset({"threshold", "vo2max", "anaerobic", "sprint", "over_under", "test"})
_HARD_RUN = frozenset({"threshold", "vo2max", "speed", "hills", "test"})
_HARD_SWIM = frozenset({"threshold_css", "vo2_aerobic_power", "sprint_speed", "test"})

_HARD_BY_SPORT: dict[str, frozenset[str]] = {
    "bike": _HARD_BIKE,
    "run": _HARD_RUN,
    "swim": _HARD_SWIM,
    # strength and other have no reliable hard/easy split from workout_type alone
    "strength": frozenset(),
    "other": frozenset(),
}

# ─── QUALITY (deliberate, sub-threshold) workout types per sport ─────────────
# Work the coaching doctrine treats as a real quality stimulus but whose recovery
# cost does not earn the hard-session spacing rules. Issue #227.
#
# Bike sweet spot was the first member, and it is here because the doctrine said so in
# three places (the project's cycling-sessions and block-design skills, deleted on
# 2026-10-29 with the in-app agents; git keeps them at
# `7add7cbe:.claude/skills/<name>/SKILL.md`):
#   - the cycling-sessions session table: "Density-focused threshold work; high TSS
#     yield; moderate-to-high completion risk", ~88-94 % FTP, and a selection rule
#     capping it ("do not exceed 2 per week").
#   - the same skill's zone table put sweet spot in Z4 ("Threshold / Sweet Spot").
#   - block-design and its threshold reference listed a "sweet spot ride" as a
#     threshold-block KEY SESSION archetype.
# It is NOT hard for the same doctrine's reason: sweetspot's entire point is
# "better repeatability and lower recovery cost than true threshold/severe work"
# (the cycling-sessions sweet-spot reference) — the property the 48 h and
# consecutive-day rules exist to protect against.
#
# Run and bike `tempo` joined it with their own citation (WORKLOG D255(a), E-S240): work above
# the first ventilatory threshold delayed autonomic recovery about as much at threshold as in
# intervals, while below it recovery took 5-10 min even after 2 h (Seiler 2007); a tempo run
# (Friel run Z3) and bike tempo (Coggan L3, 0.75-0.90 FTP) sit above a group VT1 (about 0.70 of
# critical power). So both are a real stimulus to count. Quality, not hard: nothing measured makes
# a spacing claim for them, so the spacing rules do not read them. Swim `race_pace` stays out
# (no citation), and the word "tempo" still means different things across sports (bike Z3 sits
# below sweet spot; a "tempo run" is sustained work near threshold).
_QUALITY_BIKE = frozenset({"sweet_spot", "tempo"})
_QUALITY_RUN = frozenset({"tempo"})

_QUALITY_BY_SPORT: dict[str, frozenset[str]] = {
    "bike": _QUALITY_BIKE,
    "run": _QUALITY_RUN,
    "swim": frozenset(),
    "strength": frozenset(),
    "other": frozenset(),
}

# ─── Violation model ──────────────────────────────────────────────────────────

_MODEL_CONFIG = ConfigDict(frozen=True)


class Violation(BaseModel):
    """A single plan invariant violation found during validation."""

    model_config = _MODEL_CONFIG

    code: str = Field(description="Machine-readable violation code, e.g. 'DUPLICATE_ISO_WEEK'")
    severity: Literal["error", "warning"] = Field(
        description="'error' fails the gate; 'warning' is advisory"
    )
    message: str = Field(description="Human-readable description of the violation")
    location: str = Field(
        description=(
            "Where the violation was found, e.g. 'week:2026-W25', "
            "'week:2026-W25/session:Z2 Ride', 'plan:goal_races'"
        )
    )


def _session_duration_minutes(session: PlannedSession) -> float:
    """Planned minutes for a session — tolerant of the now-optional field.

    run/bike/swim/strength carry general_info.estimated_duration_minutes; Other
    carries a flat duration_minutes; a run/bike/swim whose duration has not yet
    been derived may be None. Any absence reads as 0.0 (never crashes).
    """
    gi = getattr(session.prescription, "general_info", None)
    value = (
        getattr(gi, "estimated_duration_minutes", None)
        if gi is not None
        else getattr(session.prescription, "duration_minutes", None)
    )
    return float(value) if value is not None else 0.0


def _session_intensity(session: PlannedSession) -> SessionIntensity:
    """Classify one session as hard / quality / easy from its workout_type."""
    hard_set = _HARD_BY_SPORT.get(session.sport, frozenset())
    quality_set = _QUALITY_BY_SPORT.get(session.sport, frozenset())
    if not hard_set and not quality_set:
        # strength/other: no workout_type intensity signal, and no general_info
        # to read on the Other prescription. Never touch the attribute.
        return "easy"
    workout_type = session.prescription.general_info.workout_type  # type: ignore[union-attr]
    if workout_type in hard_set:
        return "hard"
    if workout_type in quality_set:
        return "quality"
    return "easy"


def _effective_intensity(session: PlannedSession) -> SessionIntensity:
    """The session's EFFECTIVE intensity: the derived ``general_info.effective_intensity``
    (the stricter of the label's and the structure's, session stimulus W1b), else the
    label's word (``_session_intensity``) for a session that carries none."""
    info = getattr(session.prescription, "general_info", None)
    derived = getattr(info, "effective_intensity", None) if info is not None else None
    return derived if derived is not None else _session_intensity(session)


# Public aliases — the audit analytics (traen/analytics/audit/) reuse the same
# definitions so each intensity word means one thing across validate and audit.
HARD_BY_SPORT = _HARD_BY_SPORT
QUALITY_BY_SPORT = _QUALITY_BY_SPORT


def session_intensity(session: PlannedSession) -> SessionIntensity:
    """The LABEL's hard/quality/easy classification for one planned session: what
    its ``workout_type`` claims, and nothing else.

    One classifier, three answers, so a caller has to say which question it is
    asking. See the module docstring's SESSION INTENSITY CLASSIFICATION section
    for what each value licenses — and for what NEITHER of them says, which is
    how much of the week sits above threshold (a zone-minutes question).

    The spacing rules and the counts read ``effective_intensity`` instead, which
    the structure can raise. This one stays the label's word for the readers that
    compare a label: the prescription analysis (the label's side of the stricter
    of the two) and a week's drift, whose older revisions carry no derived field.
    """
    return _session_intensity(session)


def effective_intensity(session: PlannedSession) -> SessionIntensity:
    """The session's EFFECTIVE intensity (session stimulus W1b): the stricter of the
    label's word and the structure's, as ``general_info.effective_intensity`` carries it.

    Every plan write derives that field from the prescription analysis
    (``traen.analytics.prescription``) against the write's one anchor read; the audit
    derives it for a draft. A session that carries none (an ``other`` or strength
    session, or one stored before the field existed) reads the label's word, so the
    structure only ever ADDS to what the label says. A declared bike sweet spot whose
    structure reads sweet spot stays quality (#227).
    """
    return _effective_intensity(session)


def is_hard_session(session: PlannedSession) -> bool:
    """True when this session needs HARD-SESSION SPACING around it.

    The recovery-cost question only: consecutive-day spacing, the >= 48 h rules,
    same-day stacks, the week seam. It is deliberately NOT the answer to "did
    this week train anything" — a sweet-spot ride is real quality with a lower
    recovery cost, so it is `is_quality_session` without being hard (issue #227).
    Reads the EFFECTIVE intensity, so a session labelled easy whose structure is
    hard is spaced as hard (session stimulus W1b; the alignment doc's P1).
    """
    return _effective_intensity(session) == "hard"


def is_quality_session(session: PlannedSession) -> bool:
    """True when this session is a deliberate quality stimulus (hard OR quality).

    The QUALITY-EXPOSURE question: does this week train what its phase is for.
    Broader than `is_hard_session` by exactly the sub-threshold quality types —
    bike sweet spot and tempo, run tempo (``QUALITY_BY_SPORT``, WORKLOG D255(a)). Says
    nothing about above-threshold minutes. Reads the EFFECTIVE intensity, as
    ``is_hard_session`` does.
    """
    return _effective_intensity(session) in ("hard", "quality")


# ─── Check 5: Structured-authoring contract (compound set hidden in prose) ────

# "NxM" rep token, e.g. "6x50", "4 × 100". The literal × (U+00D7) is intentional.
_SET_TOKEN_RE = re.compile(r"\d+\s*[x×]\s*\d+")

# A '+'-part counts as a distance component only if its leading quantity is at
# least this many metres. Filters out stroke-cap noise ("cap +2", "+1") and
# other small non-distance integers that would otherwise corrupt reconciliation.
# 25 m is the smallest real swim sub-distance (one short-course length).
_MIN_COMPONENT_METERS = 25

# Reconciliation needs at least this many distance components. Two components is
# usually a single rep described in two phases ("25 drill + 75 swim",
# "100 paddles + 100 bare-hand"), not several distinct sets — so require >=3.
_MIN_RECONCILE_COMPONENTS = 3


def _component_distances(description: str) -> list[int]:
    """Additive distance components in a '+'-joined prose set, one per '+'-part.

    For each '+'-separated part, read only the LEADING quantity: an "NxM" rep
    token contributes its product (6x50 → 300), a bare leading integer
    contributes itself (100 → 100). Reading only the leading number means
    trailing noise — rest seconds, cue text — is ignored, so "6x50 ... (rest
    20 s)" yields 300, not 300 and 20. Components below _MIN_COMPONENT_METERS
    are dropped so stroke-cap fragments ("baseline + 2") don't count as sets.
    """
    comps: list[int] = []
    for part in description.split("+"):
        part = part.strip()
        m = re.match(r"(\d+)\s*[x×]\s*(\d+)", part)
        if m:
            value = int(m.group(1)) * int(m.group(2))
        else:
            m = re.match(r"(\d+)", part)
            value = int(m.group(1)) if m else None
        if value is not None and value >= _MIN_COMPONENT_METERS:
            comps.append(value)
    return comps


# Prescribed rest in prose, e.g. "rest 20 s", "90s jog recovery". Fixed
# recovery is a structured fact (a recovery child / the `recovery` field),
# never a description cue. "easy" is deliberately NOT a trigger word — it is
# an ordinary pacing adjective ("start easy for 15 min, then build") and this
# gate blocks puts; "90s easy jog" still fires via jog/rest/recovery.
_REST_PROSE_RE = re.compile(
    r"(?:\b(?:rest|recovery|recoveries|jog|walk)\b[^.\n]{0,16}?\b\d+\s*(?:s|sec|secs|seconds|min|mins|minutes)\b)"
    r"|(?:\b\d+\s*(?:s|sec|secs|seconds|min|mins|minutes)\b[^.\n]{0,16}?\b(?:rest|recovery|recoveries|jog|walk)\b)",
    re.IGNORECASE,
)


def interval_pattern(text: str) -> Literal["set", "rest"] | None:
    """Which of the session gate's prose patterns ``text`` matches: an ``NxM`` rep token (``set``)
    or a prescribed rest (``rest``), else None. The plan store warns on an item text that does
    (``INTERVAL_PATTERN``, ``traen.coach.items.checks``): the patterns live here once."""
    if _SET_TOKEN_RE.search(text):
        return "set"
    if _REST_PROSE_RE.search(text):
        return "rest"
    return None


def _is_compound_set_prose(description: str, distance_meters: float | None) -> bool:
    """True if a work segment's description carries prescribed set structure.

    The Structured Authoring Contract: every fixed quantitative fact — rep
    count, per-rep distance/time, prescribed rest, prescribed intensity —
    lives in a structured field, never only in prose. Signals (any fires):

      A. An "NxM" rep token (e.g. "6x50", "6x800m @ 3:20/km") — a rep scheme
         belongs in a `repeat` tree, even a single one: as prose it collapses
         to one opaque row and the exporters cannot emit per-rep steps.
      B. Prescribed rest in prose ("rest 20 s", "90s jog recovery").
      C. Three or more '+'-joined distance components that reconcile (within
         5%) to the segment's own prescribed distance ("6x50 + 100 + 400 +
         100" on a 900 m segment).

    Still NOT flagged: a single rep described in two phases ("25 drill +
    75 swim") and purely qualitative cues — numbers without rep/rest shape.
    A and C alone are :func:`_names_a_set`.
    """
    return _names_a_set(description, distance_meters) or bool(description and _REST_PROSE_RE.search(description))


def _names_a_set(description: str, distance_meters: float | None) -> bool:
    """Signals A and C of :func:`_is_compound_set_prose`: a rep token, or '+'-joined parts that
    reconcile to ``distance_meters``. What a step with no intent, and a session's description,
    are read for: there a timed cue ("15 min easy jog", "walk 1 min") says how long an easy
    step lasts, and is not a prescribed rest."""
    if not description:
        return False
    if _SET_TOKEN_RE.search(description):
        return True
    if distance_meters:
        comps = _component_distances(description)
        if (
            len(comps) >= _MIN_RECONCILE_COMPONENTS
            and abs(sum(comps) - distance_meters) <= 0.05 * distance_meters
        ):
            return True
    return False


def _leaves(steps: list[dict]):
    """Every leaf step under ``steps``, in order: the children of a repeat or a block, never the
    repeat or block itself."""
    for step in steps:
        children = step.get("children")
        if step.get("type") in ("repeat", "block") or children:
            yield from _leaves(children or [])
        else:
            yield step


def _is_work_leaf(step: dict) -> bool:
    """A leaf the gate reads: intent ``work``, or none (read as work, as the plan flattener reads
    it), and not a rest."""
    return step.get("intent") in (None, "work") and step.get("activity") != "rest"


#: The leaves that MAY summarise drills in prose, and so may the session they make up in its own
#: description: a technique, recovery or activation aggregation.
_AGGREGATION_INTENTS = frozenset({"technique", "recovery", "activation"})


def _set_in_prose_leaves(leaves: list[dict]):
    """Yield ``(name, has_intent)`` for each work leaf whose description or ``open_instruction``
    hides a set. A leaf with ``intent: work`` is read for every signal (:func:`_is_compound_set_prose`);
    a leaf with no intent for a set only (:func:`_names_a_set`)."""
    for step in filter(_is_work_leaf, leaves):
        prescription = step.get("prescription") or {}
        has_intent = step.get("intent") == "work"
        reads = _is_compound_set_prose if has_intent else _names_a_set
        texts = (step.get("description"), prescription.get("open_instruction"))
        if any(reads(text or "", prescription.get("distance_meters")) for text in texts):
            yield step.get("name") or "(unnamed segment)", has_intent


#: The refusals' texts: a work step's and the session description's ask for structure; a step with no
#: intent is told so, since its intent is a repair too.
_REAUTHOR = ("instead of structured steps, so it renders as one opaque row. Re-author it as a block/repeat tree — "
             "each set its own step, with rep count, per-rep distance, and rest in structured fields.")
_WORK_SET_IN_PROSE = "work segment '{name}' packs a set into its description or open_instruction " + _REAUTHOR
_SESSION_SET_IN_PROSE = "the session description names a set that no step carries " + _REAUTHOR
_UNTAGGED_SET_IN_PROSE = (
    "step '{name}' has no intent, so it is read as a work step, and its description or open_instruction names a "
    "set. Give it its intent — a warm-up, cool-down, recovery or technique step may summarise drills in prose — "
    "or, if it is work, carry the set in structure: a repeat with the rep count, per-rep distance and rest in "
    "structured fields."
)


def check_structure_in_prose(weeks: list[WeekFile]) -> list[Violation]:
    """Error: set structure smuggled into a work step's prose, or into a session's description
    when no step could carry it.

    The structured-authoring contract requires every fixed quantitative fact
    (rep count, per-rep distance, prescribed rest, prescribed intensity) to live
    in a structured field, never only in prose — that is what lets the front-end
    render exact set-tables and the exporters emit per-rep steps with no
    text-parsing. It is refused (severity "error", blocking every put) in:

    - an ``intent: work`` leaf's ``description`` or ``prescription.open_instruction``:
      a rep scheme ("6x800m @ 3:20/km"), prescribed rest ("90s jog") or a compound
      set (:func:`_is_compound_set_prose`);
    - the same texts of a leaf with no ``intent``, which is read as work, as the plan
      flattener reads it: a rep scheme or a compound set only (:func:`_names_a_set`),
      since an untagged warm-up, jog or walk says its length as "15 min easy jog". Its
      refusal says the step has no intent: giving it one is a repair;
    - the session's own ``description`` when no step could carry the set (the
      structure is empty, or holds only warm-up, cool-down and rest steps): a rep
      scheme only, so "Easy recovery jog, 30 min" stays.

    Each collapses to one opaque row; the repair is a block/repeat tree.

    Exempt: warm-up, cool-down, recovery, technique and activation leaves, and rests.
    Those aggregations MAY summarise drills in prose, and so may the description of a
    session made of them (a technique swim, a recovery jog) — rep precision matters
    where prescribed work is executed by the numbers.
    """
    violations: list[Violation] = []
    for wf in weeks:
        for session in wf.sessions:
            structure = getattr(session.prescription, "session_structure", None)
            if structure is None:
                continue
            leaves = list(_leaves([s.model_dump() for s in structure]))
            found = [
                (_WORK_SET_IN_PROSE.format(name=name) if has_intent else _UNTAGGED_SET_IN_PROSE.format(name=name),
                 f"/segment:{name}")
                for name, has_intent in _set_in_prose_leaves(leaves)
            ]
            holds_a_set = any(_is_work_leaf(leaf) or leaf.get("intent") in _AGGREGATION_INTENTS for leaf in leaves)
            if not holds_a_set and _names_a_set(session.prescription.description, None):
                found.append((_SESSION_SET_IN_PROSE, ""))
            for what, where in found:
                violations.append(
                    Violation(
                        code="STRUCTURE_IN_PROSE",
                        severity="error",
                        message=f"Week '{wf.iso_week}', session '{session.title}': {what} See the Structured "
                                "Authoring Contract.",
                        location=f"week:{wf.iso_week}/session:{session.title}{where}",
                    )
                )
    return violations



# ─── Check 6: Duration resolvability (structure-every-minute) ────────────────


def _unresolved_step_names(steps: list[dict]):
    """Yield the name of each leaf segment whose duration can never be derived:
    an open-mode step (no fixed time), or a distance-mode WORK step with no
    intensity target (its pace, and so its duration, is unpinned).
    """
    for step in steps:
        children = step.get("children")
        if step.get("type") in ("repeat", "block") or children:
            yield from _unresolved_step_names(children or [])
            continue
        presc = step.get("prescription") or {}
        # Only open-mode steps are structurally underivable. A distance step is
        # timed from a usable speed anchor or a swim send-off, which this
        # structural check cannot see: the write names the steps that count 0 min
        # after its anchor read (``put_sessions``' ``untimed_steps``, D178).
        if presc.get("mode") == "open":
            yield step.get("name") or "(unnamed segment)"


def check_duration_unresolved(weeks: list[WeekFile]) -> list[Violation]:
    """Warning: a step whose duration can never be derived from the structure.

    The session total is derived from the structure (structure-every-minute), so
    an open filler step with no fixed time cannot contribute a reliable duration.
    Distance steps are NOT flagged: they derive from the sport's speed reference
    (CSS / threshold pace), with the estimator's default-IF fallback when no
    intensity target is authored.
    """
    violations: list[Violation] = []
    for wf in weeks:
        for session in wf.sessions:
            structure = getattr(session.prescription, "session_structure", None)
            if not structure:
                continue
            steps = [s.model_dump() for s in structure]
            for seg_name in _unresolved_step_names(steps):
                violations.append(
                    Violation(
                        code="DURATION_UNRESOLVED",
                        severity="warning",
                        message=(
                            f"Week '{wf.iso_week}', session '{session.title}': step "
                            f"'{seg_name}' has no derivable duration (an open step with "
                            "no fixed time). The session total is derived from the "
                            "structure — time-bound this step so it counts toward the total."
                        ),
                        location=f"week:{wf.iso_week}/session:{session.title}/segment:{seg_name}",
                    )
                )
    return violations


# ─── Check 7 (retired): Intensity percent sanity ─────────────────────────────
#
# The fraction-typo guard moved INTO the prescription models: every sport's
# IntensityTarget now hard-rejects a percent outside its physiological band
# (bike 20-300, run 20-170, swim 20-150) at load time, with a did-you-mean
# hint for fraction-style values. Since every plan path validates through the
# models, the advisory INTENSITY_PERCENT_SUSPICIOUS check became dead code.


# ─── Check 8: Athlete-facing leakage (codename / internal file ref) ──────────

# These two patterns are kept in LOCKSTEP with the display-side strippers in
# web/src/lib/words.js (`displayTitle` / `athleteNotes`). If you change one,
# check the other so the authoring gate and the runtime safety net agree.
#
# Coach-internal day code at the start of a title, e.g. "D03 AM — Rotation",
# "D01 — Baseline". Anchored on the `D`-day-code convention specifically so
# legitimate title tokens like "VO2 — …" or "Z2 — …" are NOT flagged (the web
# stripper's broader `[A-Z]{0,3}\d{1,3}` would).
_CODENAME_RE = re.compile(r"^D\d{1,3}\s*(?:AM|PM)?\s*[—–-]\s*")

# Trailing internal-file pointer, e.g. "… Full detail: camp/D03-AM-Swim.md".
_INTERNAL_REF_RE = re.compile(r"\s*Full detail:\s*\S+\.md\.?\s*$", re.IGNORECASE)


def _step_descriptions(steps: list[dict]):
    """Yield (segment_name, description) for every step carrying a non-empty
    description, recursing through repeat/block children."""
    for step in steps:
        children = step.get("children")
        if children:
            yield from _step_descriptions(children)
        desc = step.get("description")
        if desc:
            yield step.get("name") or "(unnamed segment)", desc


def check_athlete_facing_leak(weeks: list[WeekFile]) -> list[Violation]:
    """Warning: coach-internal strings that leak onto the athlete-facing dashboard.

    Two independent signals, kept in lockstep with the display-side strippers in
    web/src/lib/words.js so the authoring gate and the runtime safety net agree:

    - TITLE_CODENAME_LEAK: a session `title` beginning with a coach-internal day
      code ("D03 AM — …", "D01 — …").
    - DESCRIPTION_INTERNAL_REF_LEAK: a session-level or step `description` ending
      with a "Full detail: …/*.md" pointer to an internal authoring file.

    Both are athlete-facing quality nits — advisory, not blocking. The fix is to
    move camp/day numbering to `purpose`/notes and drop the file pointer.
    """
    violations: list[Violation] = []
    for wf in weeks:
        for session in wf.sessions:
            if _CODENAME_RE.match(session.title):
                violations.append(
                    Violation(
                        code="TITLE_CODENAME_LEAK",
                        severity="warning",
                        message=(
                            f"Week '{wf.iso_week}': session title '{session.title}' "
                            "begins with a coach-internal day code that leaks onto the "
                            "athlete-facing dashboard. Move camp/day numbering to the "
                            "purpose or notes and give the athlete a clean title."
                        ),
                        location=f"week:{wf.iso_week}/session:{session.title}",
                    )
                )

            session_desc = getattr(session.prescription, "description", None)
            if session_desc and _INTERNAL_REF_RE.search(session_desc):
                violations.append(
                    Violation(
                        code="DESCRIPTION_INTERNAL_REF_LEAK",
                        severity="warning",
                        message=(
                            f"Week '{wf.iso_week}', session '{session.title}': the session "
                            "description ends with an internal file reference "
                            "('Full detail: …/*.md') that leaks to the athlete. "
                            "Drop the pointer."
                        ),
                        location=f"week:{wf.iso_week}/session:{session.title}",
                    )
                )

            structure = getattr(session.prescription, "session_structure", None)
            if structure:
                steps = [s.model_dump() for s in structure]
                for seg_name, desc in _step_descriptions(steps):
                    if _INTERNAL_REF_RE.search(desc):
                        violations.append(
                            Violation(
                                code="DESCRIPTION_INTERNAL_REF_LEAK",
                                severity="warning",
                                message=(
                                    f"Week '{wf.iso_week}', session '{session.title}', "
                                    f"segment '{seg_name}': the description ends with an "
                                    "internal file reference ('Full detail: …/*.md') that "
                                    "leaks to the athlete. Drop the pointer."
                                ),
                                location=(
                                    f"week:{wf.iso_week}/session:{session.title}"
                                    f"/segment:{seg_name}"
                                ),
                            )
                        )
    return violations


def check_test_protocol_markers(weeks: list[WeekFile]) -> list[Violation]:
    """Warn when a protocol marker and workout type disagree.

    This deliberately runs after parsing so legacy stored plans remain readable.
    New writes call :func:`require_test_protocol_markers` as a hard boundary gate.
    """
    violations: list[Violation] = []
    for week in weeks:
        for session in week.sessions:
            info = getattr(session.prescription, "general_info", None)
            if info is None:
                continue
            workout_type = info.workout_type
            protocol_id = getattr(info, "test_protocol_id", None)
            if workout_type == "test" and protocol_id is None:
                message = "test workouts require prescription.general_info.test_protocol_id"
            elif workout_type != "test" and protocol_id is not None:
                message = "test_protocol_id is only valid when workout_type is 'test'"
            else:
                continue
            violations.append(
                Violation(
                    code="TEST_PROTOCOL_MARKER",
                    severity="warning",
                    message=f"Week '{week.iso_week}', session '{session.title}': {message}.",
                    location=f"week:{week.iso_week}/session:{session.title}",
                )
            )
    return violations


# ─── Check 9: Fuelling dose in prose (gap 12) ────────────────────────────────
#
# The Structured Authoring Contract's fuelling case: a QUANTIFIED fuelling rate
# ("~60 g carbs/h", "500-750 ml/h", "800 mg per hour") in any prose field of a
# prescription. Unit-anchored, not word-anchored — the census (gap 12 spec §0.1)
# measured the word-based alternative false-positive on "walk to the bar" and on
# the legal qualitative cue "Fuel and drink from the first hour". A number with a
# mass/volume unit per hour has no other meaning in training prose.
#
# The shape is `check_test_protocol_markers`'s two-surface split, for gap 2's
# recorded reason: the violation PRE-EXISTS in the stored plan (s_baa3861220,
# 2026-W27 — measured 2026-08-12, exactly one), and an error over the stored
# corpus would refuse every unrelated write. Advisory over the corpus; hard gate on the submission.
_FUEL_RATE_PROSE_RE = re.compile(
    r"\d[\d\s.,~–—-]*\s*(?:g|ml|mg)\b[^./\n]{0,16}?(?:/|\bper\s+)\s*(?:h|hr|hour)\b",
    re.IGNORECASE,
)

#: Sports whose prescription models carry the structured `fuelling` field. The
#: hard gate refuses only these — on strength/other a refusal would demand a
#: move with nowhere to move to (no field, by census: 80 of 144 live sessions
#: are strength and every one is under 60 minutes). The advisory still fires
#: there, so a quantified dose in strength prose stays visible.
_FUELLING_FIELD_SPORTS = frozenset({"run", "bike", "swim"})


def _fuelling_prose_hits(session: PlannedSession):
    """Yield (where, excerpt) for every quantified fuelling rate in this
    session's prescription prose: the session description, general_info.purpose,
    and every step description (recursively)."""

    def _excerpt(text: str) -> str:
        m = _FUEL_RATE_PROSE_RE.search(text)
        return m.group(0).strip() if m else text[:40]

    presc = session.prescription
    desc = getattr(presc, "description", None)
    if desc and _FUEL_RATE_PROSE_RE.search(desc):
        yield "description", _excerpt(desc)
    gi = getattr(presc, "general_info", None)
    purpose = getattr(gi, "purpose", None) if gi is not None else None
    if purpose and _FUEL_RATE_PROSE_RE.search(purpose):
        yield "general_info.purpose", _excerpt(purpose)
    structure = getattr(presc, "session_structure", None)
    if structure:
        steps = [s.model_dump() for s in structure]
        for seg_name, step_desc in _step_descriptions(steps):
            if _FUEL_RATE_PROSE_RE.search(step_desc):
                yield f"segment:{seg_name}", _excerpt(step_desc)


def check_fuelling_in_prose(weeks: list[WeekFile]) -> list[Violation]:
    """Advisory (warning): a quantified fuelling dose living in prescription prose.

    Advisory over the whole corpus — including the stored violation — so
    `plan_audit` flags what the pipeline index called "a Structured
    Authoring Contract violation nobody flags", without an error that would
    block every unrelated put while the pre-existing case stands (gap 2's
    validation/audit split). New writes are refused by
    :func:`require_fuelling_structured`, the hard half of the same detector.
    """
    violations: list[Violation] = []
    for wf in weeks:
        for session in wf.sessions:
            for where, excerpt in _fuelling_prose_hits(session):
                fix = (
                    "Move the dose to prescription.fuelling (structured rates) and keep "
                    "the prose qualitative."
                    if session.sport in _FUELLING_FIELD_SPORTS
                    else "No structured fuelling field exists for this sport — drop the "
                    "quantified rate or re-author the session under the sport it fuels."
                )
                violations.append(
                    Violation(
                        code="FUELLING_IN_PROSE",
                        severity="warning",
                        message=(
                            f"Week '{wf.iso_week}', session '{session.title}' ({where}): a "
                            f"quantified fuelling dose lives in prose ('{excerpt}'). Fixed "
                            f"quantitative facts belong in structured fields. {fix}"
                        ),
                        location=f"week:{wf.iso_week}/session:{session.title}/{where}",
                    )
                )
    return violations


def _fuelling_blockers(session: PlannedSession) -> Iterator[tuple[str, str]]:
    """(code, refusal body) for a submitted session carrying a quantified
    fuelling dose in prose. Scoped to sports whose models carry the structured
    field — elsewhere a refusal would demand a move with nowhere to move to."""
    if session.sport not in _FUELLING_FIELD_SPORTS:
        return
    hits = list(_fuelling_prose_hits(session))
    if hits:
        where, excerpt = hits[0]
        yield "FUELLING_IN_PROSE", (
            f"session '{session.title}' carries a quantified fuelling dose "
            f"in prose ({where}: '{excerpt}'). FUELLING_IN_PROSE — author the dose in "
            "prescription.fuelling (per-hour rates, ranges allowed) and keep the "
            "prose qualitative ('fuel from the first hour' stays legal)."
        )


def require_fuelling_structured(sessions: list[PlannedSession], *, scope: str) -> None:
    """Reject a submitted run/bike/swim session whose prose carries a quantified
    fuelling dose — the hard half of the FUELLING_IN_PROSE detector.

    Runs on the SUBMITTED sessions only (the `require_test_protocol_markers`
    shape), so the pre-existing stored violation cannot deadlock unrelated
    writes — but re-authoring the violating session means fixing it, which is
    the gate working. Scoped to sports whose models carry the structured field.
    """
    _raise_first(_fuelling_blockers, sessions, scope=scope)


# ─── Check 10: Strength session time realism ─────────────────────────────────
#
# Run/bike/swim totals are DERIVED from the structure at write time; a strength
# session's `estimated_duration_minutes` is whatever the authoring agent typed,
# because a `blocks` tree carries no time axis. Agents typed it low, and
# consistently: they cost the reps and forget that the rest between sets and the
# walk-and-reload between exercises is most of the clock. An hour of planned
# strength that actually takes ninety minutes displaces the session after it,
# and is counted as an hour by every volume and load read downstream
# (`resolve_strength_tss` multiplies the authored minutes) — so an inflated
# number is the same defect pointed the other way: it books a window the session
# does not need and charges the week TSS the athlete never earned.
#
# `estimate_strength_duration` (traen/plan/prescriptions/strength.py) costs the
# tree in work + set-up + rest + transitions; the two halves below spend that
# number against a DELIBERATELY ASYMMETRIC tolerance band.
#
# The asymmetry is not a judgment about which mistake is worse — it corrects for
# a known bias in the estimator itself. Every constant in the cost model is a
# FLOOR (see that module's header), so a real session reads slightly LOW: an
# honest author who budgets for a proper warm-up, a mobility finisher or an
# athlete who chats between sets is legitimately above the estimate and must not
# be refused for it. The over-side tolerance is therefore wide enough to absorb
# the model's own under-reading. On the under side the same floor bias runs the
# other way — falling short of a floor is a real shortfall, with no benefit of
# the doubt to give — so that side is tight.
#
# WHICH TOTAL EACH SIDE IS ARGUED FROM is the other half of the design, and the
# rule is one sentence (issue #261):
#
#   the gate may only refuse on the number whose own guesses argue AGAINST
#   refusing.
#
# The estimate is part declared fact and part this estimator's allowance for
# set-up, transitions and doses that state no timing. On the UNDER side those
# allowances ADD to the accusation, so the under-side refusal is argued from
# `estimate.declared_minutes` alone — the work and rest the tree actually
# states. On the OVER side they SUBTRACT from it ("your blocks do not fill the
# window" is harder to say the more time the model hands you), so the over-side
# refusal is argued from the full `estimate.minutes`. Either way the model's
# uncertainty is spent in the author's favour, and neither refusal is a judgment
# call about a crude estimate — both are arithmetic the author can redo by hand.
#
# The shortfall that lives BETWEEN those two numbers is real and must not vanish:
# it is STRENGTH_DURATION_OPTIMISTIC, a warning that reaches the writer through
# `plan_audit` (a write returns no warnings). It is not a refusal,
# because refusing it is what made agents delete prescribed work rather than
# argue with an estimate they could not answer — the flat minute this model used
# to charge a set of five reps at a declared 1-0-1-0 tempo was six times the
# declared work, and the refusal called that shortfall proven.

#: How far BELOW the estimate an authored duration may sit. Falling short of a
#: floor estimate is a genuine shortfall, so this side is tight: past it the
#: session cannot fit the window it was planned into. ONE number, spent twice —
#: against the declared minimum (where it refuses) and against the full estimate
#: (where it warns) — so a second constant can never drift from the first.
STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES: float = 10.0

#: How far ABOVE the estimate an authored duration may sit. Wide, because the
#: cost model under-reads by construction — this band is the room a warm-up,
#: mobility work and ordinary gym friction need. Past it the number is no longer
#: absorbing the model's bias; it is booking a window the blocks do not fill.
STRENGTH_DURATION_OVER_TOLERANCE_MINUTES: float = 30.0


class _StrengthDurationVerdict(BaseModel):
    """One strength-duration finding, and whether a write may refuse on it."""

    model_config = _MODEL_CONFIG

    code: str
    #: True when the finding is argued from a number the estimator did not
    #: invent, and so may be raised as a hard refusal on a submission.
    blocking: bool
    #: Estimated minus authored minutes. POSITIVE means the author claimed too
    #: little — the structure needs more time than the session says.
    deviation: float
    #: The same subtraction against the DECLARED minimum only.
    declared_deviation: float
    estimate: StrengthDurationEstimate


def _strength_duration_deviation(
    session: PlannedSession,
) -> tuple[float, StrengthDurationEstimate] | None:
    """(estimated minus authored minutes, the estimate) for a strength session.

    POSITIVE means the author claimed too little — the structure needs more time
    than the session says. Negative means the author claimed more time than the
    blocks fill.

    None when the session is not strength, carries no authored duration, or has
    no exercise to cost — a `blocks` tree of pure notes is not a zero-minute
    session, it is a session this check has nothing to say about.
    """
    if session.sport != "strength":
        return None
    general_info = getattr(session.prescription, "general_info", None)
    authored = getattr(general_info, "estimated_duration_minutes", None)
    if authored is None:
        return None
    estimate = estimate_strength_duration(session.prescription)
    if estimate.exercise_count == 0:
        return None
    return round(estimate.minutes - float(authored), 1), estimate


def _strength_duration_verdict(session: PlannedSession) -> _StrengthDurationVerdict | None:
    """The verdict when a strength session's authored duration falls outside the
    tolerance band, else None.

    The single place the band is applied, so the advisory and the refusal can
    never disagree about what counts as wrong — and the single place the
    declared/estimated split decides which findings a write may refuse on.
    """
    found = _strength_duration_deviation(session)
    if found is None:
        return None
    deviation, estimate = found
    authored = estimate.minutes - deviation
    declared_deviation = round(estimate.declared_minutes - authored, 1)

    def _verdict(code: str, *, blocking: bool) -> _StrengthDurationVerdict:
        return _StrengthDurationVerdict(
            code=code,
            blocking=blocking,
            deviation=deviation,
            declared_deviation=declared_deviation,
            estimate=estimate,
        )

    if declared_deviation > STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES:
        # PROVEN: the declared work and the declared rest alone overrun the
        # window. Nothing this estimator invented is carrying the accusation.
        return _verdict("STRENGTH_DURATION_UNDERESTIMATED", blocking=True)
    if deviation > STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES:
        # The shortfall exists only once the estimator's own allowances are
        # added. That is a judgment about gym friction, not arithmetic on the
        # author's numbers, so it is said and not enforced.
        return _verdict("STRENGTH_DURATION_OPTIMISTIC", blocking=False)
    # The over side needs a COSTABLE tree, the under side does not. An exercise
    # with no `dose` is charged the default work seconds, which is a fabrication
    # rather than a reading — the structure never said how long it takes. That
    # floor can only ever understate a shortfall, so it is safe to accuse
    # upward; accusing DOWNWARD off it would refuse an author whose warm-up of
    # undosed mobility items is real work loosely expressed, using a number the
    # tree never gave. Dosing the exercises is what makes the over side
    # answerable — and it is what the Structured Authoring Contract asks for
    # anyway.
    if estimate.undosed_exercise_count:
        return None
    if -deviation > STRENGTH_DURATION_OVER_TOLERANCE_MINUTES:
        return _verdict("STRENGTH_DURATION_OVERESTIMATED", blocking=True)
    return None


def _strength_duration_message(
    session: PlannedSession, verdict: _StrengthDurationVerdict
) -> str:
    """The shared body of the advisory and the refusal: what the structure costs,
    how much of that the structure actually STATES, which way the number is
    wrong, and what to change about it."""
    code, deviation, estimate = verdict.code, verdict.deviation, verdict.estimate
    authored = session.prescription.general_info.estimated_duration_minutes  # type: ignore[union-attr]
    breakdown = (
        f"{estimate.exercise_count} exercises / {estimate.set_count} sets = "
        f"{estimate.work_minutes:.0f} min work + {estimate.setup_minutes:.0f} min set-up + "
        f"{estimate.rest_minutes:.0f} min rest between sets + "
        f"{estimate.transition_minutes:.0f} min moving between exercises "
        f"({STRENGTH_TRANSITION_SECONDS:.0f} s each)."
    )
    # Which part of that total the tree states and which part this estimator
    # guessed. Said on EVERY finding, so no reader has to take the whole number
    # as equally certain.
    certainty = (
        f"Of that, {estimate.declared_minutes:.0f} min is DECLARED by the doses; the other "
        f"{estimate.minutes - estimate.declared_minutes:.0f} min is this estimator's own "
        "allowance for set-up, moving between exercises and the defaults it charges where a "
        "dose states no timing or no rest — nothing the structure states."
    )
    if code == "STRENGTH_DURATION_UNDERESTIMATED":
        body = (
            f"session '{session.title}' claims {authored:.0f} min but its own DECLARED doses "
            f"need about {estimate.declared_minutes:.0f} min of work and prescribed rest — "
            f"{verdict.declared_deviation:.0f} min more than it says, before a single second "
            f"of set-up or moving between exercises. {breakdown} {certainty} Either raise "
            f"general_info.estimated_duration_minutes to ~{estimate.minutes:.0f}, or cut sets, "
            "exercises or rest until the structure fits the time the athlete has."
        )
    elif code == "STRENGTH_DURATION_OPTIMISTIC":
        body = (
            f"session '{session.title}' claims {authored:.0f} min. Its declared doses come to "
            f"{estimate.declared_minutes:.0f} min of work and prescribed rest — inside the "
            f"tolerance on that number — so this is a warning and nothing is refused. Costed "
            f"with ordinary gym friction it reads about {estimate.minutes:.0f} min, "
            f"{deviation:.0f} min more than it says. {breakdown} "
            f"{certainty} Raise general_info.estimated_duration_minutes toward "
            f"~{estimate.minutes:.0f} if the athlete's window can take it; leave it if this "
            "session really does run that tight. Do not cut prescribed work to satisfy this — "
            "an estimate is not a refusal, and the way to argue with it is to declare the "
            "timing it had to guess at."
        )
    else:
        body = (
            f"session '{session.title}' claims {authored:.0f} min but its blocks only fill "
            f"about {estimate.minutes:.0f} min — {-deviation:.0f} min less than it says, past "
            "the room the estimate leaves for a warm-up and ordinary gym friction. "
            f"{breakdown} {certainty} Either lower general_info.estimated_duration_minutes "
            f"toward ~{estimate.minutes:.0f}, or author the work that fills the window — a "
            "warmup block, mobility, a finisher — so the session shows the athlete where the "
            "time goes. An inflated duration books a window the session does not need and "
            "charges the week load it never earned."
        )
    if estimate.undeclared_timing:
        named = ", ".join(dict.fromkeys(estimate.undeclared_timing))
        body += (
            f" Work was charged at the default {STRENGTH_REP_SET_WORK_SECONDS:.0f} s a set where "
            f"the dose declares no timing ({named}) — declare mode: time with dose.seconds, or "
            "dose.reps with a dose.tempo, to be costed on your own prescription instead. Both "
            "are prescriptions the athlete and the Garmin export receive, so declaring one is a "
            "coaching decision, not a way to shrink the number."
        )
    if estimate.undeclared_rest:
        named = ", ".join(dict.fromkeys(estimate.undeclared_rest))
        body += (
            f" Rest was charged at the default {STRENGTH_DEFAULT_REST_SECONDS:.0f} s where none "
            f"is declared ({named}) — author dose.rest_after_item_seconds to be costed on your "
            "own prescription instead."
        )
    return body


def check_strength_duration_realism(weeks: list[WeekFile]) -> list[Violation]:
    """Advisory (warning): a strength session whose authored duration sits
    outside the tolerance band around what its own structure costs — more than
    10 min short of the DECLARED minimum (STRENGTH_DURATION_UNDERESTIMATED),
    more than 10 min short of the full estimate while the declared minimum still
    fits (STRENGTH_DURATION_OPTIMISTIC), or more than 30 min above the full
    estimate (STRENGTH_DURATION_OVERESTIMATED).

    Advisory over the stored corpus because the violation PRE-EXISTS there — the
    underestimate is the reason this check was written — so blocking on it would
    deadlock unrelated writes. New writes are refused on the same band by
    :func:`require_strength_duration_realistic`, the hard half of the same
    arithmetic, run on the submission only — on the two verdicts that are argued
    from a number this estimator did not invent. The third reaches the writer as
    a `plan_audit` warning rather than as a refusal it cannot answer.
    """
    violations: list[Violation] = []
    for wf in weeks:
        for session in wf.sessions:
            verdict = _strength_duration_verdict(session)
            if verdict is None:
                continue
            violations.append(
                Violation(
                    code=verdict.code,
                    severity="warning",
                    message=(
                        f"Week '{wf.iso_week}', "
                        + _strength_duration_message(session, verdict)
                    ),
                    location=f"week:{wf.iso_week}/session:{session.title}",
                )
            )
    return violations


def _strength_duration_blockers(session: PlannedSession) -> Iterator[tuple[str, str]]:
    """(code, refusal body) for a submitted strength session whose authored
    duration falls outside the band — read through `_strength_duration_verdict`,
    the one place the band is applied.

    Only the BLOCKING verdicts. `STRENGTH_DURATION_OPTIMISTIC` is a judgment
    about set-up and transition time this estimator invented, so it is reported
    everywhere and refused nowhere: the findings a write raises are a strict
    subset of the findings a validate reports, never a different reading of the
    same session.
    """
    verdict = _strength_duration_verdict(session)
    if verdict is None or not verdict.blocking:
        return
    yield verdict.code, f"{verdict.code} — " + _strength_duration_message(session, verdict)


def require_strength_duration_realistic(sessions: list[PlannedSession], *, scope: str) -> None:
    """Refuse a submitted strength session whose authored duration falls outside
    the tolerance band — the hard half of the STRENGTH_DURATION_UNDERESTIMATED /
    STRENGTH_DURATION_OVERESTIMATED detector, on the SAME thresholds.

    Runs on the SUBMITTED sessions only (the `require_fuelling_structured`
    shape), so a pre-existing stored deviation cannot deadlock unrelated writes —
    but re-authoring the session means fixing it, which is the gate working.
    """
    _raise_first(_strength_duration_blockers, sessions, scope=scope)


def _test_protocol_blockers(session: PlannedSession) -> Iterator[tuple[str, str]]:
    """(code, refusal body) for a submitted session whose test-protocol marker
    and workout type disagree."""
    info = getattr(session.prescription, "general_info", None)
    if info is None:
        return
    protocol_id = getattr(info, "test_protocol_id", None)
    if info.workout_type == "test" and protocol_id is None:
        yield "TEST_PROTOCOL_MARKER", (
            f"session '{session.title}' is a test workout and requires "
            "prescription.general_info.test_protocol_id"
        )
    elif info.workout_type != "test" and protocol_id is not None:
        yield "TEST_PROTOCOL_MARKER", (
            f"session '{session.title}' has test_protocol_id but workout_type "
            "is not 'test'"
        )


def require_test_protocol_markers(sessions: list[PlannedSession], *, scope: str) -> None:
    """Reject newly submitted sessions whose test protocol marker is inconsistent."""
    _raise_first(_test_protocol_blockers, sessions, scope=scope)


# ─── Check 11: Intensity targets that name nothing (session stimulus W2a) ────
#
# Three structural gates the authoring contract lacked (the doc's W2 item 2): a
# target's `of` anchor must belong to the session's sport (the models' `of`
# Literal is shared by every sport, so a run bout could name `ftp`), a zone name
# must exist in that anchor's zone set (the names `traen.intensity_domains`
# keys, a sub-zone suffix allowed), and an authored RPE must lie on the 1-10
# scale (`traen.rpe`). A fourth, the owner's ruling on the phase-1 review's P1-04
# (2026-10-02): an `offset` ("+5s/100m") is a pace band, so its `of` must be a pace
# anchor (run threshold_pace, swim css); against power or HR it reads as nothing
# (TARGET_OFFSET_NOT_PACE). Each target is one the forecast, the audit and the
# exporters would otherwise read as nothing, or as the wrong sport's anchor.
#
# The fuelling precedent's two surfaces, for its reason: the violations already
# exist in the stored corpus, so `check_intensity_targets` warns over it and
# `require_intensity_targets_valid` refuses them on the submission only.

#: The sports whose sessions carry intensity targets.
_TARGET_SPORTS = frozenset({"run", "bike", "swim"})


def _target_steps(steps: list[dict]) -> Iterator[tuple[str, dict]]:
    """(step name, targets) for every step carrying `targets`, through every child."""
    for step in steps:
        targets = step.get("targets")
        if targets:
            yield step.get("name") or "(unnamed step)", targets
        yield from _target_steps(step.get("children") or [])


def _target_problems(session: PlannedSession) -> Iterator[tuple[str, str]]:
    """(code, what is wrong) for each intensity target of ``session`` that names nothing."""
    from traen.intensity_domains import DOMAIN_TABLE, base_zone_name
    from traen.intensity_resolver import anchor_zone_key
    from traen.rpe import RPE_MAX, RPE_MIN

    if session.sport not in _TARGET_SPORTS:
        return
    structure = getattr(session.prescription, "session_structure", None) or []
    for name, targets in _target_steps([s.model_dump() for s in structure]):
        intensity = targets.get("intensity") or {}
        of = intensity.get("of")
        if of:
            key = anchor_zone_key(of)
            if key[0] != session.sport:
                yield "TARGET_ANCHOR_WRONG_SPORT", (
                    f"step '{name}' targets `of: {of}`, a {key[0]} anchor, in a {session.sport} session"
                )
            if intensity.get("offset") is not None and key[1] != "pace":
                yield "TARGET_OFFSET_NOT_PACE", (
                    f"step '{name}' targets an offset of `{of}`, a {key[1].replace('_', ' ')} anchor; "
                    "an offset is a pace band, so it names a pace anchor (run: threshold_pace; "
                    "swim: css). Power and HR take percent or zone"
                )
            zone = intensity.get("zone")
            if zone is not None and base_zone_name(zone) not in DOMAIN_TABLE[key]:
                yield "TARGET_ZONE_UNKNOWN", (
                    f"step '{name}' targets zone '{zone}', which the {of} zone set does not hold "
                    f"(it holds {', '.join(DOMAIN_TABLE[key])}, each optionally -low/-mid/-high)"
                )
        rpe = targets.get("rpe") or {}
        outside = [v for v in (rpe.get("min"), rpe.get("max")) if v is not None and not RPE_MIN <= v <= RPE_MAX]
        if outside:
            yield "TARGET_RPE_OUT_OF_RANGE", (
                f"step '{name}' targets RPE {', '.join(f'{v:g}' for v in outside)}, outside the "
                f"{RPE_MIN}-{RPE_MAX} scale"
            )


def check_intensity_targets(weeks: list[WeekFile]) -> list[Violation]:
    """Warn on a stored intensity target that names nothing: an anchor of another
    sport, a zone its anchor's zone set does not hold, or an RPE off the 1-10 scale.

    Advisory over the corpus, where these pre-exist; new writes are refused by
    :func:`require_intensity_targets_valid`, the hard half of the same detector.
    """
    violations: list[Violation] = []
    for week in weeks:
        for session in week.sessions:
            for code, problem in _target_problems(session):
                violations.append(
                    Violation(
                        code=code,
                        severity="warning",
                        message=f"Week '{week.iso_week}', session '{session.title}': {problem}.",
                        location=f"week:{week.iso_week}/session:{session.title}",
                    )
                )
    return violations


def _intensity_target_blockers(session: PlannedSession) -> Iterator[tuple[str, str]]:
    """(code, refusal body) for a submitted session with a target that names nothing."""
    for code, problem in _target_problems(session):
        yield code, (
            f"{code} — session '{session.title}': {problem}. A target names its own sport's "
            "anchor (run: lthr_run, threshold_pace; bike: ftp, lthr_bike; swim: css), a zone "
            "that anchor's zone set holds, an offset only on a pace anchor, and an RPE from 1 to 10."
        )


def require_intensity_targets_valid(sessions: list[PlannedSession], *, scope: str) -> None:
    """Refuse a submitted run/bike/swim session with an intensity target that names
    nothing — the hard half of :func:`check_intensity_targets`, on the submission only
    (the `require_fuelling_structured` shape), so a stored violation cannot deadlock
    unrelated writes while re-authoring the session means fixing it."""
    _raise_first(_intensity_target_blockers, sessions, scope=scope)


# ─── The submission-only guards, as data ─────────────────────────────────────
#
# The four gates above are the ONLY checks that run on the submitted sessions
# rather than over the stored corpus. A caller that is not writing — `plan_audit`,
# over stored and drafted sessions — needs those same verdicts as findings it
# can show, all of them at once, rather than as the first exception a write would
# hit. Both forms read ONE enumerator per guard, so the preview and the refusal
# it predicts cannot disagree about what is wrong or what the arithmetic said.

#: Every submission-only guard, in the order a put runs them.
_SUBMISSION_GUARDS = (
    _test_protocol_blockers,
    _fuelling_blockers,
    _strength_duration_blockers,
    _intensity_target_blockers,
)


class SubmissionBlocker(BaseModel):
    """One submission-only refusal, as a finding instead of an exception."""

    model_config = _MODEL_CONFIG

    code: str = Field(description="The refusal's code, e.g. 'STRENGTH_DURATION_UNDERESTIMATED'")
    message: str = Field(
        description="What is wrong, the arithmetic behind it, and the repair — the exact "
        "body the write refusal raises"
    )
    location: str = Field(description="Where, in Violation's grammar: 'week:2026-W37/session:Lower strength'")
    session_id: str | None = Field(
        default=None, description="The session's durable id, when it has one (a draft session may not)"
    )


#: The code a submitted ``general_info.effective_intensity`` is refused under.
AUTHORED_INTENSITY_CODE = "EFFECTIVE_INTENSITY_AUTHORED"


def authored_intensity_message(session_id: str | None, title: str | None) -> str:
    """The refusal body for a submitted session carrying the derived effective intensity
    (session stimulus W1b): one wording for the write's refusal and the draft audit's
    blocker."""
    return (
        f"{AUTHORED_INTENSITY_CODE} — session {session_id or '(new)'} ('{title or '-'}') carries "
        "general_info.effective_intensity, which every write derives from the structure and never "
        "takes from the author. Leave it out."
    )


def authored_intensity_blockers(sessions: list[PlannedSession], *, where: str) -> list[SubmissionBlocker]:
    """The draft audit's preview of that refusal: every DRAFT session that carries the
    derived field. Not a ``_SUBMISSION_GUARDS`` entry, because a stored session carries the
    field by right (the write derived it), so only a draft, where the author wrote it, is
    judged."""
    found: list[SubmissionBlocker] = []
    for session in sessions:
        info = getattr(session.prescription, "general_info", None)
        if getattr(info, "effective_intensity", None) is not None:
            found.append(SubmissionBlocker(
                code=AUTHORED_INTENSITY_CODE,
                message=authored_intensity_message(session.id, session.title),
                location=f"{where}/session:{session.title}",
                session_id=session.id or None,
            ))
    return found


def _raise_first(
    guard: Callable[[PlannedSession], Iterator[tuple[str, str]]],
    sessions: list[PlannedSession],
    *,
    scope: str,
) -> None:
    """Raise on the first finding ``guard`` makes — a write is all-or-nothing,
    so the first refusal is the whole answer."""
    for session in sessions:
        for _code, message in guard(session):
            raise ValueError(f"{scope}: {message}")


def submission_blockers(sessions: list[PlannedSession], *, where: str) -> list[SubmissionBlocker]:
    """Every submission-only refusal these sessions would earn, as data.

    Read-only and pure: it runs the guards' own enumerators, so the codes, the
    tolerance band and the computed numbers are the write's, not a second
    implementation of them. It answers only "what would these sessions be refused
    for" — never whether a write would succeed, which also turns on
    ``check_structure_in_prose``, the base_revision compare-and-write, the past/done
    guard and the duplicate guard.

    ``where`` is the location prefix (``"week:2026-W37"``), matching
    :class:`Violation`'s grammar.
    """
    found: list[SubmissionBlocker] = []
    for session in sessions:
        for guard in _SUBMISSION_GUARDS:
            for code, message in guard(session):
                found.append(
                    SubmissionBlocker(
                        code=code,
                        message=message,
                        location=f"{where}/session:{session.title}",
                        session_id=session.id or None,
                    )
                )
    return found


# ─── Public entry point ───────────────────────────────────────────────────────


#: The checks that read one session at a time: no other session, no week field and no
#: doctrine threshold. ``plan_audit`` runs these over the sessions it audits (the MCP pivot
#: merged ``plan_validate`` into it). A write refuses on ``check_structure_in_prose``'s errors
#: and the four ``require_*`` guards, run on what it writes: ``put_sessions`` on its items, a
#: restore (``plan_revert``, a session's or a whole write's) on what it restores, each the same
#: (plan-store package 5, science pre-review Must 3). The whole-plan run that a restore made
#: until then (``run_all_checks``, with the season row's checks and the doctrine warnings
#: that reached no one, E-S20, E-S22) is gone. Unique ids are not checked here: a draft that
#: names an id twice is refused where it is laid over the plan (``traen.coach.draft``), and
#: the store keys every row by its id.
SESSION_CHECKS: tuple[Callable[[list[WeekFile]], list[Violation]], ...] = (
    check_structure_in_prose,
    check_duration_unresolved,
    check_athlete_facing_leak,
    check_test_protocol_markers,
    check_fuelling_in_prose,
    check_strength_duration_realism,
    check_intensity_targets,
)


def run_session_checks(weeks: list[WeekFile]) -> list[Violation]:
    """The :data:`SESSION_CHECKS` over ``weeks``, in that order."""
    return [violation for check in SESSION_CHECKS for violation in check(weeks)]
