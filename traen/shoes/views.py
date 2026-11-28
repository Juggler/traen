"""The shoes on the dashboard's pages (WP45 PR 2): what Today, the session page, the activity page and Profile
carry, read through ``traen.shoes.store`` and ``traen.shoes.rules`` and never restated.

- **A planned run's shoe** (:func:`planned_shoes`), for a run still to come (``today`` or ``planned``): the shoe
  its session names (``SessionShoe``), who chose it, and for the job's pick the line ``rules.rule_line`` builds
  from the STORED row and the picked shoe's type. An athlete's pick (and a confirmed one, which is the athlete's)
  carries no line: none is rebuilt from ``plain_rule_row``. A job pick whose shoe came from the athlete's pin of
  its kind has ``rules.pin_line`` instead (WP46 PR 2). A job pick whose kind came from the plan's workout type
  (the model gave none) has ``rules.KIND_FROM_PLAN`` after its line (WP46 PR 3). The kind read for the
  session's present content travels
  with it (``kind``, ``kind_label``), the athlete's pick included, with who named it (``kind_source``: the
  model, the plan, or the athlete, WP46 PR 3 part 2) and the kinds the athlete can set it to (``kinds``,
  ``rules.PINNABLE``); a run the plan files as a test is ``test`` even with no pick, and its prompt goes once
  the athlete set another kind. A pick naming a shoe since retired
  reads as no shoe, as the run would take none (``store.run_shoes``). A test with no shoe says
  ``rules.TEST_WITH_NO_SHOE`` (``PlannedShoe.prompt``). A run already done or past shows none: its shoe is its
  activity's.
- **A recorded run's shoe** (:func:`recorded_shoe`): the derived shoe of ``store.run_shoes`` and where it came
  from, and whether the run is dated before that shoe's ``counts_from`` (it then adds nothing to it).
- **Profile's card** (:func:`shoes_card`) and the runs with no shoe (:func:`unassigned_runs`), from the same
  pass as ``ShoeList.unassigned_km`` (``store.shoe_totals``).

A warning is ``rules.warning_sentence``. A page reads only what it shows: its sessions' picks through
``store.shown_session_picks`` (the one read of a session's shoe; a job pick made from other content or other
shoes is not shown), the activity page its one run, and a shown shoe's
distance, only when it has a limit, from the runs since that shoe's first day. Only Profile's card sums every
shoe. An athlete with no shoes sees no shoe line on
any run, and no page of theirs reads a run for one.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.db.shoe_models import Shoe
from traen.enums import ShoeType
from traen.schemas.shoes import (
    KindChoice,
    PlannedShoe,
    RecordedShoe,
    ShoeOption,
    ShoesCard,
    ShoeTypeLine,
    UnassignedRun,
    UnassignedRuns,
)
from traen.shoes import store
from traen.shoes.rules import (
    PINNABLE,
    SHOE_TYPE_LINES,
    SHOE_TYPE_WORDS,
    TEST_WITH_NO_SHOE,
    RuleRow,
    kind_label,
    kind_line,
    pin_line,
    rule_line,
    warning_sentence,
    with_kind_source,
)

#: The session statuses of a run still to come: the ones a planned shoe is shown for.
_TO_COME = frozenset({"today", "planned"})
_ROWS = frozenset(row.value for row in RuleRow)


class PlannedRun(Protocol):
    """What :func:`planned_shoes` reads of a page's session (``SessionSummary`` or ``SessionView``)."""

    id: str
    sport: str
    status: str
    workout_type: str | None


def _option(shoe: Shoe) -> ShoeOption:
    return ShoeOption(id=shoe.id, name=shoe.name, shoe_type=shoe.shoe_type, word=SHOE_TYPE_WORDS[shoe.shoe_type],
                      retired=shoe.retired_at is not None)


def _shoes(db: Session) -> list[Shoe]:
    """Every shoe, active first then in the order added (``store.list_shoes``' order)."""
    return list(db.execute(select(Shoe).order_by(Shoe.retired_at.is_not(None), Shoe.created_at, Shoe.id)).scalars())


class _Warnings:
    """Each shown shoe's warning, its distance summed only when it has a limit, from its own first day
    (``store.shoe_totals`` with ``shoe_ids``): a page never reads the runs before it."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._of: dict[uuid.UUID, str | None] = {}

    def of(self, shoe: Shoe | None) -> str | None:
        if shoe is None or shoe.warn_at_km is None:
            return None
        if shoe.id not in self._of:
            km = store.shoe_totals(self._db, shoe_ids=[shoe.id]).shoes[shoe.id].km
            self._of[shoe.id] = warning_sentence(shoe.name, warn_at_km=shoe.warn_at_km, km=km)
        return self._of[shoe.id]


def planned_shoes(db: Session, sessions: Iterable[PlannedRun]) -> dict[str, PlannedShoe]:
    """The shoe of each planned run still to come among ``sessions``, by session id (the module docstring)."""
    runs = [s for s in sessions if s.sport == "run" and s.status in _TO_COME]
    if not runs:
        return {}
    shoes = _shoes(db)
    if not shoes:
        return {}  # an athlete with no shoes sees no shoe line, and no run is read
    by_id = {shoe.id: shoe for shoe in shoes}
    options = [_option(shoe) for shoe in shoes if shoe.retired_at is None]
    pins = store.read_pins(db)
    pinned = store.open_pins(pins)
    # The one read of a session's shoe, each with the kind read for its present content.
    picks = store.shown_session_picks(db, {s.id for s in runs}, shoes=shoes, pins=pins)
    warnings = _Warnings(db)
    kinds = [KindChoice(kind=row.value, label=kind_label(row)) for row in PINNABLE]
    out: dict[str, PlannedShoe] = {}
    for run in runs:
        pick, kind = picks.get(run.id, (None, None))
        source = (pick.kind_source or "model") if kind is not None else None
        if kind is None and run.workout_type == "test":
            kind, source = RuleRow.TEST, "plan"  # the plan files it as a test: a test whatever was picked
        # The test's prompt stands while the run is a test: not once the athlete set another kind.
        is_test = run.workout_type == "test" and not (source == "athlete" and kind is not RuleRow.TEST)
        shoe = by_id.get(pick.shoe_id) if pick is not None and pick.shoe_id is not None else None
        if shoe is not None and shoe.retired_at is not None:
            shoe = None
        line = None
        if shoe is not None and pick.chosen_by == "job" and pick.rule_row in _ROWS:
            row = RuleRow(pick.rule_row)
            # A shown job pick was made under the present pins: its kind's pin, if any, chose this shoe.
            line = pin_line(row) if pinned.get(row) == shoe.id else rule_line(row, shoe.shoe_type)
            # The kind came from the plan's workout type when the model gave none: the line says so.
            line = with_kind_source(line, pick.kind_source, kind=row)
        out[run.id] = PlannedShoe(
            session_id=run.id, shoe=_option(shoe) if shoe is not None else None,
            chosen_by=pick.chosen_by if shoe is not None else None, rule_line=line,
            prompt=TEST_WITH_NO_SHOE if is_test else None,
            warning=warnings.of(shoe), options=options,
            kind=kind.value if kind is not None else None,
            kind_label=kind_label(kind) if kind is not None else None,
            kind_source=source, kind_line=kind_line(kind, source) if kind is not None else None, kinds=kinds,
        )
    return out


def recorded_shoe(db: Session, activity_key: str) -> RecordedShoe | None:
    """The shoe of the recorded run ``activity_key``; None when it is not a live run, or the athlete has no
    shoes (the module docstring)."""
    shoes = _shoes(db)
    if not shoes:
        return None
    run = next(iter(store.run_shoes(db, keys=[activity_key])), None)
    if run is None:
        return None
    shoe = next((s for s in shoes if s.id == run.shoe_id), None)
    return RecordedShoe(
        activity_key=activity_key, shoe=_option(shoe) if shoe is not None else None,
        source=run.source.value if run.source is not None else None,
        adds_nothing=shoe is not None and run.day < shoe.counts_from,
        warning=_Warnings(db).of(shoe), options=[_option(s) for s in shoes],
    )


def shoes_card(db: Session) -> ShoesCard:
    """Profile's Shoes card: ``store.list_shoes`` and each type's word and line, in ``ShoeType``'s order. With no
    shoe yet no run is read: every figure is 0 (no shoe counts from any day)."""
    types = [ShoeTypeLine(shoe_type=t, word=SHOE_TYPE_WORDS[t], line=SHOE_TYPE_LINES[t]) for t in ShoeType]
    if not _shoes(db):
        return ShoesCard(shoes=[], unassigned_km=0.0, unassigned_runs=0, unassigned_no_distance_runs=0,
                         possible_double_runs=0, table=[], types=types)
    return ShoesCard(**store.list_shoes(db).model_dump(), types=types)


def unassigned_runs(db: Session) -> UnassignedRuns:
    """The runs summed in the kilometres with no shoe (``store.shoe_totals``), newest first, with their titles."""
    runs = store.shoe_totals(db).unassigned
    titles = dict(db.execute(
        select(RawActivity.provider_activity_id, ActivityResult.title)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(RawActivity.provider_activity_id.in_({run.activity_key for run in runs}))
    ).all()) if runs else {}
    return UnassignedRuns(
        runs=[
            UnassignedRun(activity_key=run.activity_key, day=run.day, title=titles.get(run.activity_key),
                          distance_km=run.distance_km)
            for run in sorted(runs, key=lambda r: (r.started_at, r.activity_key), reverse=True)
        ],
        options=[_option(shoe) for shoe in _shoes(db)],
    )
