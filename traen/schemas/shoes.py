"""The shoes as the dashboard reads them (WP45, D108): Profile's card, a planned run's shoe, a recorded run's.

Models only, at the bottom of the dependency direction so the page payloads (``traen.schemas.dashboard``,
``traen.schemas.activity_detail``) can carry them. They are filled by ``traen.shoes`` (``store`` for the
distances, ``views`` for the pages), which holds every rule: no sentence or line here is composed, only carried.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from traen.enums import ShoeType
from traen.schemas.storable import StorableBody


class ShoeView(BaseModel):
    """One shoe as the dashboard reads it: its fields, its distance and its warning sentence or None."""

    id: uuid.UUID
    name: str
    shoe_type: ShoeType
    starting_km: float
    warn_at_km: int | None
    first_choice: bool
    counts_from: dt.date
    retired: bool
    #: ``starting_km`` plus the recorded distance of its runs since ``counts_from``, to 0.1 km.
    km: float
    runs: int
    #: Its runs with no recorded distance, which added 0 km.
    no_distance_runs: int
    #: "<name> has reached <n> km, the limit you set." once ``km`` reaches ``warn_at_km``; else None.
    warning: str | None


class ShoeOption(BaseModel):
    """A shoe a change control offers, or the shoe a run is in."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    name: str
    shoe_type: ShoeType
    #: How a line names its type: "max-cushion shoe".
    word: str
    retired: bool


class KindRow(BaseModel):
    """One row of "Which shoe for which run" (WP46 PR 2): a kind of run and the shoe traen uses for it, as
    ``traen.shoes.store`` computes it through ``rules.shoe_for_kind``. ``kind`` is a ``rules.RuleRow`` value,
    carried as text (this module may not import ``traen.shoes``)."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    #: "Easy run": the left half of the kind's rule line.
    label: str
    #: The shoe traen uses; None on the ``test`` row and on a row no shoe can stand in for.
    shoe: ShoeOption | None
    #: The shoe is the athlete's pin of this kind ("Set by you").
    set_by_you: bool
    #: "Stand-in: you have no active tempo shoe" for an order pick not of the kind's first type; else None.
    stand_in: str | None
    #: "Changed: <shoe> retired" while the row's last pin ended because its shoe was retired; else None.
    retired_note: str | None
    #: The ``test`` row's sentence in place of a shoe (``rules.TEST_ROW_SENTENCE``); None on every other row.
    sentence: str | None


class KindChoice(BaseModel):
    """A kind the athlete can set a planned run to (``rules.PINNABLE``: never ``test``), and its label."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    label: str


class KindChoiceIn(StorableBody):
    """The kind to set a planned run to (``PUT /api/sessions/{id}/kind``): a ``rules.RuleRow`` value as text,
    never ``test``; ``null`` takes the athlete's kind off ("traen's reading"). The store refuses an unknown one."""

    model_config = ConfigDict(extra="forbid")

    kind: Annotated[str, StringConstraints(max_length=20)] | None


class SessionKindOut(BaseModel):
    """A planned run's kind after the athlete set it or took it off: the shoe the run is now in and who chose it,
    the kind, its label and who named it (``model``, ``plan`` or ``athlete``); None where the run has none."""

    session_id: str
    shoe_id: uuid.UUID | None
    chosen_by: Literal["athlete", "job"] | None
    kind: str | None
    kind_label: str | None
    kind_source: Literal["model", "plan", "athlete"] | None


class KindOffer(BaseModel):
    """The offer after the athlete changes a planned run's shoe: pin that shoe for the run's kind."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    label: str
    shoe_id: uuid.UUID
    #: "Use Grey pair for every Easy run" (``rules.offer_sentence``).
    sentence: str


class ShoeList(BaseModel):
    """Every shoe of the athlete's, active first, the kilometres in runs with no shoe, and the table "Which shoe
    for which run" (empty while the athlete has no shoe)."""

    shoes: list[ShoeView]
    unassigned_km: float
    unassigned_runs: int
    unassigned_no_distance_runs: int
    #: Self-reports kept beside a recording of their sport, which added nothing (``store.ShoeTotals``).
    possible_double_runs: int
    table: list[KindRow]


class ShoeSaved(ShoeView):
    """A shoe just added or changed, with the table as it now stands, so the card never shows a stale one."""

    table: list[KindRow]


class ShoeTypeLine(BaseModel):
    """One shoe type as the add form offers it: how a line names it, and its one line."""

    model_config = ConfigDict(extra="forbid")

    shoe_type: ShoeType
    #: "max-cushion shoe" (``rules.SHOE_TYPE_WORDS``).
    word: str
    #: "Easy and recovery runs." (``rules.SHOE_TYPE_LINES``).
    line: str


class ShoesCard(ShoeList):
    """Profile's Shoes card: every shoe with its distance, and the seven types in the order offered."""

    types: list[ShoeTypeLine]


class PlannedShoe(BaseModel):
    """A planned run's shoe, as Today and the session page show it.

    ``shoe`` is None with no pick (the screen then says ``prompt``, or "No shoe yet"). ``chosen_by`` "job"
    is a pick the athlete has not confirmed. ``rule_line`` is the job's line only: an athlete's own pick has
    none. ``options`` are the athlete's active shoes, the ones a planned run can take.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: str
    shoe: ShoeOption | None
    chosen_by: Literal["athlete", "job"] | None
    rule_line: str | None
    #: What the screen says in place of a shoe while the run has none: "Pick the shoe you test in." on a test
    #: (``rules.TEST_WITH_NO_SHOE``), carried with or without a shoe so a cleared pick shows it at once; None
    #: elsewhere, where the screen says "No shoe yet".
    prompt: str | None
    warning: str | None
    options: list[ShoeOption]
    #: The kind of run for the session's present content (a ``rules.RuleRow`` value) and its label ("Easy run"),
    #: kept when the athlete confirms or changes the shoe; ``test`` on a run the plan files as a test; None where
    #: it was never read.
    kind: str | None
    kind_label: str | None
    #: Who named ``kind``: the model, the plan's workout type, or the athlete (WP46 PR 3, part 2: "Set by
    #: you"); None with no kind. A pick stored before the source was reads as the model's.
    kind_source: Literal["model", "plan", "athlete"] | None
    #: The line naming the kind (``rules.kind_line``): "Read as: <label>" where the model read it, else "Kind:
    #: <label>"; None with no kind.
    kind_line: str | None
    #: The kinds the athlete can set the run to, in the table's order: never ``test``.
    kinds: list[KindChoice]


class RecordedShoe(BaseModel):
    """A recorded run's shoe, as the activity page shows it.

    ``source`` says where it came from (``store.ShoeSource``): the athlete's own choice ("athlete", also when
    they chose no shoe), the planned session's shoe the athlete set ("session_athlete"), or the job's pick on
    that session, not confirmed ("session_job"); None when the run has no shoe at all. ``options`` are every
    shoe, retired ones last: a past run may have been in a shoe since retired.
    """

    model_config = ConfigDict(extra="forbid")

    activity_key: str
    shoe: ShoeOption | None
    source: Literal["athlete", "session_athlete", "session_job"] | None
    #: The run is dated before the shoe's ``counts_from``, so it adds nothing to that shoe's distance.
    adds_nothing: bool
    warning: str | None
    options: list[ShoeOption]


class UnassignedRun(BaseModel):
    """One run counted in the kilometres with no shoe."""

    model_config = ConfigDict(extra="forbid")

    activity_key: str
    day: dt.date
    title: str | None
    distance_km: float | None


class UnassignedRuns(BaseModel):
    """The runs with no shoe, newest first: their distances add up to ``ShoeList.unassigned_km``."""

    model_config = ConfigDict(extra="forbid")

    runs: list[UnassignedRun]
    #: Every shoe a run can be put in, retired ones last.
    options: list[ShoeOption]
