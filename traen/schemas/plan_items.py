"""The plan store's item formats: one Pydantic model per kind (package 2, PR 3).

An item is one stored piece of the planner's thinking or of what the athlete brings to it: a week, a
goal, an entry of the athlete's own schedule or of their profile, a phase, a rule, a fact, a hypothesis, an
episode, a review, an assessment, a note or an ask. A kind leaves by :data:`RETIRED_KINDS`. The tables (``plan_items``,
``plan_item_revisions``) check shape only (a snake_case ``kind`` and ``status``, a ``week_key`` on a week);
what each kind holds is said here, so a kind added later is code (WORKLOG D131).

What this module owns, and what it leaves to the write checks:

- **The format.** Every model is ``extra="forbid"`` and frozen. A field or value outside it, a status
  not in the kind's list, an unreal ISO week, and a cross-field rule no named write check owns (a
  goal's ``official_time_s`` only when done, the fields each type of goal has, an episode's
  ``closed_on`` when resolved, an ask's ``answer`` when answered, a fact's ``superseded_by`` when
  superseded) is a Pydantic ``ValidationError``: the write's ``FORMAT`` refusal. A plan rule that
  states a restriction's own texts is ``FORMAT`` too.
- **What a named refusal owns stays out of the model**, so the refusal carries its own code, and a
  pure helper here finds it for the write: a text over its cap or a present text left blank
  (``TEXT_CAP``, ``REQUIRED_TEXT``: :func:`text_faults`); a text the status or class makes required
  and left out or blank (a restriction's ``protects`` and ``missing_report``, ``REQUIRED_TEXT``; a
  verdict's or a done ongoing goal's ``outcome``, ``VERDICT_NO_EVIDENCE``; an answered ask's ``answer``:
  :func:`missing_texts`; a text both blank and a required verdict text is reported as
  ``VERDICT_NO_EVIDENCE``, the more specific code); a measure off the closed list or a test
  protocol with no review rule (``MEASURE_NOT_ON_LIST``: :func:`measure_faults`, run on the raw
  content BEFORE :func:`parse_item`, which would otherwise answer such a measure with a ``FORMAT``
  error); a phase's Monday and Sunday (``PHASE_WEEKS``); an episode's fact (``EPISODE_NO_FACT``).
- **YAML.** An item's YAML is read with :func:`load_item_yaml`: what ``traen.schemas.yaml_keys``
  refuses at every plan input (a repeated key, an anchor, alias or merge key, a string that cannot
  be stored, a value not of its type) is refused, and
  YAML 1.1's ``on``, ``off``, ``yes`` and ``no``, base-60 numbers (``39:59``) and timestamps stay
  strings (a goal's ``on:`` key, a week's ``role: off``); only ``true`` and ``false`` are booleans.
- **"Not stated".** A required text may hold the exact string :data:`NOT_STATED`. A typed field
  takes it only where the paper test settled it (a rule's ``set_by``, ``sports`` and ``review_on``;
  an ask's ``waits_on``; a hypothesis's ``check_on``; an episode's ``next_check_on``) and where the
  import needs it (a fact's ``said_on``, an episode's ``closed_on``: history without a day, WORKLOG
  D151), so a forced date is never needed (E-S28, E-S106).
- **Readers.** Every typed field carries one or more :class:`Reader` markers, the code that reads
  it; every text carries one :class:`Prose` marker with its cap. The markers sit in the field's
  ``FieldInfo.metadata`` and never reach a JSON schema. The ``typed-field-readers`` harness check
  (``scripts/harness/domain_rules.py``) holds every marker to a reader that exists and names the
  field; it is registered once the last reader lands (the brief, PR 6).

What the write path derives from a format (``is_open``, ``due_on``, ``week_key``) is
``traen.coach.items.write.envelope_for``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from datetime import date
from types import MappingProxyType
from typing import Annotated, Final, Literal, Union, get_args

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from traen.enums import SportName
from traen.plan.dates import week_monday
from traen.schemas.anchor_names import AnchorName
from traen.schemas.yaml_keys import InputLoader

# ── markers ──────────────────────────────────────────────────────────────────
#
# Plain classes, not Pydantic models: an object in ``Annotated`` metadata that carries
# ``__get_pydantic_core_schema__`` (every BaseModel instance does) is applied by Pydantic as a
# schema modifier. These are inert labels, kept in ``FieldInfo.metadata`` and nowhere else.


class Reader:
    """The code that reads a typed field: ``"module:function"`` (a function under ``traen/`` whose
    body names the field) or ``"view:<name>"`` (a counts view on ``readonly_grants.COUNT_VIEWS``)."""

    __slots__ = ("target",)

    def __init__(self, target: str) -> None:
        self.target = target

    def __repr__(self) -> str:
        return f"Reader({self.target!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Reader) and other.target == self.target

    def __hash__(self) -> int:
        return hash(("Reader", self.target))


class Prose:
    """A text field: read by a person or the planner, never by code. ``cap`` is its length cap in
    characters (for a dict of texts, the sum of its values)."""

    __slots__ = ("cap",)

    def __init__(self, cap: int | None = None) -> None:
        self.cap = cap

    def __repr__(self) -> str:
        return f"Prose(cap={self.cap!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Prose) and other.cap == self.cap

    def __hash__(self) -> int:
        return hash(("Prose", self.cap))


# The readers, by module. Each lands in the PR that builds it: the write (``envelope_for`` now,
# the rest in PR 5), the checks, the frozen guard, the brief (PR 6) and the measure printers (PR 4).
_WRITE = "traen.coach.items.write"
_CHECKS = "traen.coach.items.checks"
_FROZEN = "traen.coach.items.frozen"
_BRIEF = "traen.coach.items.brief"
_MEASURES = "traen.analytics.plan_measures"
_READS = "traen.plan.items_read"
_MY_WEEK = "traen.plan.my_week"


def _w(function: str) -> Reader:
    return Reader(f"{_WRITE}:{function}")


def _c(function: str) -> Reader:
    return Reader(f"{_CHECKS}:{function}")


def _b(function: str) -> Reader:
    return Reader(f"{_BRIEF}:{function}")


def _wm(function: str) -> Reader:
    return Reader(f"traen.analytics.weight_measures:{function}")


def _m(function: str) -> Reader:
    return Reader(f"{_MEASURES}:{function}")


def _gm(function: str) -> Reader:
    return Reader(f"traen.analytics.goal_measures:{function}")


def _d(function: str) -> Reader:
    """A reader in the session write's answer, its dose (``traen.coach.dose``)."""
    return Reader(f"traen.coach.dose:{function}")


def _k(function: str) -> Reader:
    """A reader in the brief's training block (``traen.coach.block``)."""
    return Reader(f"traen.coach.block:{function}")


def _r(function: str) -> Reader:
    """A reader in the item store's reads (``traen.plan.items_read``)."""
    return Reader(f"{_READS}:{function}")


def _s(function: str) -> Reader:
    """A reader in the rules of the athlete's own week (``traen.plan.my_week``)."""
    return Reader(f"{_MY_WEEK}:{function}")


# ── shared vocabulary ────────────────────────────────────────────────────────

#: The one spelling of "not stated", for a required text and for the typed fields that admit it.
NOT_STATED: Final = "not stated"

#: An item's durable id: ``i_`` and twelve lowercase alphanumerics (``ck_plan_item_id``). Minted by
#: the write; absent on a create.
ITEM_ID_PATTERN: Final = "^i_[a-z0-9]{12}$"
#: The shape every ``kind`` and ``status`` must have (``ck_plan_item_kind``, ``ck_plan_item_status``).
SHAPE_PATTERN: Final = "^[a-z_]{2,24}$"

ItemRef = Annotated[str, StringConstraints(pattern=ITEM_ID_PATTERN)]
#: A planned session's id, the shape of ``plan_vocabulary.is_session_id``.
SessionRef = Annotated[str, StringConstraints(pattern=r"^s_[a-z0-9]{10}$")]
#: A check-in question's id (``q_`` and hex, minted by ``traen.interactions.store``).
QuestionRef = Annotated[str, StringConstraints(pattern=r"^q_[0-9a-f]{6,32}$")]

_ITEM_ID = re.compile(ITEM_ID_PATTERN)


def is_item_id(value: object) -> bool:
    """Whether ``value`` is an item's id (:data:`ITEM_ID_PATTERN`). The whole string must match: ``re.match``
    with the ``$`` anchor alone would also pass an id with a trailing newline (``plan_vocabulary.is_session_id``)."""
    return isinstance(value, str) and _ITEM_ID.fullmatch(value) is not None


# The bounds (security M1 to M3, WORKLOG D156): far past real use, near enough that no value makes a
# reader overflow, the stamp's work under the item lock run on, or a read grow without end.
#: The days an item may name, and an ISO week's years.
DAY_FIRST: Final = date(1900, 1, 1)
DAY_LAST: Final = date(2200, 12, 31)
#: A phase's days, both ends counted: two years (a review of it prints every week under the lock).
PHASE_MAX_DAYS: Final = 732
#: A goal's target time and its official time: 30 days, past the longest stage race.
OFFICIAL_TIME_MAX_S: Final = 30 * 86_400
WEEK_HOURS_MAX: Final = 168
#: An id or an activity key as a caller sends it.
ID_MAX_CHARS: Final = 80
#: A battery takes three trials.
ACTIVITY_KEYS_MAX: Final = 8
SPORTS_MAX: Final = 5
#: Paper test 1 held 22 facts and 14 hypotheses in all.
REVIEW_FACTS_MAX: Final = 50
ASK_HYPOTHESES_MAX: Final = 30
#: The capabilities a coach develops for one goal.
SUPPORTS_MAX: Final = 6


def _real_iso_week(value: str) -> str:
    year, week = int(value[:4]), int(value[6:])
    if not DAY_FIRST.year <= year <= DAY_LAST.year:
        raise ValueError(f"a week lies in {DAY_FIRST.year} to {DAY_LAST.year}")
    try:
        week_monday(value)
    except ValueError:
        raise ValueError(f"{value} is not an ISO week: week {week} does not exist in {year}") from None
    return value


#: An ISO week, ``YYYY-Www``, that exists: W01 to W52, or W53 in a year that has one.
IsoWeek = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-W[0-9]{2}$"), AfterValidator(_real_iso_week)]



_ISO_DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _a_day_as_written(value: object) -> object:
    # Pydantic's lax date takes a number, or a string of digits, as a Unix timestamp; an item's day is
    # only ever a date or the text YYYY-MM-DD.
    if isinstance(value, date) or (isinstance(value, str) and _ISO_DAY.fullmatch(value)):
        return value
    raise ValueError("a day is written YYYY-MM-DD")


def _a_day_in_range(value: date) -> date:
    if not DAY_FIRST <= value <= DAY_LAST:
        raise ValueError(f"a day lies in {DAY_FIRST} to {DAY_LAST}")
    return value


#: A calendar day: a date or the text ``YYYY-MM-DD``, in ``DAY_FIRST`` to ``DAY_LAST``; never a number
#: or a digit string.
Day = Annotated[date, BeforeValidator(_a_day_as_written), AfterValidator(_a_day_in_range)]


def _an_id_as_text(value: object) -> object:
    # A Garmin activity id is all digits, so YAML (and JSON) hand it over as an integer.
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


#: An activity's ``provider_activity_id`` (Garmin's digits, a self-report's ``man_…``): no space and
#: no line break, since the brief prints it. An integer id is read as its digits.
Key = Annotated[
    str, BeforeValidator(_an_id_as_text),
    StringConstraints(min_length=1, max_length=ID_MAX_CHARS, pattern=r"^[A-Za-z0-9_.:-]+$"),
]

#: The caps most texts share, which a screen that writes one holds its box to (``traen.schemas.goal_edits``).
TEXT_MAX_CHARS: Final = 600
TITLE_MAX_CHARS: Final = 120

Text600 = Annotated[str, Prose(TEXT_MAX_CHARS)]
Title = Annotated[str, Prose(TITLE_MAX_CHARS)]
OptionalText600 = Annotated[str | None, Prose(TEXT_MAX_CHARS)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ── measures (the closed list; their printers: traen.analytics.plan_measures) ─

#: The protocols a test review exists for (``test_review``): the multi-trial ones are batteries.
ReviewedProtocol = Literal["ftp_20min", "threshold_pace_30min", "css_400_200", "cp_multi_trial", "cs_multi_trial"]
BATTERY_PROTOCOLS: Final = frozenset({"cp_multi_trial", "cs_multi_trial"})
#: The duration curve's labels (``traen.analytics.duration_curve``): bike durations, run distances.
BikeEffort = Literal["5s", "30s", "1min", "3min", "5min", "12min", "20min", "60min"]
RunEffort = Literal["400m", "800m", "1km", "1mile", "3km", "5km", "10km"]


class ThresholdMeasure(_Model):
    # The anchor's published name (``lthr_bike``, as ``thresholds`` says it), never the pipeline's
    # ``AnchorId``: one anchor vocabulary in every tool's input and output.
    measure: Annotated[Literal["threshold"], _m("stamp")]
    anchor: Annotated[AnchorName, _wm("print_threshold")]


class ReviewedTestMeasure(_Model):
    measure: Annotated[Literal["test_result"], _m("stamp")]
    protocol: Annotated[ReviewedProtocol, _m("print_test_result")]
    activity_key: Annotated[Key | None, _m("print_test_result")] = None
    activity_keys: Annotated[
        Annotated[list[Key], Field(max_length=ACTIVITY_KEYS_MAX)] | None, _m("print_test_result")
    ] = None

    @model_validator(mode="after")
    def _one_activity_or_a_battery(self) -> ReviewedTestMeasure:
        if self.protocol in BATTERY_PROTOCOLS:
            if not self.activity_keys or self.activity_key is not None:
                raise ValueError(f"{self.protocol} is a battery: name activity_keys, one per trial, not activity_key")
        elif self.activity_key is None or self.activity_keys is not None:
            raise ValueError(f"{self.protocol} is one activity: name activity_key, not activity_keys")
        return self


class LoadModelMeasure(_Model):
    measure: Annotated[Literal["load_model"], _m("stamp")]


class WeekVolumeMeasure(_Model):
    measure: Annotated[Literal["week_volume"], _m("stamp")]
    iso_week: Annotated[IsoWeek, _m("print_week_volume")]
    sport: Annotated[SportName | Literal["all"], _m("print_week_volume")]


class DoneOfPlannedMeasure(_Model):
    measure: Annotated[Literal["done_of_planned"], _m("stamp")]
    iso_week: Annotated[IsoWeek, _m("print_done_of_planned")]


class SessionRpeMeasure(_Model):
    measure: Annotated[Literal["session_rpe"], _m("stamp")]
    session: Annotated[SessionRef | None, _m("print_session_rpe"), _c("refs_exist")] = None
    activity_key: Annotated[Key | None, _m("print_session_rpe")] = None

    @model_validator(mode="after")
    def _one_of(self) -> SessionRpeMeasure:
        if (self.session is None) == (self.activity_key is None):
            raise ValueError("name exactly one of session or activity_key")
        return self


class EfficiencyFactorMeasure(_Model):
    measure: Annotated[Literal["efficiency_factor"], _m("stamp")]
    sport: Annotated[Literal["bike", "run"], _m("print_efficiency_factor")]
    iso_week: Annotated[IsoWeek, _m("print_efficiency_factor")]


class Hrv7dMeasure(_Model):
    measure: Annotated[Literal["hrv_7d"], _m("stamp")]


class RestingHrMeasure(_Model):
    measure: Annotated[Literal["resting_hr"], _m("stamp")]


class CheckinAnswersMeasure(_Model):
    measure: Annotated[Literal["checkin_answers"], _m("stamp")]
    question: Annotated[QuestionRef, _m("print_checkin_answers")]
    span_days: Annotated[int, Field(ge=1, le=90), _m("print_checkin_answers")]


class RaceTimeMeasure(_Model):
    measure: Annotated[Literal["race_time"], _m("stamp")]
    goal: Annotated[ItemRef | None, _m("print_race_time"), _c("refs_exist")] = None
    activity_key: Annotated[Key | None, _m("print_race_time")] = None

    @model_validator(mode="after")
    def _one_of(self) -> RaceTimeMeasure:
        if (self.goal is None) == (self.activity_key is None):
            raise ValueError("name exactly one of goal or activity_key")
        return self


class BestEffortMeasure(_Model):
    measure: Annotated[Literal["best_effort"], _m("stamp")]
    sport: Annotated[Literal["bike", "run"], _m("print_best_effort")]
    effort: Annotated[BikeEffort | RunEffort, _m("print_best_effort")]

    @model_validator(mode="after")
    def _effort_of_its_sport(self) -> BestEffortMeasure:
        allowed = get_args(BikeEffort) if self.sport == "bike" else get_args(RunEffort)
        if self.effort not in allowed:
            raise ValueError(f"{self.effort} is not a {self.sport} effort; one of {', '.join(allowed)}")
        return self


class LongestSessionMeasure(_Model):
    measure: Annotated[Literal["longest_session"], _m("stamp")]
    sport: Annotated[SportName, _m("print_longest_session")]


class BodyWeightMeasure(_Model):
    measure: Annotated[Literal["body_weight"], _m("stamp")]


class WPerKgMeasure(_Model):
    measure: Annotated[Literal["w_per_kg"], _m("stamp")]
    anchor: Annotated[Literal["ftp", "critical_power"], _wm("print_w_per_kg")]


#: What a regular week is counted in: days with a session, or the sessions themselves (E-S326).
SessionCount = Literal["day", "session"]
#: The whole weeks one reading looks back over: fewer than four say little of a routine, and half a year is past
#: any review of one.
WEEKLY_SESSIONS_WEEKS: Final = (4, 26)


class WeeklySessionsMeasure(_Model):
    """Whether each whole week held at least ``at_least`` days with a session (or sessions, ``per: session``)."""

    measure: Annotated[Literal["weekly_sessions"], _m("stamp")]
    sport: Annotated[SportName | Literal["all"], _gm("print_weekly_sessions")]
    at_least: Annotated[int, Field(ge=1, le=14, strict=True), _gm("print_weekly_sessions")]
    per: Annotated[SessionCount, _gm("print_weekly_sessions")] = "day"
    weeks: Annotated[
        int, Field(ge=WEEKLY_SESSIONS_WEEKS[0], le=WEEKLY_SESSIONS_WEEKS[1], strict=True),
        _gm("print_weekly_sessions"),
    ] = 8

    @model_validator(mode="after")
    def _days_of_one_week(self) -> WeeklySessionsMeasure:
        if self.per == "day" and self.at_least > 7:
            raise ValueError("a week has 7 days: at_least above 7 counts sessions (per: session)")
        return self


class ExerciseBestMeasure(_Model):
    """The best logged sets of one exercise, named by its ``program_exercise_id`` or its name."""

    measure: Annotated[Literal["exercise_best"], _m("stamp")]
    exercise: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\r\n]+$"),
        _gm("print_exercise_best"),
    ]


#: Every measure variant, keyed by its ``measure`` name: the closed list.
MEASURE_FORMATS: Mapping[str, type[_Model]] = MappingProxyType({
    get_args(model.model_fields["measure"].annotation)[0]: model
    for model in (
        ThresholdMeasure, ReviewedTestMeasure, LoadModelMeasure, WeekVolumeMeasure, DoneOfPlannedMeasure,
        SessionRpeMeasure, EfficiencyFactorMeasure, Hrv7dMeasure, RestingHrMeasure, CheckinAnswersMeasure,
        RaceTimeMeasure, BestEffortMeasure, LongestSessionMeasure, BodyWeightMeasure, WPerKgMeasure,
        WeeklySessionsMeasure, ExerciseBestMeasure,
    )
})
MEASURE_NAMES: Final = tuple(MEASURE_FORMATS)
MeasureRef = Annotated[Union[tuple(MEASURE_FORMATS.values())], Field(discriminator="measure")]  # noqa: UP007

_EXCLUDED = "excluded by design"
#: Names refused at the write with ``MEASURE_NOT_ON_LIST`` and a message saying they are excluded by
#: design. ``overnight_hrv`` departs from the design's list (science should 5, E-S84).
EXCLUDED_MEASURES: Mapping[str, str] = MappingProxyType({
    **{name: _EXCLUDED for name in (
        "acwr", "ramp_rate", "monotony", "strain", "rpe_delta", "lt1_proxy", "sleep_score", "stress_score",
        "body_battery", "endurance_score", "vo2max", "training_effect", "hrv_7day_avg",
    )},
    "overnight_hrv": f"{_EXCLUDED}: single nights track adaptation worse than a weekly mean; name hrv_7d",
})
#: A test protocol with no review rule (``ftp_ramp``, ``lt1_power_talk``, any other).
NO_REVIEW_RULE: Final = "no review rule; name the anchor under threshold"

Measures = Annotated[list[MeasureRef], Field(max_length=8)]


# ── nested models ────────────────────────────────────────────────────────────


class HoursRange(_Model):
    min: Annotated[float, Field(ge=0, allow_inf_nan=False), _k("block_rows"), _d("week_line")]
    max: Annotated[float, Field(le=WEEK_HOURS_MAX, allow_inf_nan=False), _k("block_rows"), _d("week_line")]

    @model_validator(mode="after")
    def _ordered(self) -> HoursRange:
        if self.max < self.min:
            raise ValueError(f"max ({self.max}) is below min ({self.min})")
        return self


class FactWindow(_Model):
    starts_on: Annotated[Day, _b("weeks_now_and_next")]
    ends_on: Annotated[Day | None, _b("weeks_now_and_next"), _b("_expired")] = None
    sports_closed: Annotated[list[SportName], Field(max_length=SPORTS_MAX), _b("weeks_now_and_next")]

    @model_validator(mode="after")
    def _ordered(self) -> FactWindow:
        if self.ends_on is not None and self.ends_on < self.starts_on:
            raise ValueError(f"ends_on ({self.ends_on}) is before starts_on ({self.starts_on})")
        return self


# The profile values a fact may declare (``FactFormat.declares``, :data:`Declares` below), dated by the
# fact's ``said_on`` (plan-store package 5, WORKLOG D167). The day of birth and the height are the
# Profile's own; a weight, a resting HR or an HRV stands there only while nothing newer is measured;
# the descriptor is Memory's. A maximum heart rate is not one: it is a threshold anchor, declared through the
# pipeline (E-S126, E-S127). Each declared number's bounds below are its plausible ones (science
# pre-review of package 5, Should 2).

#: The longest descriptor a fact may declare.
DESCRIPTOR_MAX_CHARS: Final = 80


def _born_after_1900(value: date) -> date:
    # Before today is the write's check (``checks.born_before_today``): a format never reads the clock.
    if not value > DAY_FIRST:
        raise ValueError(f"born_on lies after {DAY_FIRST}")
    return value


#: A day of birth, a height and a body weight, each within what a person's can be.
BornOn = Annotated[Day, AfterValidator(_born_after_1900)]
HeightCm = Annotated[float, Field(ge=100, le=250, allow_inf_nan=False)]
WeightKg = Annotated[float, Field(ge=25, le=250, allow_inf_nan=False)]


def _p(function: str) -> Reader:
    return Reader(f"traen.pages.dashboard.profile:{function}")


class _Declares(_Model):
    """One declared value; ``name`` is the discriminator, ``value`` typed by it."""


class DeclaresDescriptor(_Declares):
    name: Annotated[Literal["descriptor"], Reader("traen.app.memory:declared_text")]
    value: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=DESCRIPTOR_MAX_CHARS),
        Reader("traen.app.memory:declared_text"),
    ]


class DeclaresBornOn(_Declares):
    name: Annotated[Literal["born_on"], _p("you_line"), _c("born_before_today")]
    value: Annotated[BornOn, _p("you_line"), _c("born_before_today")]


class DeclaresHeight(_Declares):
    name: Annotated[Literal["height_cm"], _p("you_line")]
    value: Annotated[HeightCm, _p("you_line")]


class DeclaresWeight(_Declares):
    name: Annotated[Literal["weight_kg"], _p("body_rows"), _wm("declared_weight")]
    value: Annotated[WeightKg, _p("body_rows"), _wm("declared_weight")]


class DeclaresRestingHr(_Declares):
    name: Annotated[Literal["resting_hr"], _p("body_rows")]
    #: Whole beats per minute, above 30 and below 120.
    value: Annotated[int, Field(gt=30, lt=120, strict=True), _p("body_rows")]


class DeclaresHrv(_Declares):
    name: Annotated[Literal["hrv_ms"], _p("body_rows")]
    value: Annotated[float, Field(ge=1, le=300, allow_inf_nan=False), _p("body_rows")]


_DECLARES = (DeclaresDescriptor, DeclaresBornOn, DeclaresHeight, DeclaresWeight, DeclaresRestingHr, DeclaresHrv)
#: The names a fact may declare, in the formats' order.
DECLARED_NAMES: Final = tuple(get_args(model.model_fields["name"].annotation)[0] for model in _DECLARES)
#: A fact's declared profile value: ``{name, value}``, the value's type set by the name.
Declares = Annotated[Union[_DECLARES], Field(discriminator="name")]  # noqa: UP007


#: Why a session went otherwise than planned. ``fatigue`` means the athlete reported not recovered
#: (science should 2, E-S79).
DeviationCause = Literal["illness", "injury", "fatigue", "life", "choice", "plan_changed"]


class Deviation(_Model):
    session: Annotated[SessionRef | None, _c("refs_exist")] = None
    cause: Annotated[DeviationCause, _b("index"), _d("deviations_line")]
    note: Annotated[str, Prose(300)]


class Lesson(_Model):
    text: Annotated[str, Prose(300)]
    changed: Annotated[ItemRef, _c("refs_exist")]


# ── the kinds ────────────────────────────────────────────────────────────────


class ItemFormat(_Model):
    """The envelope every kind carries. ``kind`` and ``status`` are each kind's own literals."""

    id: Annotated[ItemRef | None, _w("put_items")] = None
    #: True marks an item recorded afterwards, as history (``frozen.after_the_fact_refusal`` says
    #: which may): it carries no measure stamp, never reopens, and the brief says so.
    after_the_fact: Annotated[bool, _m("stamp"), Reader(f"{_FROZEN}:refusal")] = False


#: The roles are traen's own words; the band that describes ``hold`` has no source (E-S114).
WeekRole = Literal["step", "hold", "unload", "taper", "off"]


class WeekFormat(ItemFormat):
    """One ISO week's role, its hours and its intent. One week item per ISO week."""

    kind: Annotated[Literal["week"], _w("envelope_for")]
    status: Annotated[Literal["set", "withdrawn"], _w("envelope_for")]
    week: Annotated[IsoWeek, _w("envelope_for"), _b("weeks_now_and_next"), _b("drift_gaps"), _b("_expired")]
    role: Annotated[WeekRole, _k("block_rows"), Reader("view:plan_week_roles"), _d("week_line")]
    hours: Annotated[HoursRange | None, _k("block_rows"), _d("week_line")] = None
    intent: Text600


#: How a goal's success is judged. ``event``: a day it is raced or tested on. The rest are ongoing, with no such day:
#: ``performance``, a level reached; ``skill``, something the athlete can do; ``habit``, something they keep doing;
#: ``maintenance``, something they keep having.
GoalType = Literal["event", "performance", "skill", "habit", "maintenance"]
#: What only an event states, and what only an ongoing goal does.
EVENT_FIELDS: Final = ("priority", "target_time_s", "activity_key", "official_time_s", "course")
ONGOING_FIELDS: Final = ("review_on", "outcome", "rests_on")
#: What of a goal is the athlete's own, beside whether it still stands. They change it on their Profile
#: (``traen.coach.items.goal_edit``); a coach changes it only to record what they said. The rest is the coach's.
GOAL_OWN_FIELDS: Final = ("title", "on", "priority", "target", "target_time_s")
#: An ongoing goal has no start line, so it is never one of these.
EVENT_STATUSES: Final = frozenset({"did_not_finish", "did_not_start"})


class Support(_Model):
    """A capability the coach develops for a goal, and why it would serve it: the coach's choice, never the
    athlete's goal."""

    capability: Annotated[str, Prose(120)]
    why: Annotated[str, Prose(300)]


RaceSeconds = Annotated[int, Field(gt=0, le=OFFICIAL_TIME_MAX_S, strict=True)]


class GoalFormat(ItemFormat):
    """What the athlete wants, in their own terms (:data:`GOAL_OWN_FIELDS`). An ``event`` lies on a day (``on``) with
    a ``priority``, and may have a ``target_time_s``. An ongoing goal has none of them: its coach looks at it on
    ``review_on``, and ``on`` is the day it was reached, stated once it is done. Its ``measures`` are its basis: what
    the brief prints then and now."""

    kind: Annotated[Literal["goal"], _w("envelope_for")]
    status: Annotated[
        Literal["planned", "done", "did_not_finish", "did_not_start", "dropped", "withdrawn"], _w("envelope_for")
    ]
    #: A goal stored before the types is an event.
    goal_type: Annotated[GoalType, _b("goals"), _d("goal_line"), _c("goal_fact")] = "event"
    title: Title
    on: Annotated[Day | None, _w("envelope_for"), _b("goals"), _b("drift_gaps"), _d("goal_line"),
                  _k("block_rows")] = None
    priority: Annotated[Literal["A", "B", "C"] | None, _b("goals"), _d("goal_line"), _k("_goal_cell")] = None
    #: The time the athlete aims at. Their own number: nothing here says whether it is within reach.
    target_time_s: Annotated[RaceSeconds | None, _b("goals")] = None
    #: The day the coach next judges how an ongoing goal is going; it moves on at each review.
    review_on: Annotated[Day | None, _w("envelope_for"), _b("goals")] = None
    #: The race's ``RawActivity.provider_activity_id``.
    activity_key: Annotated[Key | None, _m("print_race_time")] = None
    official_time_s: Annotated[RaceSeconds | None, _m("print_race_time")] = None
    measures: Annotated[Measures, _m("stamp"), _b("goals")] = []
    target: Text600
    supports: Annotated[list[Support], Field(max_length=SUPPORTS_MAX), _b("goals")] = []
    role: Text600
    course: OptionalText600 = None
    sources: OptionalText600 = None
    #: What showed that an ongoing goal is done.
    outcome: OptionalText600 = None
    #: The fact that holds the athlete's own word for it.
    rests_on: Annotated[ItemRef | None, _c("goal_fact"), _c("refs_exist")] = None

    @property
    def ongoing(self) -> bool:
        return self.goal_type != "event"

    @model_validator(mode="after")
    def _official_time_when_done(self) -> GoalFormat:
        # A withdrawn goal keeps what it stated: an undo withdraws a done goal it created whole.
        if self.official_time_s is not None and self.status not in ("done", "withdrawn"):
            raise ValueError(f"official_time_s is stated only on a goal that is done, not {self.status}")
        return self

    @model_validator(mode="after")
    def _fields_of_its_type(self) -> GoalFormat:
        other = EVENT_FIELDS if self.ongoing else ONGOING_FIELDS
        stated = [name for name in other if getattr(self, name) is not None]
        if not self.ongoing:
            if stated:
                raise ValueError(f"{', '.join(stated)} belong to an ongoing goal (goal_type performance, skill, habit "
                                 "or maintenance), not to an event")
            missing = [name for name in ("on", "priority") if getattr(self, name) is None]
            if missing:
                raise ValueError(f"an event states its {' and '.join(missing)}; a goal with no such day is ongoing: "
                                 "give it a goal_type (performance, skill, habit, maintenance) and review_on")
            return self
        if stated:
            raise ValueError(f"{', '.join(stated)} belong to an event; a {self.goal_type} goal has none")
        if self.status in EVENT_STATUSES:
            raise ValueError(f"{self.status} belongs to an event; a {self.goal_type} goal is done or dropped")
        if self.status == "planned" and self.review_on is None:
            raise ValueError(f"a planned {self.goal_type} goal states review_on, the day its coach next judges it")
        if self.status == "planned" and self.on is not None:
            raise ValueError(f"on is the day a {self.goal_type} goal was reached, stated once it is done; while it is "
                             "planned its day is review_on")
        if self.status == "done" and self.on is None:
            raise ValueError(f"a {self.goal_type} goal that is done states on, the day it was reached or last held")
        return self


#: What a schedule entry holds of the athlete's own week: ``time``, the most each weekday holds; ``fixed``, a session
#: tied to a weekday, such as a club night; ``dates``, a trip, a closure or any other stretch of days.
ScheduleType = Literal["time", "fixed", "dates"]
#: A weekday, as a stored session's day spells it (``traen.plan.dates.WEEKDAY_CODES``).
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
#: Whole minutes of one day; 0 is a day with no time.
DayMinutes = Annotated[int, Field(ge=0, le=24 * 60, strict=True)]
#: What a stretch of days says of its time where each weekday's usual time holds.
USUAL_TIME: Final = "usual"
#: The cap of the note on an entry that is the athlete's own, a schedule's or a profile's.
OWN_NOTE_MAX_CHARS: Final = 300
#: The cap of the words that stand in for a stretch's days.
SCHEDULE_WHEN_MAX_CHARS: Final = 120
#: What each type of schedule entry states beside its status, and which of it an entry never leaves out.
SCHEDULE_FIELDS: Final[Mapping[ScheduleType, tuple[tuple[str, ...], tuple[str, ...]]]] = MappingProxyType({
    "time": (("day_minutes", "note"), ("day_minutes",)),
    "fixed": (("title", "weekday", "sport", "minutes", "coached", "note"), ("title", "weekday", "sport", "minutes")),
    "dates": (("title", "starts_on", "ends_on", "when", "sports_closed", "minutes", "note"), ("title",)),
})
#: Every field of a schedule entry, of whatever type, beside its status: all of it is the athlete's.
SCHEDULE_OWN_FIELDS: Final = tuple(dict.fromkeys(name for own, _ in SCHEDULE_FIELDS.values() for name in own))


class ScheduleFormat(ItemFormat):
    """What the athlete can do when: their time each day (``time``), a session tied to a weekday (``fixed``) or a
    stretch of days (``dates``). All of it is theirs: they edit it on their Profile
    (``traen.coach.items.schedule_edit``), and a coach changes it only to record what they said. What it means for a
    day is ``traen.plan.my_week``'s alone."""

    kind: Annotated[Literal["schedule"], _w("envelope_for")]
    status: Annotated[Literal["standing", "ended", "withdrawn"], _w("envelope_for")]
    schedule_type: Annotated[ScheduleType, _s("time_on"), _w("_holds_time"), _b("their_week")]
    title: Annotated[str | None, Prose(TITLE_MAX_CHARS)] = None
    #: The most each weekday holds. A day left out is not stated, which is neither 0 nor another day's time.
    day_minutes: Annotated[dict[Weekday, DayMinutes] | None, _s("time_on"), _b("their_week")] = None
    weekday: Annotated[Weekday | None, _b("their_week")] = None
    sport: Annotated[SportName | None, _b("their_week")] = None
    #: How long a fixed session lasts; over a stretch of days, the most each of them holds then, :data:`USUAL_TIME`
    #: where the usual time does. A stretch that leaves it out and closes no sport says nothing of its time.
    minutes: Annotated[DayMinutes | Literal["usual"] | None, _s("time_on"), _b("their_week")] = None
    #: Whether someone else sets a fixed session's work.
    coached: Annotated[bool, _b("their_week")] = False
    starts_on: Annotated[Day | None, _s("covers"), _b("their_week")] = None
    ends_on: Annotated[Day | None, _s("covers"), _s("is_over"), _b("their_week")] = None
    #: Where a stretch lies while no day of it is set, in the athlete's words: no reader puts a day in its place.
    when: Annotated[str | None, Prose(SCHEDULE_WHEN_MAX_CHARS)] = None
    sports_closed: Annotated[
        Annotated[list[SportName], Field(max_length=SPORTS_MAX)], _s("closed_on"), _b("their_week")
    ] = []
    note: Annotated[str | None, Prose(OWN_NOTE_MAX_CHARS)] = None

    @model_validator(mode="after")
    def _fields_of_its_type(self) -> ScheduleFormat:
        own, needed = SCHEDULE_FIELDS[self.schedule_type]
        stated = [name for name in SCHEDULE_OWN_FIELDS
                  if name not in own and getattr(self, name) != type(self).model_fields[name].default]
        if stated:
            raise ValueError(f"schedule_type {self.schedule_type} states {', '.join(own)}, not {', '.join(stated)}")
        missing = [name for name in needed if getattr(self, name) in (None, {})]
        if missing:
            raise ValueError(f"schedule_type {self.schedule_type} states its {' and '.join(missing)}")
        if self.schedule_type == "fixed" and self.minutes in (0, USUAL_TIME):
            raise ValueError("a fixed session states how many minutes it lasts, at least 1")
        return self

    @model_validator(mode="after")
    def _days_or_words_for_them(self) -> ScheduleFormat:
        if self.schedule_type != "dates":
            return self
        if (self.starts_on is None) == (self.when is None):
            raise ValueError("dates states either starts_on or, while no day is set, when in the athlete's words")
        if self.ends_on is not None and (self.starts_on is None or self.ends_on < self.starts_on):
            raise ValueError(f"ends_on ({self.ends_on}) needs a starts_on on or before it")
        return self


#: What an entry of the athlete's profile is: a ``limit``, training they will not do, or not beyond, never a least
#: amount (E-S344); a ``preference``, how they want things done; or ``equipment``, what there is to train with.
ProfileType = Literal["limit", "preference", "equipment"]
#: Every field of a profile entry beside its status: all of it is the athlete's.
PROFILE_OWN_FIELDS: Final = ("profile_type", "title", "note")


class ProfileFormat(ItemFormat):
    """What the athlete says of themselves that holds until they change it. All of it is theirs: they edit it on their
    Profile (``traen.coach.items.profile_edit``), and a coach changes it only to record what they said. It has no day,
    no reason and no review: it is their word, and its revisions say since when. What they can do when is a
    ``schedule``; what an injury, an illness or a clinician sets is a ``rule``."""

    kind: Annotated[Literal["profile"], _w("envelope_for")]
    status: Annotated[Literal["standing", "ended", "withdrawn"], _w("envelope_for")]
    profile_type: Annotated[ProfileType, _b("_profile_lines"), Reader("traen.plan.profile_own:in_order")]
    title: Title
    note: Annotated[str | None, Prose(OWN_NOTE_MAX_CHARS)] = None


class PhaseFormat(ItemFormat):
    """A span of whole weeks, Monday to Sunday, with its purpose and its method per sport."""

    kind: Annotated[Literal["phase"], _w("envelope_for")]
    status: Annotated[Literal["set", "withdrawn"], _w("envelope_for")]
    title: Title
    starts_on: Annotated[Day, _c("phase_bounds"), _b("current_phase"), _b("drift_gaps"),
                         _r("phase_holding")]
    ends_on: Annotated[Day, _c("phase_bounds"), _b("current_phase"), _b("drift_gaps"), _d("phase_line"),
                       _k("block_weeks"), _r("phase_holding"), _b("_expired")]
    purpose: Text600
    rhythm: Text600
    fuelling: OptionalText600 = None
    planned_tests: OptionalText600 = None
    method: Annotated[dict[SportName | Literal["all"], str], Prose(4_000)]


#: The texts a restriction states and a plan rule does not.
RESTRICTION_TEXTS: Final = ("protects", "missing_report")


class RuleFormat(ItemFormat):
    """A rule applies again until lifted. A ``restriction`` also states what it protects and what a
    missing report means; a ``plan`` rule does not (both are the write's ``REQUIRED_TEXT`` check).

    A new one is what a present injury or illness, or a clinician, sets. What the athlete set for themselves is theirs,
    a ``profile`` or a ``schedule`` item (:attr:`athletes_own`; ``checks.wrong_kind``). Its ``set_by`` is never the
    planner (WORKLOG D259)."""

    kind: Annotated[Literal["rule"], _w("envelope_for")]
    status: Annotated[Literal["in_force", "lifted", "superseded", "withdrawn"], _w("envelope_for")]
    title: Title
    rule_class: Annotated[Literal["restriction", "plan"], _c("required_texts"), _b("rules_in_force")]
    set_by: Annotated[Literal["athlete", "clinician", NOT_STATED], _b("rules_in_force")]
    sports: Annotated[
        Annotated[list[SportName], Field(min_length=1, max_length=SPORTS_MAX)] | Literal["all", NOT_STATED],
        _b("rules_in_force"),
    ]
    review_on: Annotated[Day | Literal["standing", NOT_STATED], _w("envelope_for"), _b("due_lines")]
    episode: Annotated[ItemRef | None, _c("refs_exist"), _b("rules_in_force"), _r("profile_episodes")] = None
    phase: Annotated[ItemRef | None, _c("refs_exist"), _b("rules_in_force")] = None
    limit: Text600
    reason: Text600
    lifts_when: Text600
    protects: OptionalText600 = None
    missing_report: OptionalText600 = None

    @property
    def athletes_own(self) -> bool:
        """Whether the athlete set it with no injury or illness behind it (its ``episode``). One whose setter nobody
        stated is not known to be theirs (E-S26)."""
        return self.set_by == "athlete" and self.episode is None

    @model_validator(mode="after")
    def _a_plan_rule_states_no_restriction_texts(self) -> RuleFormat:
        if self.rule_class == "plan":
            stated = [name for name in RESTRICTION_TEXTS if getattr(self, name) is not None]
            if stated:
                raise ValueError(f"{' and '.join(stated)} belong to a restriction; a plan rule states neither")
        return self


class FactFormat(ItemFormat):
    """Something the athlete or a clinician said, kept as said. ``said_on``, ``said_by``, ``relayed``
    and ``quote`` are sealed from creation; a correction is a new fact named in ``superseded_by``, and so is the
    ``schedule`` or ``profile`` item that now holds all it said.

    ``said_on`` says "not stated" for an undated statement (E-S106, E-S115: recalled history loses
    detail, and no source dates one): it is sealed like a date and no reader substitutes a day for it."""

    kind: Annotated[Literal["fact"], _w("envelope_for")]
    status: Annotated[Literal["standing", "superseded", "withdrawn"], _w("envelope_for")]
    said_on: Annotated[Day | Literal[NOT_STATED], _b("facts_in_window")]
    said_by: Annotated[Literal["athlete", "clinician"], _b("facts_in_window")]
    #: True: the words are a paraphrase as relayed, not verbatim.
    relayed: Annotated[bool, _b("facts_in_window")] = False
    quote: Text600
    window: Annotated[
        FactWindow | None, _b("weeks_now_and_next"), Reader("traen.plan.items_read:own_items")
    ] = None
    #: A profile value the athlete declared (``DECLARED_NAMES``): the standing fact with the latest
    #: ``said_on`` per name is the one that counts.
    declares: Annotated[Declares | None, Reader("traen.plan.items_read:declared_values")] = None
    superseded_by: Annotated[ItemRef | None, _c("refs_exist"), _b("drift_loose_ends")] = None
    context: OptionalText600 = None

    @model_validator(mode="after")
    def _superseded_names_its_successor(self) -> FactFormat:
        if self.status == "superseded" and self.superseded_by is None:
            raise ValueError("a superseded fact names the item that replaces it in superseded_by")
        return self


class HypothesisFormat(ItemFormat):
    """A claim to check. Its link to the asks that test it is stored on the ask (``hypotheses``)."""

    kind: Annotated[Literal["hypothesis"], _w("envelope_for")]
    status: Annotated[Literal["open", "supported", "refuted", "inconclusive", "withdrawn"], _w("envelope_for")]
    claim: Text600
    check_on: Annotated[Day | Literal[NOT_STATED], _w("envelope_for"), _b("due_lines"), _b("drift_loose_ends")]
    measures: Annotated[Measures, _m("stamp"), _b("open_hypotheses")] = []
    evidence: Text600
    would_change: Text600
    outcome: OptionalText600 = None


class EpisodeFormat(ItemFormat):
    """An injury or illness, resting on a fact (``rests_on``). Resolved, it states ``closed_on``, which
    may then say "not stated"; an undated closing is dated later only as a new fact, so an open
    episode takes none (it could never be resolved with a day). ``closed_on`` is the last day with
    symptoms, included, like every span in traen; the write refuses a dated one before a dated
    ``onset`` (``checks.closing_order``), so a row stored before that check still parses. Which days
    an illness covers is :func:`traen.plan.items_read.illness_spans`' rule alone."""

    kind: Annotated[Literal["episode"], _w("envelope_for")]
    status: Annotated[
        Literal["active", "monitoring", "resolved", "withdrawn"], _w("envelope_for"), _r("illness_spans")
    ]
    episode_type: Annotated[
        Literal["injury", "illness"], _b("open_episodes"), _b("closed_injuries"), _r("illness_spans")
    ]
    site: Title
    onset: Annotated[
        Day | Annotated[str, StringConstraints(min_length=1, max_length=120)],
        Field(union_mode="left_to_right"),
        _b("open_episodes"),
        _b("closed_injuries"),
        _c("closing_order"),
        _r("illness_spans"),
    ]
    next_check_on: Annotated[
        Day | Literal[NOT_STATED], _w("envelope_for"), _b("due_lines"), _b("drift_loose_ends")
    ]
    closed_on: Annotated[
        Day | Literal[NOT_STATED] | None, _b("open_episodes"), _b("closed_injuries"), _c("closing_dated"),
        _c("closing_order"),
        _r("illness_spans"),
    ] = None
    rests_on: Annotated[ItemRef, _c("episode_fact"), _c("refs_exist")]
    current_state: Text600

    @model_validator(mode="after")
    def _resolved_has_its_day(self) -> EpisodeFormat:
        if self.status == "resolved" and self.closed_on is None:
            raise ValueError("a resolved episode states closed_on")
        if self.closed_on == NOT_STATED and self.status not in ("resolved", "withdrawn"):
            raise ValueError("closed_on says not stated only on an episode that is resolved or withdrawn")
        return self


class ReviewFormat(ItemFormat):
    """A look back over a week, a phase or a goal (``about``; a bare ISO week reviews a week with no
    week item). Never open; a correction is a new review."""

    kind: Annotated[Literal["review"], _w("envelope_for")]
    status: Annotated[Literal["written", "withdrawn"], _w("envelope_for")]
    about: Annotated[ItemRef | IsoWeek, _c("refs_exist"), _m("review_span")]
    on: Annotated[Day, _b("last_changes"), Reader(f"{_READS}:reviews_between")]
    deviations: Annotated[
        list[Deviation], Field(max_length=20), _c("refs_exist"), _b("index"), _d("deviations_line")
    ] = []
    lessons: Annotated[list[Lesson], Field(max_length=20), _c("refs_exist")] = []
    facts: Annotated[list[ItemRef], Field(max_length=REVIEW_FACTS_MAX), _c("refs_exist")] = []
    what_happened: Annotated[str, Prose(3_000)]


#: Whether the key part of a session did what the session was for, as its coach judges it. No published rule
#: decides it (E-S314), so it is stored as a judgement and never computed.
AssessedOutcome = Literal["achieved", "partly", "not_achieved", "cannot_tell"]
#: What the coach means to do with the next session of its kind.
AssessedNext = Literal["progress", "repeat", "change", "as_planned"]


class AssessmentFormat(ItemFormat):
    """The coach's judgement of one completed session: whether its key part did what the session was for, why,
    and what follows for the next one like it. Its stamp keeps the session's purpose and the facts judged
    (``traen.schemas.key_part``) as they stood at the write. Never open; one written per session, and a second
    look updates it (its earlier versions stay in its history).

    ``cannot_tell`` never progresses: a step up rests on a session its coach could judge, and one that missed its
    purpose because it was too easy is judged too. What the session's evidence allows is the write's check
    (``checks.assessment_fault``), since only the stamp knows it."""

    kind: Annotated[Literal["assessment"], _w("envelope_for")]
    status: Annotated[Literal["written", "withdrawn"], _w("envelope_for")]
    session: Annotated[SessionRef, _c("refs_exist"), _m("stamp"), _r("assessments_of")]
    outcome: Annotated[AssessedOutcome, _c("assessment_fault"), Reader("traen.coach.assessments:brief_key_sessions")]
    next: Annotated[AssessedNext, Reader("traen.coach.assessments:brief_key_sessions")]
    why: Text600
    next_note: OptionalText600 = None

    @model_validator(mode="after")
    def _progress_rests_on_an_outcome(self) -> AssessmentFormat:
        if self.outcome == "cannot_tell" and self.next == "progress":
            raise ValueError("next progress rests on a session that could be judged, not on cannot_tell")
        return self


#: The most characters the coach's page holds: it is read with every day's first message.
PAGE_MAX_CHARS: Final = 1_500


class NoteFormat(ItemFormat):
    """A free note, optionally about an item and a day. With ``card`` it is the coach's page: who the athlete is and
    how they are best coached, on the athlete card every day (``traen.chat.card``). One is open at a time
    (``traen.coach.items.write.after_call_fault``)."""

    kind: Annotated[Literal["note"], _w("envelope_for")]
    status: Annotated[Literal["open", "closed", "withdrawn"], _w("envelope_for")]
    about: Annotated[ItemRef | None, _c("refs_exist")] = None
    on: Annotated[Day | None, _b("index")] = None
    card: Annotated[Literal[True] | None, Reader(f"{_READS}:coach_page"), _w("_is_page")] = None
    title: Title
    text: Annotated[str, Prose(4_000)]

    @model_validator(mode="after")
    def _a_page_is_one_page(self) -> NoteFormat:
        if self.card and len(self.text) > PAGE_MAX_CHARS:
            raise ValueError(f"the page on the card holds {PAGE_MAX_CHARS} characters at most")
        return self


class AskFormat(ItemFormat):
    """A question waiting on someone. Not a standing request to report every session (a check-in or
    a rule), nor the retired one-shot question (WORKLOG D5)."""

    kind: Annotated[Literal["ask"], _w("envelope_for")]
    status: Annotated[Literal["open", "answered", "withdrawn"], _w("envelope_for")]
    question: Text600
    waits_on: Annotated[Literal["athlete", "clinician", "other", NOT_STATED], _b("due_lines")]
    due_on: Annotated[Day | None, _w("envelope_for")] = None
    #: The canonical side of the ask–hypothesis link.
    hypotheses: Annotated[
        list[ItemRef], Field(max_length=ASK_HYPOTHESES_MAX), _c("refs_exist"), _b("due_lines"), _b("open_hypotheses")
    ] = []
    answer: OptionalText600 = None

    @model_validator(mode="after")
    def _answered_has_its_answer(self) -> AskFormat:
        if self.status == "answered" and self.answer is None:
            raise ValueError("an answered ask states its answer")
        return self


#: Every kind's format, keyed by kind. The counts view names seven of these spellings and folds the
#: rest into ``other``, so a kind's spelling is fixed.
ITEM_FORMATS: Mapping[str, type[ItemFormat]] = MappingProxyType({
    get_args(model.model_fields["kind"].annotation)[0]: model
    for model in (
        WeekFormat, GoalFormat, ScheduleFormat, ProfileFormat, PhaseFormat, RuleFormat, FactFormat,
        HypothesisFormat, EpisodeFormat, ReviewFormat, AssessmentFormat, NoteFormat, AskFormat,
    )
})
ItemKind = Literal[
    "week", "goal", "schedule", "profile", "phase", "rule", "fact", "hypothesis", "episode", "review", "assessment",
    "note", "ask",
]
#: A kind that has left the formats, with what replaces it: its stored rows stay as history (read by
#: id with ``plan_items`` and ``plan_history``), the readers pass them over, and a write that names
#: the kind is refused ``FORMAT`` with this text. ``gate``: WORKLOG D260, whose migration withdrew
#: every open gate.
RETIRED_KINDS: Mapping[str, str] = MappingProxyType({
    "gate": ("the gate kind is retired: write a step that waits on a check as a line in the week's intent "
             "or the phase's method, and a claim to test as a hypothesis"),
})
#: Every kind's statuses, in order, read off its ``status`` literal.
STATUSES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    kind: get_args(model.model_fields["status"].annotation) for kind, model in ITEM_FORMATS.items()
})
#: The statuses in which an item can still be current, in force or due (``plan_items.is_open``). A
#: past week stays ``set`` and open: openness cannot follow the clock without a write (the brief reads one past
#: its span as history: ``traen.coach.items.brief``, part 10).
OPEN_STATUSES: Mapping[str, frozenset[str]] = MappingProxyType({
    "week": frozenset({"set"}),
    "goal": frozenset({"planned"}),
    "schedule": frozenset({"standing"}),
    "profile": frozenset({"standing"}),
    "phase": frozenset({"set"}),
    "rule": frozenset({"in_force"}),
    "fact": frozenset({"standing"}),
    "hypothesis": frozenset({"open"}),
    "episode": frozenset({"active", "monitoring"}),
    "review": frozenset(),
    "assessment": frozenset(),
    "note": frozenset({"open"}),
    "ask": frozenset({"open"}),
})

PlanItemFormat = Annotated[Union[tuple(ITEM_FORMATS.values())], Field(discriminator="kind")]  # noqa: UP007
_ITEM_ADAPTER: TypeAdapter[ItemFormat] = TypeAdapter(PlanItemFormat)


def parse_item(data: object) -> ItemFormat:
    """Validate one item's content against its kind's format; a ``ValidationError`` is ``FORMAT``."""
    return _ITEM_ADAPTER.validate_python(data)


def canonical(item: ItemFormat) -> dict:
    """An item's whole content as the store keeps it, in a revision and on the item's row: the JSON
    dump of its format, every field included, the id left out (the row and the revision carry it).
    The one form every comparison uses: unchanged or not, a repeated create, an undo's "changed
    since" and the frozen guard's before and after."""
    return item.model_dump(mode="json", exclude={"id"})


#: The write's size caps at the boundary (a breach is ``FORMAT``): one item's YAML, a reason, the items
#: of one call, the ids one call confirms. ``ITEM_YAML_MAX_CHARS`` is 64 KB of characters, far above the
#: largest item the text caps allow.
ITEM_YAML_MAX_CHARS: Final = 65_536
REASON_MAX_CHARS: Final = 2_000
ITEMS_MAX: Final = 50
CONFIRM_MAX: Final = 100
#: The longest caller value a refusal echoes (a measure name, a protocol, a base_revision).
ECHO_MAX_CHARS: Final = 40


def clip(value: object) -> str:
    """``value`` as text, cut to :data:`ECHO_MAX_CHARS` (an ellipsis marks the cut): what a refusal may
    echo of what the caller sent. Only a scalar is spelled out: a list or a mapping is named by its
    type and an integer past 64 bits as a number, since turning either to text costs its whole size."""
    if value is not None and not isinstance(value, str | int | float | date):
        return f"a {type(value).__name__}"
    if isinstance(value, int) and value.bit_length() > 63:
        return "a number out of range"
    text = str(value)
    return text if len(text) <= ECHO_MAX_CHARS else text[:ECHO_MAX_CHARS - 1] + "…"


class ItemPut(BaseModel):
    """One item a write submits: its YAML (read by :func:`load_item_yaml`) and the token it was
    read at, ``new`` to create (``traen.plan.revision``). A create carries no ``id``; an update
    carries the id and the token the store's full read returned."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item_yaml: Annotated[str, Field(max_length=ITEM_YAML_MAX_CHARS)]
    base_revision: Annotated[str, Field(max_length=ECHO_MAX_CHARS)]


class DueVerdict(BaseModel):
    """A hypothesis whose ``check_on``, when a date, falls in a review's span, with its status when
    read (a stamp stored before WORKLOG D260 may list gates too). The store's read builds it
    (``traen.plan.items_read.StoredItems.due_between``) and a review's stamp stores it
    (``traen.analytics.plan_measures.stamp``): it lives here, below both, so neither imports the
    other."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    kind: Literal["hypothesis"]
    status: str
    due: date


# ── texts: caps and emptiness, for the write's TEXT_CAP and REQUIRED_TEXT ────


class TextFault(BaseModel):
    """One text the write refuses: over its cap (``TEXT_CAP``) or required and empty
    (``REQUIRED_TEXT``). ``path`` is dotted, a list index included (``deviations.2.note``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    fault: Literal["over_cap", "empty"]
    cap: int
    length: int


def _prose(model: type[BaseModel], name: str) -> Prose | None:
    return next((m for m in model.model_fields[name].metadata if isinstance(m, Prose)), None)


def _texts(item: BaseModel, prefix: str = "") -> Iterator[tuple[str, Prose, object]]:
    for name in type(item).model_fields:
        value = getattr(item, name)
        prose = _prose(type(item), name)
        if prose is not None:
            yield f"{prefix}{name}", prose, value
        elif isinstance(value, BaseModel):
            yield from _texts(value, f"{prefix}{name}.")
        elif isinstance(value, list):
            for index, entry in enumerate(value):
                if isinstance(entry, BaseModel):
                    yield from _texts(entry, f"{prefix}{name}.{index}.")


def item_texts(item: BaseModel) -> Iterator[tuple[str, str]]:
    """Every text ``item`` states, as ``(path, text)``: each :class:`Prose` field that is set, a dict
    of texts (a phase's ``method``) one entry per key (``method.run``). What the write's warnings
    read (``traen.coach.items.checks``)."""
    for path, _prose, value in _texts(item):
        if isinstance(value, dict):
            for key, text in value.items():
                yield f"{path}.{key}", text
        elif isinstance(value, str):
            yield path, value


def text_faults(item: BaseModel) -> list[TextFault]:
    """Every text of ``item`` over its :class:`Prose` cap, and every text present but empty or
    whitespace (an optional text is left out, never blank). A dict of texts (a phase's ``method``)
    is capped on its summed length. The exact string :data:`NOT_STATED` is a text like any other, so
    it passes."""
    faults: list[TextFault] = []
    for path, prose, value in _texts(item):
        if value is None:
            continue
        length = sum(len(v) for v in value.values()) if isinstance(value, dict) else len(value)
        empty = not any(v.strip() for v in value.values()) if isinstance(value, dict) else not value.strip()
        if empty:
            faults.append(TextFault(path=path, fault="empty", cap=prose.cap or 0, length=length))
        if prose.cap is not None and length > prose.cap:
            faults.append(TextFault(path=path, fault="over_cap", cap=prose.cap, length=length))
    return faults



# ── texts a status or class makes required: REQUIRED_TEXT, VERDICT_NO_EVIDENCE ──

#: The statuses that are a verdict, per kind: a hypothesis concluded. ``withdrawn`` is not one, so a
#: hypothesis an undo withdraws is not a verdict without an outcome.
VERDICT_STATUSES: Mapping[str, frozenset[str]] = MappingProxyType({
    "hypothesis": frozenset({"supported", "refuted", "inconclusive"}),
})
#: The text each verdict states (its refusal is ``VERDICT_NO_EVIDENCE``).
VERDICT_TEXTS: Mapping[str, str] = MappingProxyType({"hypothesis": "outcome"})


def verdict_text(item: ItemFormat) -> str | None:
    """The text that carries the evidence ``item``'s status claims: a concluded hypothesis's
    (:data:`VERDICT_STATUSES`) and a done ongoing goal's, which no result list settles. None for any other."""
    if item.status in VERDICT_STATUSES.get(item.kind, ()):
        return VERDICT_TEXTS[item.kind]
    return "outcome" if item.kind == "goal" and item.ongoing and item.status == "done" else None


def texts_required_by_state(item: ItemFormat) -> tuple[str, ...]:
    """The optional texts ``item``'s status or class makes required: the one :func:`verdict_text` names, an
    answered ask's ``answer``, a restriction's ``protects`` and ``missing_report``. Each may say
    :data:`NOT_STATED`."""
    verdict = verdict_text(item)
    if verdict is not None:
        return (verdict,)
    if item.kind == "ask" and item.status == "answered":
        return ("answer",)
    if item.kind == "rule" and item.rule_class == "restriction":
        return RESTRICTION_TEXTS
    return ()


def missing_texts(item: ItemFormat) -> list[str]:
    """The texts :func:`texts_required_by_state` names that ``item`` leaves out or leaves blank."""
    return [
        name for name in texts_required_by_state(item)
        if getattr(item, name) is None or not getattr(item, name).strip()
    ]


# ── measures off the list: MEASURE_NOT_ON_LIST, read on the raw content ─────


class MeasureFault(BaseModel):
    """One measure the write refuses with ``MEASURE_NOT_ON_LIST``: its index in ``measures``, the name
    as written, and the message (excluded by design, the closed list, or no review rule)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    index: int
    measure: str
    message: str


def measure_faults(content: object) -> list[MeasureFault]:
    """The measures of an item's raw content (before :func:`parse_item`) that are off the closed list:
    a name on :data:`EXCLUDED_MEASURES` gets its message, any other unknown name the list's names, and
    a ``test_result`` whose protocol (a string) has no review :data:`NO_REVIEW_RULE`. Only a kind
    whose format has ``measures`` is scanned. Anything else about a measure, a missing protocol
    included, is the format's (``FORMAT``)."""
    if not isinstance(content, dict):
        return []
    model = ITEM_FORMATS.get(content.get("kind")) if isinstance(content.get("kind"), str) else None
    measures = content.get("measures") if model is not None and "measures" in model.model_fields else None
    if not isinstance(measures, list):
        return []
    faults: list[MeasureFault] = []
    for index, ref in enumerate(measures):
        if not isinstance(ref, dict):
            continue
        name = ref.get("measure")
        if isinstance(name, str) and name in EXCLUDED_MEASURES:
            message = f"{name} is {EXCLUDED_MEASURES[name]}"
        elif not isinstance(name, str) or name not in MEASURE_FORMATS:
            message = f"{clip(name)!r} is not on the list of measures: {', '.join(MEASURE_NAMES)}"
        elif (name == "test_result" and isinstance(ref.get("protocol"), str)
              and ref["protocol"] not in get_args(ReviewedProtocol)):
            message = f"test_result protocol {clip(ref.get('protocol'))!r}: {NO_REVIEW_RULE}"
        else:
            continue
        faults.append(MeasureFault(index=index, measure=clip(name), message=message))
    return faults


# ── YAML ─────────────────────────────────────────────────────────────────────

_BOOL_TAG = "tag:yaml.org,2002:bool"
_INT_TAG = "tag:yaml.org,2002:int"
_FLOAT_TAG = "tag:yaml.org,2002:float"
_TIMESTAMP_TAG = "tag:yaml.org,2002:timestamp"
#: The implicit types YAML 1.1 reads that an item must not: word booleans, base-60 numbers, timestamps.
_REPLACED = {_BOOL_TAG, _INT_TAG, _FLOAT_TAG, _TIMESTAMP_TAG}


class ItemYamlLoader(InputLoader):
    """``yaml.SafeLoader`` for an item, with three of YAML 1.1's implicit types taken out, and the
    input rules (:class:`~traen.schemas.yaml_keys.InputLoader`; without its repeated-key rule a second
    ``measures:`` would hide the first from :func:`measure_faults`).

    - ``on``, ``off``, ``yes`` and ``no`` (any case) stay strings, so a goal's ``on:`` key and a week's
      ``role: off`` read as written; ``true`` and ``false`` are still booleans.
    - A base-60 number (``39:59``) and a number with a leading zero (``0123``) stay strings;
      decimal, hex and binary numbers are kept.
    - A date or timestamp stays a string: a text field holding ``2026-12-01`` keeps it as written, and
      a day field parses the ISO string itself (``Day``).

    A subclass, so no other YAML reader changes.
    """

    yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in resolvers if tag not in _REPLACED]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }


ItemYamlLoader.add_implicit_resolver(
    _BOOL_TAG, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
)
# PyYAML's int and float patterns less their base-60 alternative, and the int pattern less its
# octal one: a number with a leading zero (an id such as 0123) stays the text it is.
ItemYamlLoader.add_implicit_resolver(
    _INT_TAG,
    re.compile(r"""^(?:[-+]?0b[0-1_]+
                    |[-+]?(?:0|[1-9][0-9_]*)
                    |[-+]?0x[0-9a-fA-F_]+)$""", re.X),
    list("-+0123456789"),
)
ItemYamlLoader.add_implicit_resolver(
    _FLOAT_TAG,
    re.compile(r"""^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?
                    |\.[0-9][0-9_]*(?:[eE][-+][0-9]+)?
                    |[-+]?\.(?:inf|Inf|INF)
                    |\.(?:nan|NaN|NAN))$""", re.X),
    list("-+0123456789."),
)


def load_item_yaml(text: str) -> object:
    """An item's YAML as plain data, through :class:`ItemYamlLoader`; validate it with
    :func:`parse_item` after :func:`measure_faults`."""
    return yaml.load(text, Loader=ItemYamlLoader)  # noqa: S506 - a SafeLoader subclass
