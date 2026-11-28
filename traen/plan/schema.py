"""Top-level Pydantic models for traen plan weeks and sessions.

  a week's sessions → WeekFile (per-week session prescriptions)

The old season model (``PlanFile``: goal races, blocks, availability, the athlete profile)
left in plan-store package 5 (WORKLOG D169): its ``plan_macro`` rows stay, dormant
(``season-row-dormant``), and what the screens read from it is in the plan store.

DESIGN DECISIONS
================

1. snake_case serialization
   Consistent with traen/plan/prescriptions/: all field names are snake_case,
   no alias_generator. YAML files use snake_case keys. model_dump() returns
   snake_case dicts. extra="forbid" catches typos in authored YAML.

2. PlannedSession.prescription — discriminated by the declared sport
   A @model_validator(mode="before") validates the prescription dict against
   ONLY the model matching the session's `sport` (_SPORT_TO_TYPE), so an
   invalid session reports that one sport's errors — never a fan-out across
   all five union arms. The after-validator keeps the belt-and-braces type
   check for programmatic construction paths that bypass the before hook.
   Unknown-key rejection (extra="forbid") applies inside each *Session model,
   so typos in prescription field names surface as errors for the declared
   sport's model.

3. Structural validation only
   ISO week format is validated here (field_validator); the sports-science checks
   are ``traen.plan.validation``'s.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from traen.db.models import WellnessMetric
from traen.enums import SportName
from traen.plan.dates import WEEKDAY_CODES, week_monday, week_span
from traen.plan.prescriptions.bike import BikeSession
from traen.plan.prescriptions.other import OtherSession
from traen.plan.prescriptions.run import RunSession
from traen.plan.prescriptions.strength import StrengthSession
from traen.plan.prescriptions.swim import SwimSession
from traen.schemas.plan_vocabulary import (
    WeekStructure,
    is_session_id,
)

_PLAN_CONFIG = ConfigDict(
    extra="forbid",
    populate_by_name=True,
)

_WEEKDAYS = frozenset(WEEKDAY_CODES)


# ─── ISO week validation helper ──────────────────────────────────────────────

#: ``YYYY-Www``, the year and the week captured.
ISO_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")


def _validate_iso_week_str(value: str) -> str:
    """Validate an ISO 8601 week string (YYYY-Www) and return it.

    Raises ValueError with a clear message if format is wrong or week number
    is out of range for that year.
    """
    m = ISO_WEEK_RE.match(value)
    if not m:
        raise ValueError(
            f"'{value}' is not a valid ISO week string. Expected format: YYYY-Www (e.g. 2026-W25)"
        )
    year, week = int(m.group(1)), int(m.group(2))
    try:
        week_monday(value)
    except ValueError:
        raise ValueError(
            f"'{value}' is not a real ISO week: week {week} does not exist in year {year}"
        )
    return value


# ─── Week-level models ────────────────────────────────────────────────────────

# prescription union and sport-match validator — see DESIGN DECISIONS #2 above.
#
# For Task 3 exporters: access prescription via PlannedSession.prescription and
# check isinstance(ps.prescription, BikeSession) etc. OR check ps.sport.

PrescriptionUnion = Annotated[
    BikeSession | RunSession | SwimSession | StrengthSession | OtherSession,
    Field(description="Sport-specific session prescription"),
]

_SPORT_TO_TYPE: dict[str, type] = {
    "bike": BikeSession,
    "run": RunSession,
    "swim": SwimSession,
    "strength": StrengthSession,
    "other": OtherSession,
}


class PlannedSession(BaseModel):
    """One planned training session within a week file."""

    model_config = _PLAN_CONFIG

    id: str | None = Field(
        default=None,
        description=(
            "Durable session id (e.g. 's_0123abcd45'). Stable across edits — the "
            "key persisted interactions reference. A write mints one; "
            "the stored-plan checks require it to be present and unique."
        ),
    )
    day: str = Field(
        description=(
            "Day of week (mon, tue, wed, thu, fri, sat, sun) or an ISO date "
            "(YYYY-MM-DD) that falls within the iso_week of the parent WeekFile"
        )
    )
    sport: SportName = Field(
        description="Primary sport/activity type for this session"
    )
    title: str = Field(description="Short session title, e.g. 'Long Run' or 'Z2 Ride'")
    purpose: str = Field(
        description="One-sentence coaching purpose, e.g. 'aerobic base / fat oxidation'"
    )
    prescription: PrescriptionUnion = Field(
        description="Full session structure for the sport (see BikeSession, RunSession, etc.)"
    )
    export_to_garmin: bool = Field(
        True,
        description="Push this session to Garmin Connect as a structured workout (Task 3)",
    )
    export_zwo: bool = Field(
        False,
        description="Export as a Zwift .zwo file (bike sessions only, Task 3)",
    )

    @field_validator("day")
    @classmethod
    def _valid_day(cls, v: str) -> str:
        if v in _WEEKDAYS:
            return v
        # Accept ISO date strings too
        try:
            _dt.date.fromisoformat(v)
            return v
        except ValueError:
            raise ValueError(
                f"'{v}' is not a valid day. Use a weekday abbreviation (mon–sun) "
                "or an ISO date (YYYY-MM-DD)"
            )

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str | None) -> str | None:
        if v is not None and not is_session_id(v):
            raise ValueError(
                f"session id '{v}' is malformed — expected 's_' followed by 10 "
                "lowercase alphanumerics."
            )
        return v

    @model_validator(mode="before")
    @classmethod
    def _validate_prescription_for_declared_sport(cls, data):
        """Discriminate the prescription union by the declared sport BEFORE the
        union fans out — an invalid strength session must report the handful of
        StrengthSession errors, not 15 errors across all five sport models."""
        if isinstance(data, dict):
            model = _SPORT_TO_TYPE.get(data.get("sport"))
            presc = data.get("prescription")
            if model is not None and isinstance(presc, dict):
                try:
                    data = {**data, "prescription": model.model_validate(presc)}
                except ValidationError as exc:
                    title = data.get("title") or "(untitled)"
                    details = "; ".join(
                        f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
                    )
                    raise ValueError(
                        f"session '{title}' ({data.get('sport')}): invalid {model.__name__} — {details}"
                    ) from exc
        return data

    @model_validator(mode="after")
    def _prescription_matches_sport(self) -> "PlannedSession":
        expected_type = _SPORT_TO_TYPE[self.sport]
        if not isinstance(self.prescription, expected_type):
            actual = type(self.prescription).__name__
            raise ValueError(
                f"session '{self.title}': sport='{self.sport}' but prescription is "
                f"{actual} (expected {expected_type.__name__}). "
                "Ensure the prescription fields match the session sport."
            )
        return self


# ─── Readiness rules (#362): the structured weekly → daily edge ───────────────
#
# The (since retired) block-design skill required "explicit conditional rules in the week
# record" since the brief's §15.9 — "If RPE for Tuesday's easy run was >4,
# reduce Thursday's tempo by 20%" — and nothing held one: a rule authored on
# Sunday reached Thursday only as prose nobody read. A rule is now a record the
# weekly wrote on the week (``WeekFile.readiness_rules``) and the daily
# evaluated on the day it named, recording what it did (``rule_outcomes``); nothing
# writes or evaluates one any more. Every vocabulary below is closed: a rule
# whose read, statistic, relation or rung is not on the list is refused at the
# boundary, because a rule nobody can evaluate is prose again.

#: Which read the condition is decided on — each a read the daily already makes.
RuleRead = Literal["session_report", "wellness", "assessment_finding"]
RuleRelation = Literal["<", "<=", ">", ">="]
#: The tactical ladder's rungs, one step each. ``restore`` and
#: ``extend_time_in_zone`` are the upward rungs — a planned hard session
#: PERMITTED to proceed or restored to what was planned, never a prescription
#: beyond the ladder's one step.
RuleRung = Literal[
    "downgrade_intensity", "trim_volume", "move_later", "substitute", "restore", "extend_time_in_zone",
]
RuleWhenMissing = Literal["skip", "ask"]
RuleOutcomeValue = Literal["fired", "not_fired", "overridden", "not_evaluable"]

#: The finding kinds an ``assessment_finding`` rule may name. The assessment record that
#: held the findings went with the in-app agents; stored weeks can carry such a rule, and
#: the plan schema's agent-era fields stay as the data model, so the vocabulary stays with it.
FINDING_KINDS = (
    "hr_kinetics", "output_stability", "output_fade", "recovery_hr", "drift", "execution_deviation",
    "measurement_quality", "comparison_prior_sessions", "athlete_report", "conditions", "next_day_response",
)

#: What each read can be asked about, closed per read. ``session_report`` is
#: the athlete's own post-session record; ``wellness`` the morning metrics the
#: wellness read serves by name; ``assessment_finding`` a finding kind
#: (:data:`FINDING_KINDS`), kept so a stored rule validates: the finding record it
#: counted no longer exists, so no read answers it.
RULE_STATS: dict[str, tuple[str, ...]] = {
    "session_report": ("session_rpe", "feel"),
    "wellness": tuple(metric.value for metric in WellnessMetric),
    "assessment_finding": FINDING_KINDS,
}

#: A rule id is authored, short and stable within its week: the daily's
#: outcome and the plan revision's reason name it.
_RULE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")


def _date_scalar_or_ref(value: object) -> object:
    """A genuine date scalar → its ISO text (a wellness morning written unquoted, as
    ``_date_scalar_as_text`` normalises); a session id or a position → unchanged."""
    return value.isoformat() if isinstance(value, _dt.date) else value


def _session_ref_ok(value: object) -> bool:
    """A stored session id, or — at authoring time only — the 1-based position
    of a session in the submitted document that has no id yet (the week writer that
    resolved it to the id it minted left in WP29 step 6c; a stored rule carries the id)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value >= 1
    return is_session_id(value)


class RuleCondition(BaseModel):
    """What is read, what it is compared to, and about which session or morning."""

    model_config = _PLAN_CONFIG

    read: RuleRead = Field(
        description=(
            "The read the condition is decided on: session_report (the athlete's own rating "
            "of the session `of` names), wellness (one morning's metric, `of` = the date), "
            "assessment_finding (a finding kind on the session `of` names; no read serves it now)."
        )
    )
    stat: str = Field(
        description=(
            "The statistic, from the read's closed vocabulary: session_report -> session_rpe "
            "(1-10) | feel (1-5); wellness -> the wellness metric names (overnight_hrv, "
            "resting_hr, sleep_duration, ...); assessment_finding -> a finding kind "
            "(output_fade, hr_kinetics, recovery_hr, ...)."
        )
    )
    relation: RuleRelation
    value: float = Field(description="The threshold, in the statistic's own unit.")
    of: Annotated[str | int, BeforeValidator(_date_scalar_or_ref)] = Field(
        description=(
            "What the read is about: a session id in this week (session_report / "
            "assessment_finding) — or its 1-based position in the submitted `sessions` list "
            "while it has no id — or the ISO date of the morning (wellness)."
        )
    )

    @model_validator(mode="after")
    def _stat_and_subject_fit_the_read(self) -> "RuleCondition":
        allowed = RULE_STATS[self.read]
        if self.stat not in allowed:
            raise ValueError(
                f"condition.stat {self.stat!r} is not a {self.read} statistic — one of: "
                f"{', '.join(allowed)}"
            )
        if self.read == "wellness":
            try:
                _dt.date.fromisoformat(str(self.of))
            except ValueError:
                raise ValueError(
                    f"a wellness condition reads one morning: `of` is its ISO date "
                    f"(YYYY-MM-DD), got {self.of!r}"
                ) from None
        elif not _session_ref_ok(self.of):
            raise ValueError(
                f"a {self.read} condition reads one session: `of` is its id ('s_' + 10 "
                f"chars) or its 1-based position in this document's sessions, got {self.of!r}"
            )
        return self


class RuleAction(BaseModel):
    """The ONE ladder step the rule permits when its condition holds."""

    model_config = _PLAN_CONFIG

    rung: RuleRung = Field(
        description=(
            "The ladder step applied to the target when the condition holds: "
            "downgrade_intensity | trim_volume | move_later | substitute (the loading "
            "ladder's four steps down) or restore | extend_time_in_zone (its one step up: "
            "the planned session proceeds or is restored — never more than was planned)."
        )
    )
    magnitude: str | None = Field(
        None,
        description=(
            "How far, in the rung's own terms, e.g. '-20% volume', 'one zone down', "
            "'+5 min at threshold'. Optional; the ladder's one step bounds it either way."
        ),
    )


class ReadinessRule(BaseModel):
    """One conditional the weekly authors and the daily evaluates on the day it names.

    The rule's edge is its window: ``evaluate_on`` is the first morning the
    daily reads it, ``expires`` the last — after that it is silence on record,
    not a rule the coach may still act on. Both fall inside the week, because
    the target is a session of this week and the daily reads the current week.
    """

    model_config = _PLAN_CONFIG

    id: str = Field(
        pattern=_RULE_ID_RE.pattern,
        description=(
            "Authored, unique within the week, lower-case (e.g. 'tue-rpe-thu-tempo'); the "
            "daily's outcome and its plan revision reason cite it as `rule <id>`."
        ),
    )
    target: str | int = Field(
        description=(
            "The session the action applies to: its id in this week, or its 1-based "
            "position in the submitted `sessions` list while it has no id (a stored rule "
            "carries the id)."
        )
    )
    condition: RuleCondition
    action: RuleAction
    evaluate_on: _dt.date = Field(description="The first day the daily evaluates it (ISO date, in this week).")
    expires: _dt.date = Field(
        description=(
            "The last day it may be evaluated — at the latest the target session's day. "
            "Unevaluated past this date it is on record as silence, never applied late."
        )
    )
    when_missing: RuleWhenMissing = Field(
        "skip",
        description=(
            "What the daily does when the read holds no value: skip — record not_evaluable "
            "naming the missing read; ask — put the missing value to the athlete through "
            "the daily's one question and keep the rule due until they answer or it expires."
        ),
    )

    @model_validator(mode="after")
    def _window_and_target_shape(self) -> "ReadinessRule":
        if not _session_ref_ok(self.target):
            raise ValueError(
                f"rule {self.id!r}: target is a session id ('s_' + 10 chars) or the 1-based "
                f"position of a session in this document, got {self.target!r}"
            )
        if self.evaluate_on > self.expires:
            raise ValueError(
                f"rule {self.id!r}: evaluate_on ({self.evaluate_on}) is after expires "
                f"({self.expires}) — the rule could never be evaluated"
            )
        return self


class RuleOutcome(BaseModel):
    """What the daily did with one rule on one day — never authored; nothing writes
    one any more."""

    model_config = _PLAN_CONFIG

    rule_id: str
    date: _dt.date = Field(description="The athlete-calendar day the rule was evaluated on.")
    outcome: RuleOutcomeValue = Field(
        description=(
            "fired: the condition held and its step was taken — applied through the ladder, "
            "or by the athlete on a session done before the check; not_fired: the condition "
            "did not hold; overridden: something other than the rule decided the session — a "
            "health constraint whichever way the condition read, or the athlete doing it as "
            "planned before the check though it held; not_evaluable: the read held no value "
            "(when_missing said skip, or the athlete was asked)."
        )
    )
    observed: str = Field(
        min_length=3,
        description=(
            "The value read, with its unit and source, e.g. 'session_rpe 8 on s_ab12cd34ef "
            "(2026-09-22)'; the read that was missing; or the constraint that overrode it."
        ),
    )


class WeekFile(BaseModel):
    """One ISO week's planned sessions, in their order in the week.

    Read from the plan store by `traen.plan.loader.load_week_file`; the session checks
    (`traen.plan.validation`) take a list of them.
    """

    model_config = _PLAN_CONFIG

    iso_week: str = Field(
        description="ISO 8601 week identifier, e.g. '2026-W25'. Must be a real calendar week."
    )
    sessions: list[PlannedSession] = Field(
        default_factory=list,
        description="Ordered list of planned sessions for this week (typically Mon–Sun)",
    )
    notes: str | None = Field(
        None,
        description="Optional week-level coaching notes or athlete context",
    )
    structure: WeekStructure | None = Field(
        None,
        description=(
            "Declared microcycle shape: alternating | clustered | double_day | shock. "
            "Declares a deliberate arrangement of hard sessions: clustered/double_day/shock "
            "lift the consecutive-hard-sessions warning (hard runs on consecutive days stay "
            "a warning — tissue rule)."
        ),
    )
    readiness_rules: list[ReadinessRule] = Field(
        default_factory=list,
        description=(
            "The weekly's conditionals for this week (#362): each key session's upward and "
            "downward rules (its progression policy) and one per conditional the "
            "block's progression names; each targets a session of this week, reads one "
            "session_report / wellness / assessment_finding statistic, and permits one "
            "ladder step on a named day. No tool writes a week's rules; the stored ones "
            "stay as written."
        ),
    )
    rule_outcomes: list[RuleOutcome] = Field(
        default_factory=list,
        description=(
            "What the daily did with each rule on the day it was due; never authored, "
            "and a submission may only repeat what is stored."
        ),
    )

    @field_validator("iso_week")
    @classmethod
    def _valid_iso_week(cls, v: str) -> str:
        return _validate_iso_week_str(v)

    @model_validator(mode="after")
    def _rules_unique_and_positions_in_range(self) -> "WeekFile":
        """Rule ids are unique, a position reference names a session this document
        carries, and one rule has one outcome per day. Whether a target EXISTS by
        id and the dates fit the sessions is not checked: a later session edit may
        legitimately leave a stored rule unevaluable, and a stored week must always
        load."""
        ids = [r.id for r in self.readiness_rules]
        doubled = sorted({i for i in ids if ids.count(i) > 1})
        if doubled:
            raise ValueError(f"readiness_rules: duplicate rule id(s) {', '.join(doubled)}")
        for rule in self.readiness_rules:
            for label, ref in (("target", rule.target), ("condition.of", rule.condition.of)):
                if isinstance(ref, int) and ref > len(self.sessions):
                    raise ValueError(
                        f"rule {rule.id!r}: {label} names session position {ref}, and this "
                        f"document carries {len(self.sessions)} session(s)"
                    )
        keys = [(o.rule_id, o.date) for o in self.rule_outcomes]
        repeated = sorted({f"{r} on {d}" for r, d in keys if keys.count((r, d)) > 1})
        if repeated:
            raise ValueError(f"rule_outcomes: more than one outcome for {', '.join(repeated)}")
        return self

    @model_validator(mode="after")
    def _session_days_within_week(self) -> "WeekFile":
        """Reject a session whose ISO-date `day` falls outside this iso_week.

        Weekday-name days (mon–sun) are always in-week by construction. An ISO
        date, however, can point anywhere — e.g. `2030-01-01` on a `2026-W25`
        file would otherwise schedule the workout years away on the wrong day.
        We require any ISO-date day to land on Mon..Sun of iso_week.
        """
        monday, sunday = week_span(self.iso_week)
        for s in self.sessions:
            if s.day in _WEEKDAYS:
                continue
            # PlannedSession._valid_day already guaranteed this parses.
            session_date = _dt.date.fromisoformat(s.day)
            if not (monday <= session_date <= sunday):
                raise ValueError(
                    f"session '{s.title}': day '{s.day}' is outside iso_week "
                    f"{self.iso_week} ({monday} – {sunday}). Use a weekday "
                    "abbreviation (mon–sun) or an ISO date within that week."
                )
        return self
