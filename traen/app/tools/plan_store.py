"""The plan store's three published tools: the brief, the item read, the item write (package 4).

The module is not named for the ``plan_items`` tool: the package re-exports each tool by its name,
which would shadow a module of that name.

**The brief gate.** ``put_plan_items`` takes the token ``plan_brief`` signed for this athlete within
a day (``traen.app.tools.plan_gate``: ``NO_BRIEF``, ``STALE_BRIEF``); its marks go to the core write
as ``expected_stamp`` and ``expected_inputs``, which it compares after the athlete's item lock
(``item-write-stamp`` holds every caller of ``put_items`` to passing both). A write that cut a
revision returns a fresh token, signed at the stamp after the write and the input mark the write
compared, never one read later: input that landed after that comparison was read by no one. One
that changed nothing returns none, so no token outlives its day unread (the one sent is still good).
A moved input mark alone comes back from the core as ``InputMoved`` (it takes the token's issue as
``inputs_since``), answered by the gate's ``input_moved``: the input and a fresh token for the retry.

**Refusals** come back as :class:`~traen.refusal.CodedRefused` with the core's stable code; the log
line carries the tool and the code, never the message, which may quote what the caller sent.

**The push.** A write that created or updated an item says "Plan updated" to the athlete's phone
(``notify_plan_items_change``, which takes no text); a call that only confirmed items says nothing.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from traen.app.surface import current_tool_caller, write_author
from traen.app.tools.entry import athlete_scope, request_memo, scoped_session, tool_entry
from traen.app.tools.plan_gate import BriefToken, PlanId, input_moved, refused, refused_when_busy, signed_marks
from traen.coach.items.checks import ItemWarning
from traen.coach.items.write import Dependant, ItemOutcome
from traen.notifications.dispatch import notify_later, notify_plan_items_change
from traen.schemas.plan_items import (
    CONFIRM_MAX,
    ECHO_MAX_CHARS,
    ITEM_YAML_MAX_CHARS,
    ITEMS_MAX,
    OPEN_STATUSES,
    REASON_MAX_CHARS,
    RETIRED_KINDS,
    STATUSES,
    ItemKind,
    ItemPut,
)
from traen.schemas.storable import CANNOT_BE_STORED, storable
from traen.schemas.yaml_keys import dump_yaml

#: The most ids one ``plan_items`` call reads.
IDS_MAX = 50
#: The items one page of ``plan_items`` by kind or open holds: an import's 78 rules in one call, with
#: room (WORKLOG D156).
PAGE_ITEMS = 100
#: The open statuses as ``plan_items``' ``open`` names them: every kind's (``OPEN_STATUSES``), in the
#: kinds' order, each once. One list serves every kind because no kind has a closed status another
#: kind holds open (``test_plan_item_tools`` holds that).
OPEN_STATUSES_SAID = ", ".join(dict.fromkeys(
    status for kind, statuses in STATUSES.items() for status in statuses if status in OPEN_STATUSES[kind]))

#: The item outcomes that changed the plan; ``unchanged`` and ``existing`` changed nothing.
_ITEM_CHANGES = frozenset({"created", "updated"})


class PlanBriefResult(BaseModel):
    """``plan_brief``'s result: the brief as text, the token a write needs, its size."""

    brief: str
    brief_token: str
    chars: int
    over_budget: bool


class ItemRead(BaseModel):
    """One item as ``plan_items`` hands it out: whole, as YAML, with the token a write sends back."""

    id: str
    kind: str
    item_yaml: str
    base_revision: str


class ItemsRead(BaseModel):
    """``plan_items``' result: the items found (an id that names no item of this plan is left out),
    and ``next`` only when more follow: the ``after`` of the next page."""

    items: list[ItemRead]
    next: str | None = None


class PutPlanItemsResult(BaseModel):
    """``put_plan_items``' result: the core write's (``ItemsResult``, its stamp left out) and, only
    when it cut a revision, a fresh brief token signed at the stamp after the write."""

    write_id: str | None
    items: list[ItemOutcome]
    confirmed: list[str]
    dependants: list[Dependant]
    warnings: list[ItemWarning]
    brief_token: str | None = None


class PlanItemPut(BaseModel):
    """One item to write."""

    model_config = ConfigDict(extra="forbid")

    item_yaml: Annotated[str, Field(max_length=ITEM_YAML_MAX_CHARS,
                                    description="The item's YAML as plan_items returns it; no id to create.")]
    base_revision: Annotated[str, Field(max_length=ECHO_MAX_CHARS,
                                        description='The base_revision plan_items returned, or "new".')]


def _item_yaml(item_id: str, kind: str, status: str, content: dict) -> str:
    """An item as ``plan_items`` hands it out: id, kind and status first, then its content, with no
    unset field; written back unchanged it is ``unchanged``."""
    shown = {"id": item_id, "kind": kind, "status": status}
    shown.update({k: v for k, v in content.items() if v not in (None, [], {}) and k not in shown})
    if shown.get("after_the_fact") is False:
        del shown["after_the_fact"]
    return dump_yaml(shown, width=4096)


# Rationale (unpublished): the brief is the opening read, built by code, first in tools/list; its
# token gates the two plan writes, and a session write leaves it good. It opens with the training
# dose, as put_sessions answers it (WORKLOG D200), then the weeks back and ahead, a row each (not
# "block": the authoring contract's word for a set), and the goals and phase before the rules (D225):
# what Claude reads first and most of draws its attention (agent-patterns E-A44, E-A106). The token
# also signs the athlete's input mark, so a write after the athlete answered, commented, reported or
# ticked is refused until a brief read it. What is new since the previous brief is counted from this
# caller's own: the plugin's Claude and the app's coach both read briefs, and one's must not hide what
# is new from the other. max_chars bounds the cuttable part only: the dose, the
# weeks back and ahead, rules in force (another phase's keeps an id line, D154), open episodes,
# injuries closed in the year (cut to their ids at the most, D242) and what is due print (WORKLOG
# D138), but the check-ins, cut to one line only when nothing fits with them whole
# (traen.coach.items.brief.CHECK_INS_CUT); its default
# is the most a caller may ask, since the never-cut dose part joined (D200). The bounds and the default
# are traen.coach.items.brief's (test_plan_tool_gate holds them equal).
def plan_brief(
    max_chars: Annotated[int, Field(ge=4_000, le=24_000, description="Default 24000.")] = 24_000,
) -> dict:
    """The plan as it stands. Read it first, before you plan or review. It holds the training dose (this
    week, next week, the last 28 days), the weeks behind and ahead, what is due, the goals and current phase
    measured then and now, the athlete's own week, the rules in force and open episodes in full (a rule of
    another phase only by its id), the key sessions done and how each was assessed, drift (gaps, loose ends,
    items overtaken by a change) and an index of the rest. Returns {brief, brief_token, chars, over_budget}.
    put_sessions and put_plan_items need the brief_token. It is good for 24 h, and ends sooner when a plan item
    is written or the athlete enters something in the app."""
    from traen.analytics.plan_measures import print_measure
    from traen.app.mcp.brief_token import sign
    from traen.coach.assessments import brief_key_sessions
    from traen.coach.block import brief_block
    from traen.coach.dose import brief_dose
    from traen.coach.items.brief import build_brief
    from traen.timezone import athlete_today

    # One request memo, its reads bounded (`traen.memo.bounded_reads`): the dose's audit of this week
    # and next reads the anchors and zone sets in force on each matched session's own day, and every
    # printed measure the threshold pipeline; under the memo each day's reads are made once.
    with athlete_scope() as athlete_id, scoped_session(memo="bounded") as session:
        brief = build_brief(session, max_chars=max_chars, today=athlete_today(), measure_reader=print_measure,
                            dose_reader=brief_dose, block_reader=brief_block, key_reader=brief_key_sessions,
                            caller=current_tool_caller())
    return PlanBriefResult(brief=brief.text, brief_token=sign(athlete_id, brief.stamp, brief.inputs),
                           chars=brief.chars, over_budget=brief.over_budget).model_dump()


# Rationale (unpublished): `open` reads what is open in one call, across kinds whose open statuses
# differ (an episode has two), where by kind and status it took a call per kind and status (WORKLOG
# D277, the call record's busiest path). Open is the brief's: the row's `is_open`.
def plan_items(
    ids: Annotated[list[PlanId] | None, Field(max_length=IDS_MAX, description="Item ids (i_…) to read.")] = None,
    kind: Annotated[ItemKind | None, Field(description="Items of this kind.")] = None,
    open: Annotated[bool, Field(description=f"Only open items: {OPEN_STATUSES_SAID}.")] = False,
    status: Annotated[str | None, Field(max_length=24, description="With kind: only this status.")] = None,
    after: Annotated[PlanId | None, Field(description="next of the page before.")] = None,
) -> dict:
    """Plan items whole, by ids, by kind or all open (one is required): {items: [{id, kind, item_yaml,
    base_revision}], next}; an unknown id is left out. 100 a page: while next is returned, call
    again with after=next. Edit item_yaml and send it with its base_revision to put_plan_items."""
    from sqlalchemy import select

    from traen.db.plan_item_models import PlanItem
    from traen.plan.revision import item_token

    if not ids and kind is None and not open:
        raise refused("plan_items", "FORMAT", "name ids, a kind or open. Nothing was read.")
    if status is not None and not storable(status):
        raise refused("plan_items", "FORMAT", f"status holds {CANNOT_BE_STORED}. Nothing was read.")
    # One more than the page tells whether another follows.
    query = select(PlanItem).order_by(PlanItem.id).limit(PAGE_ITEMS + 1)
    if after is not None:
        query = query.where(PlanItem.id > after)
    if ids:
        query = query.where(PlanItem.id.in_(ids))
    if kind is not None:
        query = query.where(PlanItem.kind == kind)
    if status is not None:
        query = query.where(PlanItem.status == status)
    if open:
        # The brief's open items: the row's is_open, the write's OPEN_STATUSES rule, of a kind the
        # readers read (a retired kind's rows are history, RETIRED_KINDS).
        query = query.where(PlanItem.is_open.is_(True), PlanItem.kind.not_in(list(RETIRED_KINDS)))
    with tool_entry() as session:
        rows = session.execute(query).scalars().all()
        items = [ItemRead(id=row.id, kind=row.kind, item_yaml=_item_yaml(row.id, row.kind, row.status, row.content),
                          base_revision=item_token(row.id, row.revision)) for row in rows[:PAGE_ITEMS]]
    following = items[-1].id if len(rows) > PAGE_ITEMS else None
    return ItemsRead(items=items, next=following).model_dump(exclude_none=True)


# Rationale (unpublished): the write takes whole items, each with the token its full read
# returned, all or nothing; the brief token proves a current brief was read first (P2 §4.1). The
# formats, their caps and the refusal codes are the contract's "Plan items" part, not repeated here.
def put_plan_items(
    *,
    items: Annotated[list[PlanItemPut], Field(max_length=ITEMS_MAX, description="Items to create or replace.")],
    brief: BriefToken = None,
    reason: Annotated[str, Field(max_length=REASON_MAX_CHARS, description="Why; kept with every revision.")],
    confirm: Annotated[list[PlanId] | None, Field(
        max_length=CONFIRM_MAX, description="Ids kept as they are after their parent's dates changed.")] = None,
) -> dict:
    """Create or change plan items, all or nothing. For a change, send the item's whole YAML with the
    base_revision plan_items returned; for a new item, send "new" and no id. Items are never deleted: close
    one by its status. The formats are in read_authoring_contract. The answer gives a write_id, each item's
    status, new base_revision and measures stamp, the weeks and sessions that rest on a parent whose dates
    moved, warnings, and a new brief_token if anything changed. A refused call writes nothing and says why:
    NO_BRIEF or STALE_BRIEF (read plan_brief), a stale base_revision (read the item again), or a fault in an
    item."""
    from traen.analytics.plan_measures import print_measure, stamp
    from traen.app.mcp.brief_token import sign
    from traen.coach.items.write import PlanItemsRefused, put_items
    from traen.db.session import get_engine
    from traen.interactions.input_log import InputMoved

    author = write_author()
    engine = get_engine()
    with athlete_scope() as athlete_id:
        expected = signed_marks("put_plan_items", brief, athlete_id)
        # The handler hands over validated models; a direct caller may pass the JSON shapes.
        puts = [ItemPut(**PlanItemPut.model_validate(item).model_dump()) for item in items]
        try:
            # One request memo, its reads bounded: the anchors a text's numbers are checked against
            # and each item's measures stamp run the threshold pipeline five times and more, and
            # share its reads. An item write changes nothing a memoised read answers.
            with refused_when_busy("put_plan_items"), request_memo("bounded"):
                result = put_items(engine, puts, reason=reason, author=author, stamp_measures=stamp,
                                   print_measure=print_measure, confirm=confirm or (), expected_stamp=expected.stamp,
                                   expected_inputs=expected.inputs)
        except PlanItemsRefused as exc:
            raise refused("put_plan_items", exc.code, exc.message) from None
        except InputMoved as moved:
            raise input_moved("put_plan_items", athlete_id, moved) from None
        token = sign(athlete_id, result.stamp, expected.inputs) if result.write_id else None
    if any(outcome.status in _ITEM_CHANGES for outcome in result.items):
        notify_later(athlete_id, notify_plan_items_change, result.write_id)
    out = PutPlanItemsResult(**result.model_dump(exclude={"stamp"}), brief_token=token).model_dump(mode="json")
    if token is None:
        del out["brief_token"]
    return out
