"""The athlete's shoes, what each recorded run's shoe is, and how far each shoe has run (WP45, D108).

Every function takes the caller's session and runs inside its athlete's scope: row-level security scopes every
read and write, so no query names an athlete. Which run WANTS which shoe is ``traen.shoes.rules``.

**What a recorded run's shoe is** (:func:`run_shoes`), derived when read and never stored on the activity row,
which a retransform rebuilds:

1. the athlete's own choice on that activity (``ActivityShoe``, keyed by the provider's activity). A choice made
   on a self-report follows the device recording that supersedes it: it is read through
   ``RawActivity.superseded_by``, so the sync path writes nothing. A choice on the recording itself wins over
   one left on its self-report. A cleared choice (NULL) is the athlete's word "no shoe", and wins too;
2. else the shoe of the planned session the run is matched to (``ActivityResult.planned_session_id``, resolved
   through ``plan_sessions_for_links``), and who chose it: ``SESSION_JOB`` is a pick the
   athlete has not confirmed, which a screen says. A job pick counts only while the session's content is
   the one it was picked from (:func:`_applies`; a screen also asks for the present shoes, :func:`_shown`),
   and not once a re-pick found no shoe for it (:func:`found_none`: hidden on a screen, so no shoe for the
   run either); a past or done session's content cannot change, so a run of the past keeps its job-picked
   shoe. Two runs matched to one session both take its shoe. A session's shoe applies only while the shoe
   was not retired on or before the run's day (the athlete's calendar); a run after that has no shoe. The
   athlete's own choice (1) stands whatever the shoe's state;
3. else none.

**Distance** (science pre-review "Should change 1", an engineering choice): a shoe's distance is its
``starting_km`` plus the recorded ``distance_km`` of every live run (``sport_type`` RUN: every Garmin type
``GARMIN_TYPE_MAP`` maps to RUN, treadmill and trail included, and the manual run) whose derived shoe it is and
whose day on the athlete's calendar is on or after the shoe's ``counts_from``. Each run once: a superseded
self-report has no result row, so it is never summed beside its recording. A self-report KEPT beside a
recording of its sport (a pair ``traen.analytics.sync_health.kept_overlaps`` returns: perhaps one run counted
twice) adds 0 km to every shoe and to the kilometres with no shoe, and is counted in ``possible_double_runs``;
the recording counts. Once the athlete confirms the pair distinct (``confirmed_distinct``), both count. The pairs
are re-derived from the live rows, never from the recording's ``manual_overlap_kept`` anomaly, which goes
stale. A run with no distance adds 0 km and
is counted in ``no_distance_runs`` (a ticked planned run carries none). No treadmill correction: the athlete
corrects drift by editing ``starting_km``. Walks and hikes are not runs and never count. **Kilometres in runs
with no shoe** are the same sum over runs with no derived shoe, dated on or after the athlete's earliest
``counts_from``.

**Never deleted.** A shoe is retired; a planned session's shoe and an activity's shoe are settings, updated in
place, and clearing one stores NULL. A refusal is a :class:`ShoeRefusal` with its HTTP status and one sentence;
another athlete's shoe, session or activity is simply not found (row-level security, and the athlete-carrying
foreign keys of ``traen.db.shoe_models``).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import uuid
from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

import traen.shoes.rules as rules
from traen.analytics.sync_health import kept_overlaps
from traen.db.coach_models import PlanSession
from traen.db.models import ActivityResult, RawActivity
from traen.db.shoe_models import ActivityShoe, SessionShoe, Shoe, ShoePin
from traen.enums import ShoeType, SportType
from traen.plan.match_source import plan_sessions_for_links
from traen.refusal import Refused
from traen.schemas.shoes import KindOffer, KindRow, ShoeList, ShoeOption, ShoeSaved, ShoeView
from traen.schemas.storable import StorableBody
from traen.shoes.rules import RuleRow, ShoeCandidate, warning_sentence
from traen.timezone import athlete_day, athlete_today, utc_bounds_for_local_days

#: The largest distance a shoe's figures may carry: a bound on the input, far past any shoe.
MAX_KM = 100_000.0

#: The sentences a refused pin answers with (:func:`set_pin`), scanned with the table's words
#: (``tests/traen/test_shoe_wording.py``).
NO_SUCH_KIND = "traen has no such kind of run."
TEST_NOT_PINNED = "A test keeps the shoe of your last test, so it cannot be set here."
RETIRED_NOT_PINNED = "That shoe is retired: bring it back before you set it for a kind of run."


class ShoeRefusal(Refused):
    """A shoe write refused: ``code`` says which refusal (the app gives it its HTTP status,
    ``traen.app.refusals``), the message is one sentence the athlete can read."""

    def __init__(self, code: str, sentence: str) -> None:
        super().__init__(sentence, code=code)


class ShoeSource(StrEnum):
    """Where a recorded run's shoe came from (:func:`run_shoes`)."""

    ATHLETE = "athlete"  # the athlete's own choice on the activity
    SESSION_ATHLETE = "session_athlete"  # the matched planned session's shoe, set by the athlete
    SESSION_JOB = "session_job"  # the matched planned session's shoe, picked by the job: "not confirmed"


ShoeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class NewShoe(StorableBody):
    """A shoe the athlete adds. ``warn_at_km`` has no default: traen suggests no number (E-S51)."""

    model_config = ConfigDict(extra="forbid")

    name: ShoeName
    shoe_type: ShoeType
    starting_km: float = Field(default=0.0, ge=0, le=MAX_KM)
    #: A whole number of km, printed as entered in the warning; a fractional value is refused.
    warn_at_km: int | None = Field(default=None, gt=0, le=MAX_KM)
    first_choice: bool = False


class ShoeChanges(StorableBody):
    """A change to one shoe: a field left out is kept; ``warn_at_km: null`` clears the limit. ``retired`` true
    retires the shoe (and takes its first-choice mark), false brings it back."""

    model_config = ConfigDict(extra="forbid")

    name: ShoeName | None = None
    shoe_type: ShoeType | None = None
    starting_km: float | None = Field(default=None, ge=0, le=MAX_KM)
    warn_at_km: int | None = Field(default=None, gt=0, le=MAX_KM)
    first_choice: bool | None = None
    retired: bool | None = None

    @model_validator(mode="after")
    def _only_the_limit_clears(self) -> ShoeChanges:
        cleared = [name for name in self.model_fields_set if name != "warn_at_km" and getattr(self, name) is None]
        if cleared:
            raise ValueError(f"{', '.join(sorted(cleared))} cannot be cleared")
        return self


class RunShoe(BaseModel):
    """One live recorded run and its derived shoe (the module docstring's order)."""

    activity_key: str
    provider: str
    #: The run's day on the athlete's calendar.
    day: dt.date
    started_at: dt.datetime
    distance_km: float | None
    #: The ``s_`` id of the planned session it is matched to, or None.
    session_id: str | None
    shoe_id: uuid.UUID | None
    source: ShoeSource | None


class ShoeDistance(BaseModel):
    """How far one shoe has run: ``km`` includes its ``starting_km``."""

    km: float
    runs: int
    no_distance_runs: int


class ShoeTotals(BaseModel):
    """Every shoe's distance, and the same sum over runs with no shoe."""

    shoes: dict[uuid.UUID, ShoeDistance]
    unassigned_km: float
    unassigned_runs: int
    unassigned_no_distance_runs: int
    #: Self-reports kept beside a recording of their sport (perhaps the same run twice) and not confirmed
    #: distinct: each added 0 km anywhere, and is counted here instead.
    possible_double_runs: int
    #: The runs summed in ``unassigned_km``, in the order read: the list Profile offers a shoe for each of.
    unassigned: list[RunShoe]


def session_content_hash(session: PlanSession) -> str:
    """A hash of the planned session's content a pick is made from (sport, title, purpose, prescription), so a
    later change to the session shows as a different hash."""
    content = {"sport": session.sport, "title": session.title, "purpose": session.purpose,
               "prescription": session.prescription}
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _applies(pick: SessionShoe, session: PlanSession) -> bool:
    """Whether a stored pick is the session's shoe: the athlete's always; the job's only while the session's
    content is the content it was picked from (a pick made for what the session used to be says nothing about
    what it is now). A stale job pick is kept, never deleted, until the job picks again."""
    return pick.chosen_by == "athlete" or pick.content_hash == session_content_hash(session)


def shoes_fingerprint_of(shoes: Iterable[Shoe], pins: Iterable[ShoePin] = ()) -> str:
    """A hash of what a pick is made from besides the session: the rules' version (``rules.RULES_VERSION``), the
    athlete's ACTIVE shoes among ``shoes``, each one's id, type and first-choice mark (never its kilometres), and
    the athlete's OPEN pins among ``pins`` (WP46 PR 2), each one's kind and shoe. A job pick stores the one it was
    made from (``SessionShoe.shoes_hash``, ``traen.shoes.pick_job``), so setting, replacing or ending a pin
    re-makes the unconfirmed job picks with no model call. With no open pin the hash is exactly PR 1's, so the
    pins' arrival hides no pick. The rules' version and the pins are here and never in
    :func:`session_content_hash`, through which a done run's distance is read (:func:`_applies`): they re-make the
    picks of runs to come and move no run's kilometres."""
    rows = sorted((str(shoe.id), ShoeType(shoe.shoe_type).value, bool(shoe.first_choice))
                  for shoe in shoes if shoe.retired_at is None)
    content: dict = {"rules": rules.RULES_VERSION, "shoes": rows}
    open_pins = sorted((pin.rule_row, str(pin.shoe_id)) for pin in pins if pin.ended_at is None)
    if open_pins:
        content["pins"] = open_pins
    return hashlib.sha256(json.dumps(content).encode("utf-8")).hexdigest()


def found_none(fingerprint: str) -> str:
    """The ``shoes_hash`` a job pick keeps when the sweep re-picked it over the shoes of ``fingerprint`` and found
    no shoe: never equal to a fingerprint, so the pick is not shown (:func:`_shown`), and the sweep does not try
    the same shoes again (``traen.shoes.pick_job``)."""
    return f"{_FOUND_NONE}{fingerprint}"


_FOUND_NONE = "none:"


def _found_none(pick: SessionShoe) -> bool:
    """Whether a job pick was re-picked and found no shoe (:func:`found_none`): it is no pick, on a screen and
    for a run's distance (:func:`run_shoes`). The mark is written only for a run not yet done, so reading it as
    no pick moves no kilometres a screen ever showed."""
    return pick.chosen_by == "job" and (pick.shoes_hash or "").startswith(_FOUND_NONE)


def shoes_fingerprint(db: Session) -> str:
    """:func:`shoes_fingerprint_of` the athlete's shoes and pins, read here."""
    return shoes_fingerprint_of(db.execute(select(Shoe)).scalars(), read_pins(db))


def read_pins(db: Session) -> list[ShoePin]:
    """Every pin of the athlete's, open and ended (the ended ones are the card's history), oldest first."""
    return list(db.execute(select(ShoePin).order_by(ShoePin.set_at, ShoePin.id)).scalars())


def open_pins(pins: Iterable[ShoePin]) -> dict[RuleRow, uuid.UUID]:
    """The open pins among ``pins``, kind -> shoe, as ``rules.shoe_for_kind`` takes them. A stored kind this code
    no longer knows is passed over, never raised on."""
    return {RuleRow(pin.rule_row): pin.shoe_id for pin in pins
            if pin.ended_at is None and pin.rule_row in _KINDS}


#: Every stored kind value a pick or a pin can name, the ``only_shoe`` marker aside.
_KINDS = frozenset(row.value for row in RuleRow if row is not RuleRow.ONLY_SHOE)


def _kind(pick: SessionShoe, session: PlanSession) -> RuleRow | None:
    """The kind of run stored on a pick, while it was read for the session's present content; else None."""
    if pick.rule_row in _KINDS and pick.content_hash == session_content_hash(session):
        return RuleRow(pick.rule_row)
    return None


def _shown(pick: SessionShoe, session: PlanSession, fingerprint: str) -> bool:
    """Whether a screen shows a stored pick: the athlete's always; the job's only while it is current, made from
    the session's present content AND the present fingerprint (the rules' version and the athlete's present
    shoes). Until the job has picked again, a stale job
    pick reads as no pick; the row is kept, never deleted. (A matched run reads :func:`_applies`, content only:
    a past or done session's content cannot change, and a later shoe change never moves a run's kilometres.)"""
    return pick.chosen_by == "athlete" or (_applies(pick, session) and pick.shoes_hash == fingerprint)


def shown_session_picks(
    db: Session, session_ids: Iterable[str], *, shoes: Iterable[Shoe], pins: Iterable[ShoePin],
) -> dict[str, tuple[SessionShoe, RuleRow | None]]:
    """The shoe each of a page's planned sessions shows (:func:`_shown`), in ONE statement (each pick with its
    session), by session id, each with the kind read for the session's present content (or None); a session
    with no shown pick is left out. ``shoes`` and ``pins`` are the athlete's, which the page already read, from
    which the present fingerprint is taken, so the page reads nothing more for it."""
    ids = set(session_ids)
    if not ids:
        return {}
    fingerprint = shoes_fingerprint_of(shoes, pins)
    return {pick.session_id: (pick, _kind(pick, session)) for pick, session in db.execute(
        select(SessionShoe, PlanSession).join(PlanSession, PlanSession.id == SessionShoe.session_id)
        .where(SessionShoe.session_id.in_(ids))).all()
        if _shown(pick, session, fingerprint)}


# ── what a recorded run's shoe is ───────────────────────────────────────────


def session_picks(db: Session, session_ids: Iterable[str]) -> dict[str, SessionShoe]:
    """The shoe row of each planned session in ``session_ids`` that has one, by session id, unfiltered: the read
    of :func:`run_shoes`, which applies :func:`_applies` itself. A page reads :func:`shown_session_picks`."""
    ids = set(session_ids)
    if not ids:
        return {}
    return {pick.session_id: pick for pick in db.execute(
        select(SessionShoe).where(SessionShoe.session_id.in_(ids))).scalars()}


def run_shoes(
    db: Session, *, keys: Iterable[str] | None = None, since: dt.date | None = None,
    session_ids: Iterable[str] | None = None,
) -> list[RunShoe]:
    """Every live recorded run with its derived shoe (the module docstring); only those with a provider activity
    id in ``keys``, dated on or after ``since`` on the athlete's calendar, and matched to a planned session in
    ``session_ids``, when given (a page reads the runs it shows, :func:`last_test_shoe` its protocol's tests).
    Every read after the first is bounded by the runs it found."""
    query = (
        select(ActivityResult.started_at, ActivityResult.distance_km, ActivityResult.planned_session_id,
               RawActivity.provider, RawActivity.provider_activity_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(ActivityResult.sport_type == SportType.RUN)
    )
    if keys is not None:
        query = query.where(RawActivity.provider_activity_id.in_(set(keys)))
    if since is not None:
        query = query.where(ActivityResult.started_at >= utc_bounds_for_local_days(since, since)[0])
    if session_ids is not None:
        query = query.where(ActivityResult.planned_session_id.in_(set(session_ids)))
    rows = db.execute(query).all()
    if not rows:
        return []
    run_keys = {row.provider_activity_id for row in rows}
    # A self-report's choice follows the recording that superseded it (``superseded_by`` holds its key).
    reports = db.execute(
        select(RawActivity.provider_activity_id, RawActivity.superseded_by)
        .where(RawActivity.provider == "manual", RawActivity.superseded_by.in_(run_keys))
    ).all()
    choices = {(c.provider, c.provider_activity_id): c for c in db.execute(
        select(ActivityShoe).where(ActivityShoe.provider_activity_id.in_(run_keys | {key for key, _ in reports}))
    ).scalars()}
    left_on_report: dict[str, list[ActivityShoe]] = {}
    for key, recording in reports:
        if ("manual", key) in choices:
            left_on_report.setdefault(recording, []).append(choices[("manual", key)])
    sessions = plan_sessions_for_links(db, [row.planned_session_id for row in rows])
    picks = session_picks(db, {s.id for s in sessions.values()})
    # The athlete-calendar day each retired shoe was retired: a session's shoe stops there.
    retired_on = {
        shoe_id: athlete_day(retired_at)
        for shoe_id, retired_at in db.execute(
            select(Shoe.id, Shoe.retired_at).where(Shoe.retired_at.is_not(None))
        ).all()
    }

    runs: list[RunShoe] = []
    for started_at, distance_km, link, provider, key in rows:
        day = athlete_day(started_at)
        session = sessions.get(link) if link else None
        choice = choices.get((provider, key))
        if choice is None and provider != "manual" and key in left_on_report:
            choice = max(left_on_report[key], key=lambda c: c.chosen_at)
        shoe_id: uuid.UUID | None = None
        source: ShoeSource | None = None
        if choice is not None:
            shoe_id, source = choice.shoe_id, ShoeSource.ATHLETE
        elif (
            session is not None and (pick := picks.get(session.id)) is not None and pick.shoe_id is not None
            and _applies(pick, session) and not _found_none(pick)
            and (pick.shoe_id not in retired_on or retired_on[pick.shoe_id] > day)
        ):
            shoe_id = pick.shoe_id
            source = ShoeSource.SESSION_JOB if pick.chosen_by == "job" else ShoeSource.SESSION_ATHLETE
        runs.append(RunShoe(
            activity_key=key, provider=provider, day=day, started_at=started_at,
            distance_km=distance_km, session_id=session.id if session is not None else None,
            shoe_id=shoe_id, source=source,
        ))
    return runs


def shoe_totals(
    db: Session, *, shoes: Iterable[Shoe] | None = None, runs: Iterable[RunShoe] | None = None,
) -> ShoeTotals:
    """How far each shoe has run, and the kilometres in runs with no shoe (the module docstring). Only the runs
    from the earliest ``counts_from`` on are read, the only ones that count. With ``shoes``, only those shoes
    are summed, from their own earliest day: their distances are whole, the kilometres with no shoe are not.
    ``runs`` are every run as :func:`run_shoes` read them, for a caller that reads them anyway."""
    shoes = list(db.execute(select(Shoe)).scalars()) if shoes is None else list(shoes)
    totals = {shoe.id: ShoeDistance(km=shoe.starting_km, runs=0, no_distance_runs=0) for shoe in shoes}
    counts_from = {shoe.id: shoe.counts_from for shoe in shoes}
    earliest = min(counts_from.values(), default=None)
    unassigned_km, unassigned_runs, unassigned_blank = 0.0, 0, 0
    if earliest is None:
        runs = []
    else:
        runs = run_shoes(db, since=earliest) if runs is None else [run for run in runs if run.day >= earliest]
    # A self-report kept beside a recording of its sport adds nothing: the recording counts (module docstring).
    kept: set[str] = set()
    if earliest is not None and runs:
        kept = {
            pair.report_key
            for pair in kept_overlaps(db, start=earliest, end=max(run.day for run in runs))
            if pair.sport == SportType.RUN.value
        }
    doubles = 0
    unassigned: list[RunShoe] = []
    for run in runs:
        if run.provider == "manual" and run.activity_key in kept:
            doubles += 1
            continue
        if run.shoe_id is not None and run.shoe_id in totals:
            if run.day < counts_from[run.shoe_id]:
                continue
            total = totals[run.shoe_id]
            total.runs += 1
            if run.distance_km:
                total.km += run.distance_km
            else:
                total.no_distance_runs += 1
        elif earliest is not None and run.day >= earliest:
            unassigned.append(run)
            unassigned_runs += 1
            if run.distance_km:
                unassigned_km += run.distance_km
            else:
                unassigned_blank += 1
    return ShoeTotals(shoes=totals, unassigned_km=unassigned_km, unassigned_runs=unassigned_runs,
                      unassigned_no_distance_runs=unassigned_blank, possible_double_runs=doubles,
                      unassigned=unassigned)


def last_test_shoe(db: Session, protocol_id: str, *, before: dt.date) -> uuid.UUID | None:
    """The derived shoe of the athlete's last recorded test of ``protocol_id`` dated before ``before``: what
    the ``test`` row keeps (``traen.shoes.rules``). Only a shoe the athlete chose or confirmed counts (the
    activity's own choice, or a session shoe the athlete set), so an unconfirmed pick never carries itself
    forward. None with no such test, or when that test had no such shoe. The protocol's test sessions are found
    first, so only the runs matched to them are read: the sweep asks again every round while a planned test has
    no shoe kept."""
    general = PlanSession.prescription["general_info"]
    sessions = db.scalars(select(PlanSession.id).where(
        general["workout_type"].as_string() == "test", general["test_protocol_id"].as_string() == protocol_id,
    )).all()
    tests = [run for run in run_shoes(db, session_ids=sessions) if run.day < before] if sessions else []
    if not tests:
        return None
    last = max(tests, key=lambda run: run.started_at)
    return last.shoe_id if last.source in (ShoeSource.ATHLETE, ShoeSource.SESSION_ATHLETE) else None


def active_candidates(db: Session) -> list[ShoeCandidate]:
    """The athlete's active shoes as ``pick_shoe`` takes them, each with its distance for the tie rule."""
    totals = shoe_totals(db).shoes
    return [
        ShoeCandidate(id=shoe.id, shoe_type=shoe.shoe_type, first_choice=shoe.first_choice, km=totals[shoe.id].km)
        for shoe in db.execute(select(Shoe).where(Shoe.retired_at.is_(None))).scalars()
    ]


# ── the athlete's shoes ─────────────────────────────────────────────────────


def _view(shoe: Shoe, distance: ShoeDistance) -> ShoeView:
    km = round(distance.km, 1)
    return ShoeView(
        id=shoe.id, name=shoe.name, shoe_type=shoe.shoe_type, starting_km=shoe.starting_km,
        warn_at_km=shoe.warn_at_km, first_choice=shoe.first_choice, counts_from=shoe.counts_from,
        retired=shoe.retired_at is not None, km=km, runs=distance.runs, no_distance_runs=distance.no_distance_runs,
        warning=warning_sentence(shoe.name, warn_at_km=shoe.warn_at_km, km=distance.km),
    )


def list_shoes(db: Session) -> ShoeList:
    """Every shoe, active first then in the order added, with its distance; the kilometres with no shoe; and the
    table "Which shoe for which run" (:func:`kind_table`). With no shoe, no pin is read."""
    totals = shoe_totals(db)
    shoes = list(db.execute(
        select(Shoe).order_by(Shoe.retired_at.is_not(None), Shoe.created_at, Shoe.id)
    ).scalars())
    return ShoeList(
        shoes=[_view(shoe, totals.shoes[shoe.id]) for shoe in shoes],
        unassigned_km=round(totals.unassigned_km, 1), unassigned_runs=totals.unassigned_runs,
        unassigned_no_distance_runs=totals.unassigned_no_distance_runs,
        possible_double_runs=totals.possible_double_runs,
        table=kind_table(shoes, totals, read_pins(db)) if shoes else [],
    )


def saved_view(db: Session, shoe_id: uuid.UUID) -> ShoeSaved:
    """One shoe just added or changed, with its distance and the table as it now stands; :class:`ShoeRefusal`
    ``NO_SUCH_SHOE`` when the athlete has no such shoe."""
    _shoe(db, shoe_id)
    listing = list_shoes(db)
    view = next(view for view in listing.shoes if view.id == shoe_id)
    return ShoeSaved(**view.model_dump(), table=listing.table)


def _option(shoe: Shoe) -> ShoeOption:
    return ShoeOption(id=shoe.id, name=shoe.name, shoe_type=shoe.shoe_type,
                      word=rules.SHOE_TYPE_WORDS[shoe.shoe_type], retired=shoe.retired_at is not None)


def kind_table(shoes: Iterable[Shoe], totals: ShoeTotals, pins: Iterable[ShoePin]) -> list[KindRow]:
    """The table "Which shoe for which run" (WP46 PR 2), computed here and nowhere else: for every kind of
    ``rules.TABLE_KINDS``, the shoe traen uses, through ``rules.shoe_for_kind`` (the function the sweep picks
    through, so a pin decides both), whether it is the athlete's pin, the stand-in mark of an order pick not of
    the kind's first type, and the retired note while the kind's last pin ended because its shoe was retired
    and that shoe is still retired.
    The ``test`` row carries its sentence instead of a shoe. ``totals`` give the tie rule its kilometres."""
    shoes = list(shoes)
    pins = list(pins)
    by_id = {shoe.id: shoe for shoe in shoes}
    candidates = [
        ShoeCandidate(id=shoe.id, shoe_type=shoe.shoe_type, first_choice=shoe.first_choice,
                      km=totals.shoes[shoe.id].km if shoe.id in totals.shoes else shoe.starting_km)
        for shoe in shoes if shoe.retired_at is None
    ]
    pinned = open_pins(pins)
    last_ended: dict[str, ShoePin] = {}
    for pin in pins:
        if pin.ended_at is not None:
            held = last_ended.get(pin.rule_row)
            if held is None or (pin.ended_at, pin.set_at) >= (held.ended_at, held.set_at):
                last_ended[pin.rule_row] = pin
    rows: list[KindRow] = []
    for kind in rules.TABLE_KINDS:
        label = rules.kind_label(kind)
        if kind is RuleRow.TEST:
            rows.append(KindRow(kind=kind.value, label=label, shoe=None, set_by_you=False, stand_in=None,
                                retired_note=None, sentence=rules.TEST_ROW_SENTENCE))
            continue
        picked = rules.shoe_for_kind(kind, candidates, pinned)
        mine = picked is not None and pinned.get(kind) == picked.id
        ended = last_ended.get(kind.value)
        retired = (kind not in pinned and ended is not None and ended.end_reason == "retired"
                   and ended.shoe_id in by_id and by_id[ended.shoe_id].retired_at is not None)
        rows.append(KindRow(
            kind=kind.value, label=label, shoe=_option(by_id[picked.id]) if picked is not None else None,
            set_by_you=mine,
            stand_in=None if mine or picked is None else rules.stand_in_line(kind, picked.shoe_type),
            retired_note=rules.retired_line(by_id[ended.shoe_id].name) if retired else None, sentence=None,
        ))
    return rows


def set_pin(db: Session, kind: str, shoe_id: uuid.UUID | None) -> None:
    """The athlete pins ``shoe_id`` for every run of ``kind``, or with None goes back to traen's order. An open
    pin of the kind is ended in place (``replaced`` or ``removed``), never deleted; the same pin again changes
    nothing. Refused: an unknown kind (``NO_SUCH_KIND``), ``test`` or the ``only_shoe`` marker
    (``TEST_NOT_PINNED``), an unknown shoe (``NO_SUCH_SHOE``), a retired one (``SHOE_RETIRED``). The open pins
    enter the shoes fingerprint, so the next sweep re-makes the unconfirmed job picks of runs not yet done, with
    no model call (``traen.shoes.pick_job``)."""
    if kind not in _KINDS and kind != RuleRow.ONLY_SHOE.value:
        raise ShoeRefusal("NO_SUCH_KIND", NO_SUCH_KIND)
    row = RuleRow(kind)
    if row not in rules.PINNABLE:
        raise ShoeRefusal("TEST_NOT_PINNED", TEST_NOT_PINNED)
    if shoe_id is not None and _shoe(db, shoe_id).retired_at is not None:
        raise ShoeRefusal("SHOE_RETIRED", RETIRED_NOT_PINNED)
    held = db.execute(
        select(ShoePin).where(ShoePin.rule_row == row.value, ShoePin.ended_at.is_(None))
    ).scalar_one_or_none()
    if held is not None and held.shoe_id == shoe_id:
        return
    if held is not None:
        held.ended_at, held.end_reason = func.now(), "removed" if shoe_id is None else "replaced"
        db.flush()  # ended before the new one opens: one open pin per kind
    if shoe_id is not None:
        db.add(ShoePin(rule_row=row.value, shoe_id=shoe_id))
    db.flush()


def offer_for(db: Session, pick: SessionShoe) -> KindOffer | None:
    """The offer after the athlete set a planned run's shoe: pin it for the run's kind. Only when the run has a
    kind (read for its present content: :func:`set_session_shoe` keeps none otherwise) that can be pinned (never
    ``test``), a shoe was chosen, and that shoe is not the table's shoe for the kind."""
    if pick.shoe_id is None or pick.rule_row not in _KINDS or RuleRow(pick.rule_row) not in rules.PINNABLE:
        return None
    kind = RuleRow(pick.rule_row)
    table_shoe = rules.shoe_for_kind(kind, active_candidates(db), open_pins(read_pins(db)))
    if table_shoe is not None and table_shoe.id == pick.shoe_id:
        return None
    return KindOffer(kind=kind.value, label=rules.kind_label(kind), shoe_id=pick.shoe_id,
                     sentence=rules.offer_sentence(kind, _shoe(db, pick.shoe_id).name))


def _shoe(db: Session, shoe_id: uuid.UUID) -> Shoe:
    shoe = db.execute(select(Shoe).where(Shoe.id == shoe_id)).scalar_one_or_none()
    if shoe is None:
        raise ShoeRefusal("NO_SUCH_SHOE", "You have no such shoe.")
    return shoe


def _take_first_choice(db: Session, shoe_type: ShoeType, *, keep: uuid.UUID | None) -> None:
    """Clear the first-choice mark of every other active shoe of ``shoe_type``, before ``keep`` takes it."""
    stmt = update(Shoe).where(Shoe.shoe_type == shoe_type, Shoe.first_choice.is_(True), Shoe.retired_at.is_(None))
    if keep is not None:
        stmt = stmt.where(Shoe.id != keep)
    db.execute(stmt.values(first_choice=False).execution_options(synchronize_session="fetch"))


def add_shoe(db: Session, new: NewShoe) -> Shoe:
    """Add a shoe; it counts runs from the athlete's today. A first choice takes the mark from its type's other."""
    if new.first_choice:
        _take_first_choice(db, new.shoe_type, keep=None)
    shoe = Shoe(name=new.name, shoe_type=new.shoe_type, starting_km=new.starting_km, warn_at_km=new.warn_at_km,
                first_choice=new.first_choice, counts_from=athlete_today())
    db.add(shoe)
    db.flush()
    return shoe


def update_shoe(db: Session, shoe_id: uuid.UUID, changes: ShoeChanges) -> Shoe:
    """Change one shoe in place (:class:`ShoeChanges`). Retiring takes its first-choice mark; a shoe that keeps or
    gains the mark takes it from the other active shoe of its (new) type."""
    shoe = _shoe(db, shoe_id)
    given = changes.model_fields_set
    shoe_type = changes.shoe_type if "shoe_type" in given else shoe.shoe_type
    retired_at = shoe.retired_at
    if "retired" in given:
        retired_at = (retired_at or dt.datetime.now(dt.timezone.utc)) if changes.retired else None
    first_choice = changes.first_choice if "first_choice" in given else shoe.first_choice
    if retired_at is not None:
        first_choice = False
    if first_choice:
        _take_first_choice(db, shoe_type, keep=shoe.id)
    if retired_at is not None and shoe.retired_at is None:
        # Retiring ends the shoe's pins for good: bringing it back revives none (science pre-review 5a).
        for pin in db.execute(select(ShoePin).where(ShoePin.shoe_id == shoe.id, ShoePin.ended_at.is_(None))).scalars():
            pin.ended_at, pin.end_reason = func.now(), "retired"
    for name in ("name", "starting_km", "warn_at_km"):
        if name in given:
            setattr(shoe, name, getattr(changes, name))
    shoe.shoe_type, shoe.retired_at, shoe.first_choice = shoe_type, retired_at, bool(first_choice)
    db.flush()
    return shoe


# ── the shoe of a planned session and of an activity ────────────────────────


def set_session_shoe(db: Session, session_id: str, shoe_id: uuid.UUID | None) -> SessionShoe:
    """The athlete sets (or, with None, clears) a planned run's shoe. Updated in place; the athlete's word is
    never overwritten by a pick. The kind the job read stays on the row while it was read for the session's
    present content (WP46 PR 2: the offer names it); else the row has none. Refused: an unknown session or shoe
    (``NO_SUCH_SESSION``, ``NO_SUCH_SHOE``), a session that is not a run (``NOT_A_RUN``), a retired shoe
    (``SHOE_RETIRED``)."""
    session = db.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one_or_none()
    if session is None:
        raise ShoeRefusal("NO_SUCH_SESSION", "You have no planned session with that id.")
    if session.sport != "run":
        raise ShoeRefusal("NOT_A_RUN", "Only a run takes a shoe.")
    if shoe_id is not None and _shoe(db, shoe_id).retired_at is not None:
        raise ShoeRefusal("SHOE_RETIRED", "That shoe is retired: bring it back before you plan a run in it.")
    pick = db.execute(select(SessionShoe).where(SessionShoe.session_id == session_id)).scalar_one_or_none()
    if pick is None:
        pick = SessionShoe(session_id=session_id)
        db.add(pick)
    kind = _kind(pick, session) if pick.content_hash is not None else None
    pick.shoe_id, pick.chosen_by, pick.rule_row = shoe_id, "athlete", kind.value if kind is not None else None
    if kind is None:
        pick.kind_source = None  # the kind goes, and so does who named it
    pick.content_hash, pick.chosen_at = session_content_hash(session), func.now()
    db.flush()
    return pick


def set_activity_shoe(db: Session, activity_key: str, shoe_id: uuid.UUID | None) -> ActivityShoe:
    """The athlete sets (or, with None, clears: "no shoe") the shoe of one recorded run. ``activity_key`` is the
    provider's activity id; a superseded self-report's key lands on the recording that replaced it. Updated in
    place, never deleted. Refused: an unknown activity or shoe (``NO_SUCH_ACTIVITY``, ``NO_SUCH_SHOE``), an
    activity that is not a run (``NOT_A_RUN``)."""
    raw = db.execute(
        select(RawActivity).where(RawActivity.provider_activity_id == activity_key).order_by(RawActivity.provider)
    ).scalars().first()
    if raw is not None and raw.provider == "manual" and raw.superseded_by is not None:
        recording = db.execute(select(RawActivity).where(
            RawActivity.provider != "manual", RawActivity.provider_activity_id == raw.superseded_by,
        )).scalars().first()
        raw = recording or raw
    result = db.execute(
        select(ActivityResult.sport_type).where(ActivityResult.raw_activity_id == raw.id)
    ).scalars().first() if raw is not None else None
    if raw is None or result is None:
        raise ShoeRefusal("NO_SUCH_ACTIVITY", "You have no activity with that key.")
    if result != SportType.RUN:
        raise ShoeRefusal("NOT_A_RUN", "Only a run takes a shoe.")
    if shoe_id is not None:
        _shoe(db, shoe_id)
    choice = db.execute(select(ActivityShoe).where(
        ActivityShoe.provider == raw.provider, ActivityShoe.provider_activity_id == raw.provider_activity_id,
    )).scalar_one_or_none()
    if choice is None:
        choice = ActivityShoe(provider=raw.provider, provider_activity_id=raw.provider_activity_id)
        db.add(choice)
    choice.shoe_id, choice.chosen_at = shoe_id, func.now()
    db.flush()
    return choice
