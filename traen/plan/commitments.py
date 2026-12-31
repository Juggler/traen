"""Standing commitments — recurring activity the plan may not author (gap 22).

A STANDING COMMITMENT is recurring activity that produces training-relevant
exposure, whose existence and shape are decided outside training, which the plan
must account for and may neither author nor modify. A bike commute, a dog walk, a
physically demanding job. A club session is not one: it is training, on a weekday of
the athlete's own week (plan item `schedule`), and the plan holds it as a session.

THE ONE MOVE: a commitment is stored ONCE as a rule, and its occurrences are
expanded on READ. An occurrence is never written into a `WeekFile`, which is what
makes "the plan's author cannot edit one" structural rather than guarded —
`put_sessions` has no vocabulary for it.

VOCABULARY RESERVED HERE, following gap 1 ("readiness"), gap 2 ("prediction") and
gap 3 ("response"):

- A commitment is never "planned", "prescribed" or "scheduled". Those words
  belong to the plan author's decisions. It is DECLARED by the athlete and EXPECTED by
  the system.
- An occurrence is never "completed", "missed", "partial" or "modified".
  `CommitmentOccurrence` HAS NO STATUS FIELD, deliberately: a work-from-home day
  is not non-compliance, and ten unauthored verdicts a week would swamp the
  adherence signal the athlete's Claude reads to judge whether the PLAN is executable.
- A commitment never asserts that a session happened. It is an expectation; the
  activity mirror is the only thing that says what occurred (gap 9's rule for the
  post-session record, and the same reasoning).

THE DATED-DECLARATION PATTERN IS GAP 20'S, COPIED DELIBERATELY. Its seam table
hands it over: "a date span, a required free-text reason, ... and a `declared_at`
that never refreshes". A `CommitmentSkip` is that shape. Overlapping skips are
legal and suppression is order-independent (any covering skip suppresses), because
list order mutates on every edit and any rule that reads it is unstable.

WHAT IS DELIBERATELY NOT MODELLED. No RRULE, no monthly, no nth-weekday: "a walk
every first Sunday" is not representable, because a calendar engine is a large,
bug-rich thing to build for a case nobody in the circle has. Time of day is a
MATCHING hint only (`MatchRule.local_time_windows`) and never says when an
occurrence is scheduled — a commitment has no clock position, only a day.

Pure: no session, no ORM, no analytics import, no clock. The clock exclusion is
not decoration — an expander that called `date.today()` could not be tested across
a year boundary.
"""

from __future__ import annotations

import datetime as _dt
import math
from typing import Iterable, Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from traen.enums import SportName
from traen.plan.dates import WEEKDAY_CODES, weekday_code
from traen.swim_load import swim_load

_CFG = ConfigDict(extra="forbid")

_WEEKDAYS = frozenset(WEEKDAY_CODES)

#: How the executed side learns about this commitment.
#:
#: - ``device``: an activity file is expected per occurrence, so the real
#:   `ActivityResult` already carries the real `load_score` and the executed
#:   ledgers are ALREADY correct. Only the forecast needs the declared estimate.
#: - ``none``: no file will ever exist (a physical job, a dog walk with no watch).
#:   It contributes ZERO load everywhere, on purpose — writing a synthetic row for
#:   "nurse shift, 12 h" into CTL would be inventing a measurement, the exact
#:   overclaim gaps 1, 3 and 4 each refused in their own ledger. What it does
#:   contribute is time, visibility, and an honest statement that the system sees
#:   an exposure it cannot quantify.
LoadBasis = Literal["device", "none"]


def _finite(value: float | None, *, field: str, allow_zero: bool = True) -> float | None:
    """Reject NaN, infinity and negatives — the hazard gap 20 already paid for.

    `float` accepts `.nan`, `.inf` and `-1` straight out of ordinary YAML, and gap
    20 found that none of them is benign: a NaN reached
    `resolve_day_availability`'s `min()`, matched no window in the winner lookup,
    and raised `StopIteration` out of `plan_audit` on an otherwise valid macro.

    The hazard is worse here in one respect. `estimated_load` enters a SUM in the
    forecast, so one NaN poisons the whole projected CTL trajectory with a number
    that looks like a number and propagates silently through every day after it.
    """
    if value is None:
        return None
    if not math.isfinite(value):
        raise ValueError(f"{field} must be a real number (got {value!r})")
    if value < 0:
        raise ValueError(f"{field} must be >= 0 (got {value!r})")
    if not allow_zero and value == 0:
        raise ValueError(f"{field} must be > 0")
    return value


class CommitmentSkip(BaseModel):
    """A dated span where the commitment does not occur.

    Gap 20's `AvailabilityWindow` pattern, and its decisions transfer without
    argument:

    - `reason` is REQUIRED, free text, and NOTHING derives from it. A closed
      vocabulary was rejected there after one athlete's record produced six
      different kinds of reason inside two months — and an enum invalid in most
      positions is a trap (gap 2).
    - `declared_at` is stamped once and NEVER refreshed. Writing it only when
      blank let a declaration made today present itself as contemporaneous with a
      week months past, forging the one field that exists to mark a retrofitted
      declaration.
    - A span does NOT respect ISO-week boundaries. Gap 20's census proved the case
      real: one training camp straddled them in both directions.

    A SPAN, not a list of dates: a two-week holiday is one row. Fourteen dates is
    a data-entry trap that reads unusably in every surface.
    """

    model_config = _CFG

    start_date: _dt.date = Field(description="First date the skip covers (inclusive)")
    end_date: _dt.date = Field(description="Last date the skip covers (inclusive)")
    reason: str = Field(
        min_length=1,
        description=(
            "Why the commitment does not happen: 'summer holiday', 'WFH week', "
            "'bike in the shop'. Free text and REQUIRED — nothing derives from it, and "
            "it is what makes a past week readable months later."
        ),
    )
    declared_at: str | None = Field(
        None,
        description=(
            "ISO date this skip was first declared. Minted at write time and preserved "
            "across edits: reads compute on demand, so adding a skip changes what past "
            "weeks look like, and this is what lets a reader tell a contemporaneous "
            "declaration from one retrofitted to explain a week."
        ),
    )

    @model_validator(mode="after")
    def _ordered(self) -> "CommitmentSkip":
        if self.end_date < self.start_date:
            raise ValueError(
                f"skip '{self.reason}': end_date ({self.end_date}) must be >= "
                f"start_date ({self.start_date})"
            )
        return self

    def covers(self, day: _dt.date) -> bool:
        """Whether `day` falls inside this skip (both ends inclusive)."""
        return self.start_date <= day <= self.end_date


class ExpectedExposure(BaseModel):
    """What one occurrence is expected to cost — DECLARED, never fitted.

    Gap 2's decision about `RaceLeg.expected_duration_s` transfers exactly: the
    commute takes 30 minutes because that is how long the ride takes, not because
    a model says so. Nothing here is derived from measured capability.
    """

    model_config = _CFG

    duration_minutes: float = Field(
        description="Expected duration of ONE occurrence, in minutes (one leg, not the day)."
    )
    distance_km: float | None = Field(
        None, description="Expected distance of one occurrence, in km. Optional."
    )
    intensity_zone: int | None = Field(
        None,
        ge=1,
        le=7,
        description="Zone in the athlete's own schema, when the effort has a settled one.",
    )
    estimated_load: float | None = Field(
        None,
        description=(
            "Expected training load (TSS) for ONE occurrence. Used by the forecast for "
            "FUTURE days only — past days already carry the real activity's load_score, "
            "and adding it twice is the double-count this whole design exists to avoid. "
            "None is legitimate and means the forecast contributes nothing for this "
            "commitment rather than guessing. A swim's is kept as declared and not projected: "
            "a swim's load is a flat rate on its minutes."
        ),
    )
    load_basis_note: str | None = Field(
        None,
        description=(
            "How the estimate was arrived at, in the athlete's terms: 'median of 40 "
            "logged commutes', 'Garmin's own number', 'a guess'. Prose, because nothing "
            "derives from it."
        ),
    )

    @field_validator("duration_minutes")
    @classmethod
    def _valid_duration(cls, v: float) -> float:
        return _finite(v, field="expected.duration_minutes")  # type: ignore[return-value]

    @field_validator("distance_km")
    @classmethod
    def _valid_distance(cls, v: float | None) -> float | None:
        return _finite(v, field="expected.distance_km")

    @field_validator("estimated_load")
    @classmethod
    def _valid_load(cls, v: float | None) -> float | None:
        return _finite(v, field="expected.estimated_load")


class LocalTimeWindow(BaseModel):
    """A local clock window an occurrence's activity is expected to start in.

    A MATCHING hint and nothing else. It does not schedule the occurrence and no
    reader may treat it as the time the commitment happens — gap 20 records the
    same limitation from the other side ("an hour budget says nothing about which
    hour"). A window may wrap midnight (`start > end`), which a night shift needs.
    """

    model_config = _CFG

    start: _dt.time = Field(description="Local start of the window, e.g. 07:00")
    end: _dt.time = Field(description="Local end of the window, e.g. 09:00")

    def contains(self, when: _dt.time) -> bool:
        """Whether a local clock time falls in the window. Wraps midnight."""
        if self.start <= self.end:
            return self.start <= when <= self.end
        return when >= self.start or when <= self.end


class MatchRule(BaseModel):
    """How a synced activity is recognised as this commitment's, at READ time.

    Attribution exists for exactly three jobs and the rule is not built past them:
    keeping commutes out of prescribed-session matching, computing the realisation
    rate, and splitting the dose.

    NEVER STORED ON `ActivityResult`. That row is deleted and re-inserted by every
    transform — the failure that stranded gap 1's `peak:{ActivityResult.id}:…`
    evidence keys on 2026-07-31, and the reason gap 9's record keys on
    `raw_activity_id`. Attribution is computed; only the athlete's OVERRIDE is
    stored, and it keys on `raw_activity_id`.

    The result carries a stated BASIS (`matched_on`), never a confidence number: a
    list of the predicates that fired is inspectable, and a 0.82 is not.
    """

    model_config = _CFG

    duration_minutes_min: float = Field(description="Inclusive lower bound on activity duration.")
    duration_minutes_max: float = Field(description="Inclusive upper bound on activity duration.")
    distance_km_min: float | None = Field(None, description="Inclusive lower bound on distance.")
    distance_km_max: float | None = Field(None, description="Inclusive upper bound on distance.")
    local_time_windows: list[LocalTimeWindow] = Field(
        default_factory=list,
        description=(
            "Local clock windows the activity is expected to start in, e.g. 07:00-09:00 "
            "and 16:00-18:30 for a two-leg commute. Empty means the predicate does not "
            "participate — an absent constraint never narrows a match."
        ),
    )

    @field_validator("duration_minutes_min", "duration_minutes_max")
    @classmethod
    def _valid_duration(cls, v: float) -> float:
        return _finite(v, field="match_rule duration bound")  # type: ignore[return-value]

    @field_validator("distance_km_min", "distance_km_max")
    @classmethod
    def _valid_distance(cls, v: float | None) -> float | None:
        return _finite(v, field="match_rule distance bound")

    @model_validator(mode="after")
    def _ordered(self) -> "MatchRule":
        if self.duration_minutes_max < self.duration_minutes_min:
            raise ValueError(
                "match_rule: duration_minutes_max must be >= duration_minutes_min "
                f"({self.duration_minutes_max} < {self.duration_minutes_min})"
            )
        lo, hi = self.distance_km_min, self.distance_km_max
        if lo is not None and hi is not None and hi < lo:
            raise ValueError(
                f"match_rule: distance_km_max must be >= distance_km_min ({hi} < {lo})"
            )
        return self


class Recurrence(BaseModel):
    """Which days the commitment happens on, how often, and where it does not.

    No RRULE, no monthly, no nth-weekday — see the module docstring. If "first
    Sunday of the month" is ever needed it is a separate change with its own test
    surface, not a field added here.
    """

    model_config = _CFG

    days: list[str] = Field(
        description="Weekdays it happens on: any of mon, tue, wed, thu, fri, sat, sun.",
    )
    times_per_day: int = Field(
        1,
        ge=1,
        description="Occurrences per covered day. A two-leg commute is 2.",
    )
    skips: list[CommitmentSkip] = Field(
        default_factory=list,
        description=(
            "Dated spans where it does not happen. Overlapping skips are LEGAL and "
            "resolution is order-independent — any covering skip suppresses — because "
            "list order mutates on every edit and a rule that reads it is unstable."
        ),
    )

    @field_validator("days")
    @classmethod
    def _valid_days(cls, v: list[str]) -> list[str]:
        bad = sorted(set(v) - _WEEKDAYS)
        if bad:
            raise ValueError(
                f"recurrence.days contains unknown weekdays: {bad}. "
                f"Allowed: {sorted(_WEEKDAYS)}"
            )
        if not v:
            raise ValueError("recurrence.days must name at least one weekday")
        # Deduplicated and canonically ordered so two equivalent declarations
        # expand identically; a repeated weekday is a typo, not a doubling.
        return [d for d in WEEKDAY_CODES if d in set(v)]


class StandingCommitment(BaseModel):
    """One declared standing commitment.

    ITS ID IS MINTED ONCE AND NEVER RECOVERED FROM A NATURAL KEY. Gap 20 keys an
    `AvailabilityWindow` on `(span, casefolded reason)` and says why that is
    affordable there specifically — "nothing persists a citation to a window id" —
    and warns: "do not copy this key to an entity that is cited". A commitment id
    IS cited, by `activity_commitment_overrides.commitment_id`. The natural key
    costs nothing to skip here, because a commitment is written one at a time
    through its own athlete-owned path rather than as part of a whole-document
    resubmission, so the pressure that forced gap 20's key does not exist.

    ENDED, NEVER DELETED. `active_to` retires one. A job change ends one commute
    and begins another, and the ended row must survive: it is the only thing that
    explains last spring's bike volume to gap 3's dose module reading a window
    from March.
    """

    model_config = _CFG

    id: str | None = Field(
        None,
        pattern=r"^c_[0-9a-f]{10}$",
        description="Stable commitment id ('c_' + 10 hex). Minted at write; never edit.",
    )
    label: str = Field(
        min_length=1,
        description="What it is, in the athlete's terms: 'Bike commute', 'Dog walk'.",
    )
    sport: SportName = Field(
        description="run | bike | swim | strength | other — PlannedSession's own vocabulary."
    )
    active_from: _dt.date = Field(description="First date this commitment stands (inclusive).")
    active_to: _dt.date | None = Field(
        None,
        description=(
            "Last date it stands (inclusive). None means still standing. Setting it is "
            "how a commitment is RETIRED — the row is never deleted, because it is the "
            "record of what was standing when."
        ),
    )
    recurrence: Recurrence = Field(description="Which days, how many per day, and the skips.")
    expected: ExpectedExposure = Field(description="What one occurrence is expected to cost.")
    load_basis: LoadBasis = Field(
        description=(
            "device = an activity file is expected, so the executed ledgers already carry "
            "the real load and only the forecast needs the estimate. "
            "none = no file will ever exist; it contributes ZERO load everywhere."
        )
    )
    consumes_availability: bool = Field(
        description=(
            "Whether this counts against the time the athlete has for training on a day "
            "(plan item `schedule`). REQUIRED, with NO DEFAULT, because two athletes answer "
            "differently for the same-looking commitment and a wrong answer makes that day's "
            "count wrong in a way nobody notices. A COMMUTE is usually false — the alternative "
            "to riding is the train, not training, so the hour was never training time. A CLUB "
            "RIDE is no commitment: it is a `fixed` entry of the athlete's week, planned as a "
            "session, and held as both it would count twice."
        )
    )
    match_rule: MatchRule | None = Field(
        None,
        description=(
            "How a synced activity is recognised as this commitment's. Required when "
            "load_basis='device' (without it nothing can be attributed, so the realisation "
            "rate and the dose split have no input); meaningless when load_basis='none'."
        ),
    )
    note: str | None = Field(None, description="Optional context.")
    declared_at: str | None = Field(
        None,
        description=(
            "ISO date this commitment was first declared. Minted with the id and NEVER "
            "refreshed — reads compute on demand, so a commitment declared today changes "
            "what past weeks look like, and this is what marks a retrofitted declaration."
        ),
    )

    @model_validator(mode="after")
    def _coherent(self) -> "StandingCommitment":
        if self.active_to is not None and self.active_to < self.active_from:
            raise ValueError(
                f"commitment '{self.label}': active_to ({self.active_to}) must be >= "
                f"active_from ({self.active_from})"
            )
        if self.load_basis == "device" and self.match_rule is None:
            raise ValueError(
                f"commitment '{self.label}': load_basis='device' requires a match_rule — "
                "without one no activity can be attributed, so the realisation rate and "
                "the dose split have nothing to read."
            )
        if self.load_basis == "none" and self.match_rule is not None:
            raise ValueError(
                f"commitment '{self.label}': load_basis='none' means no activity file "
                "will ever exist, so a match_rule would match nothing. Drop it."
            )
        if self.load_basis == "none" and self.expected.estimated_load is not None:
            raise ValueError(
                f"commitment '{self.label}': load_basis='none' contributes zero load "
                "everywhere, so an estimated_load would be a number nothing may use. "
                "Declare the duration instead."
            )
        return self

    def stands_on(self, day: _dt.date) -> bool:
        """Whether the commitment is active on `day` (ignores recurrence and skips)."""
        if day < self.active_from:
            return False
        return self.active_to is None or day <= self.active_to


class CommitmentOccurrence(BaseModel):
    """One expected occurrence, on one date.

    IT HAS NO STATUS FIELD AND NEVER WILL. It cannot be completed, missed, partial
    or modified, it never enters `traen.analytics.execution`'s verdict machinery,
    and it never appears in a `WeekExecutionReport`. Two sufficient reasons: a
    work-from-home day is not non-compliance, and ten unauthored verdicts a week
    would dilute the one adherence number the athlete's Claude reads to judge whether the
    PLAN is executable. What replaces a verdict is the realisation rate — an
    observation about the DECLARATION, offered so the athlete can correct it.
    """

    model_config = _CFG

    commitment_id: str | None = Field(None, description="The commitment this came from.")
    label: str = Field(description="The commitment's label, carried for rendering.")
    sport: str = Field(description="run | bike | swim | strength | other")
    day: _dt.date = Field(description="The date it is expected on.")
    ordinal: int = Field(
        ge=1,
        description="Which occurrence of the day this is, 1..times_per_day. Not a clock position.",
    )
    duration_minutes: float = Field(description="Expected minutes for this one occurrence.")
    distance_km: float | None = Field(None, description="Expected km for this one occurrence.")
    estimated_load: float | None = Field(
        None,
        description=(
            "Expected TSS for this occurrence, or None. Always None when "
            "load_basis='none' — that basis contributes zero load everywhere. A swim's "
            "on 'device' is the flat rate on its minutes."
        ),
    )
    load_basis: LoadBasis = Field(description="device | none — see StandingCommitment.load_basis.")
    consumes_availability: bool = Field(
        description="Whether these minutes count against the athlete's time for training that day."
    )


def _daterange(start: _dt.date, end: _dt.date) -> Iterable[_dt.date]:
    day = start
    while day <= end:
        yield day
        day += _dt.timedelta(days=1)


def projected_load(commitment: StandingCommitment) -> float | None:
    """The load ONE future occurrence projects, the one figure every reader of an occurrence sums.

    ``none`` contributes zero load everywhere (None here). A swim on ``device`` is the flat
    rate on its declared minutes, as its recording will be (``traen/swim_load.py``; WORKLOG
    D146), whatever ``expected.estimated_load`` was declared, which stays stored. Any other
    sport is that declared estimate.
    """
    if commitment.load_basis != "device":
        return None
    if commitment.sport == "swim":
        return swim_load(commitment.expected.duration_minutes * 60.0)
    return commitment.expected.estimated_load


def expand_occurrences(
    commitments: Sequence[StandingCommitment],
    *,
    start: _dt.date,
    end: _dt.date,
    unavailable_sports_by_day: Mapping[_dt.date, Iterable[str]],
) -> list[CommitmentOccurrence]:
    """Every expected occurrence in `[start, end]`, both ends inclusive.

    SUPPRESSION HAS EXACTLY TWO SOURCES, and both are DECLARATIONS rather than
    inferences:

    1. A `CommitmentSkip` covering the date.
    2. A stretch of days in the athlete's own week that closes this sport on the
       date (gap 20's availability window). A closed pool means the swim with the
       kids does not happen; a bike in the shop means no bike commute.

    A STRETCH WITH NO TIME AT ALL DOES NOT SUPPRESS ANYTHING, and the reason is gap
    20's own: "a closure does not zero the day's hours", and nothing in that model is
    inferred. 0 minutes is a statement about TRAINING time, and a commute that does
    not consume the training time is outside it entirely. Reading "no training time"
    as "no commute" is exactly the inference gap 20 refused when it declined to
    derive windows from adherence.

    `unavailable_sports_by_day` IS REQUIRED AND HAS NO DEFAULT even though an
    empty mapping is legal. The caller computes it from the plan store
    (`traen.analytics.commitment_view`, through `traen.plan.items_read.closed_sports`),
    and this module reads no store — gap 20's decisions warn that a third input to
    availability precedence is "the signal to stop", so the composition happens at the
    caller. Making the parameter
    required turns "the caller forgot" into a TypeError rather than silently
    missing suppression.

    Ordering is `(day, commitment id, ordinal)` — deterministic and independent of
    the order `commitments` arrives in, because list order mutates on every edit.
    """
    out: list[CommitmentOccurrence] = []
    for day in _daterange(start, end):
        weekday = weekday_code(day)
        unavailable = set(unavailable_sports_by_day.get(day) or ())
        for c in commitments:
            if weekday not in c.recurrence.days:
                continue
            if not c.stands_on(day):
                continue
            if any(skip.covers(day) for skip in c.recurrence.skips):
                continue
            if c.sport in unavailable:
                continue
            for ordinal in range(1, c.recurrence.times_per_day + 1):
                out.append(
                    CommitmentOccurrence(
                        commitment_id=c.id,
                        label=c.label,
                        sport=c.sport,
                        day=day,
                        ordinal=ordinal,
                        duration_minutes=c.expected.duration_minutes,
                        distance_km=c.expected.distance_km,
                        # `none` contributes zero load everywhere. Enforced here as
                        # well as at the model, so no expansion path can leak one.
                        estimated_load=projected_load(c),
                        load_basis=c.load_basis,
                        consumes_availability=c.consumes_availability,
                    )
                )
    out.sort(key=lambda o: (o.day, o.commitment_id or "", o.ordinal))
    return out


def briefing_line(
    commitment: StandingCommitment, *, realised: str | None = None
) -> str:
    """ONE commitment on one line, as `traen commitments` lists it. Three or more days in a
    row read as a range ("mon-fri"); other days are listed ("mon,wed,fri"). The caller
    supplies `realised` (the realisation rate) because that is a database read and this
    module is pure.
    """
    r = commitment.recurrence
    consecutive = WEEKDAY_CODES.index(r.days[-1]) - WEEKDAY_CODES.index(r.days[0]) == len(r.days) - 1
    days = "-".join((r.days[0], r.days[-1])) if len(r.days) > 2 and consecutive else ",".join(r.days)
    per_day = f" x {r.times_per_day}/day" if r.times_per_day > 1 else ""
    parts = [f"{commitment.label} · {days}{per_day}"]

    e = commitment.expected
    day_factor = r.times_per_day
    if e.distance_km:
        parts.append(f"{e.distance_km * day_factor:g} km/day")
    parts.append(f"~{e.duration_minutes * day_factor:g} min/day")
    if e.intensity_zone is not None:
        parts.append(f"Z{e.intensity_zone}")
    if (load := projected_load(commitment)) is not None:
        parts.append(f"~{load * day_factor:g} TSS/day")
    elif commitment.load_basis == "none":
        parts.append("no load recorded (no activity file)")
    parts.append(
        "inside the training-time budget"
        if commitment.consumes_availability
        else "outside the training-time budget"
    )
    if realised:
        parts.append(realised)
    return " · ".join(parts)
