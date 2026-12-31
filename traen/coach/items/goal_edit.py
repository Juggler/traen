"""The athlete's own write of a goal, from their Profile (``traen.app.goals_api``): add one, change what is theirs in
it, drop it or bring it back, and take the last such change back.

A goal has two owners (``traen.plan.goal_own``): the athlete's part is what they want, the rest is the coach's reading
of it. This write is a plan item's like a coach's: one transaction under the athlete's item lock, one revision with its
author and reason, through the goal's format and the frozen guard. It differs in what it rests on:

- **Only the athlete's part moves.** The change is laid into the goal as it is stored, so the coach's part is neither
  sent to the screen's form nor lost by it.
- **No brief, but the goal as shown.** The brief gate has a coach read the plan it is about to change. The athlete reads
  the goal on the screen, which sends the revision it showed: a write is refused (``GOAL_CHANGED``) where the athlete's
  part moved since. A coach's write of its own part, or a confirmation, moves nothing of theirs and refuses nothing.
- **No measure stamp.** A stamp is where the measures stood when a coach wrote, so the coach's last one stays.
- **A repeat succeeds.** A change that leaves the goal as it is writes nothing, whatever revision it names, so a request
  sent again after a lost answer is neither refused nor written twice.

The coach learns of it as of any write: the brief token it holds goes stale, and its next brief prints the goal as it is
and the change, as the athlete's. Planned sessions are not touched: what they become is the coach's to plan.

A refusal's sentence is read by the athlete (:class:`GoalRefused`), never the plan store's own, which is written for a
coach. An undo here takes back the athlete's part alone and never a coach's write whole (``undo.undo_item_write``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from traen.coach.items import frozen
from traen.coach.items.write import Landing, land, lock_items, new_item_id, stored_content
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.plan.goal_own import OWN, STANDS, GoalVersion, before_change, changed_fields, day_is_over, reason
from traen.plan.items_read import goal_versions
from traen.refusal import Refused
from traen.schemas.goal_edits import GoalChanges, NewGoal
from traen.schemas.plan_items import GOAL_OWN_FIELDS, NOT_STATED, ItemFormat, canonical, is_item_id, parse_item
from traen.timezone import athlete_today

#: When an ongoing goal that stands without a day for its next look, as one the athlete adds, is due one. The coach
#: reads the goal in its next brief and sets the day itself from then on.
FIRST_LOOK: Final = dt.timedelta(days=7)

_DAY_PAST = "That day has passed. Choose today or a later day."
_RACE_OVER = "This race's day has passed, so it can't be dropped. Tell your coach how it went."
_CHANGED = "This goal changed while you had it open. Check how it stands now, then try again."
_CLOSED = "This goal is over, so it can't be changed here. Tell your coach if something in it is wrong."


class GoalRefused(Refused):
    """A goal write refused: ``code`` says which refusal (the app gives it its HTTP status, ``traen.app.refusals``),
    the message is a sentence or two the athlete can read."""

    def __init__(self, code: str, sentence: str) -> None:
        super().__init__(sentence, code=code)


def _unstamped(session: Session, item: ItemFormat, *, today: dt.date, items: object) -> None:
    """No measure stamp (the module docstring)."""


def _standing(session: Session, goal_id: str) -> PlanItem:
    """The goal's row, refused where the athlete has no such goal or it is over."""
    row = session.scalars(select(PlanItem).where(PlanItem.id == goal_id, PlanItem.kind == "goal")).one_or_none() \
        if is_item_id(goal_id) else None
    if row is None:
        raise GoalRefused("NO_SUCH_GOAL", "This goal is no longer in your plan.")
    if row.status not in STANDS:
        raise GoalRefused("GOAL_CLOSED", _CLOSED)
    return row


def _moved_since(versions: Sequence[GoalVersion], revision: int) -> bool:
    """Whether the athlete's part of the goal moved since ``revision``, the one their screen showed."""
    shown = next((version.content for version in versions if version.revision == revision), None)
    return shown is None or bool(changed_fields(shown, versions[0].content))


def _write(session: Session, goal_id: str, before: Mapping[str, Any] | None, after: Mapping[str, Any], *,
           why: str, author: str, today: dt.date) -> None:
    """Cut one revision of the goal, ``after``, once its format and the frozen guard take it."""
    if after["status"] == "planned" and after.get("goal_type", "event") != "event" and after.get("review_on") is None:
        after = {**after, "review_on": (today + FIRST_LOOK).isoformat()}
    try:
        item = parse_item({**after, "id": goal_id})
    except ValidationError:
        raise GoalRefused("GOAL_INVALID", "This goal can't be saved like this. Tell your coach what it should say.") \
            from None
    if before is not None and frozen.refusal(dict(before), canonical(item), kind="goal", today=today) is not None:
        raise GoalRefused("GOAL_CLOSED", _CLOSED)
    land(session, [Landing(item_id=goal_id, item=item, exists=before is not None)], author=author, reason=why,
         links=None, stamp_measures=_unstamped, today=today)


def add_goal(engine: Engine, new: NewGoal, *, author: str) -> str:
    """Add a goal in the athlete's own words, the coach's part of it not stated; its id. An open goal that already says
    exactly this is answered instead of a second one."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        goal = {**new.model_dump(mode="json"), "kind": "goal", "status": "planned", "target": new.target or NOT_STATED,
                "role": NOT_STATED}
        if day_is_over(OWN, goal, today):
            raise GoalRefused("GOAL_DAY_PAST", _DAY_PAST)
        for row in session.scalars(select(PlanItem).where(PlanItem.kind == "goal", PlanItem.status == "planned")):
            stored = stored_content(row)
            if all(stored.get(name) == goal[name] for name in ("goal_type", *GOAL_OWN_FIELDS)):
                return row.id
        goal_id = new_item_id()
        _write(session, goal_id, None, goal, why="Added on the Profile.", author=author, today=today)
        return goal_id


def change_goal(engine: Engine, goal_id: str, changes: GoalChanges, *, author: str) -> None:
    """Change what is the athlete's in one goal, drop it or bring it back. A goal is moved, or brought back, only to
    today or a later day, and a race whose day has passed is not dropped (``goal_own.day_is_over``)."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        before = stored_content(_standing(session, goal_id))
        after = {**before, **changes.own()}
        after["target"] = after.get("target") or NOT_STATED
        if changes.dropped is not None:
            after["status"] = "dropped" if changes.dropped else "planned"
        moving = changed_fields(before, after)
        if not moving:
            return
        if _moved_since(goal_versions(session, [goal_id]).get(goal_id, []), changes.revision):
            raise GoalRefused("GOAL_CHANGED", _CHANGED)
        if day_is_over(moving, after, today):
            raise GoalRefused("GOAL_DAY_PAST", _DAY_PAST if after["status"] == "planned" else _RACE_OVER)
        _write(session, goal_id, before, after, why=reason(before, after), author=author, today=today)


def undo_goal_change(engine: Engine, goal_id: str, revision: int, *, author: str) -> None:
    """Take back the last change of the athlete's part of a goal, whoever made it, as the screen showed it at
    ``revision`` (``goal_own.before_change``). The coach's part stays as it is now."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        before = stored_content(_standing(session, goal_id))
        versions = goal_versions(session, [goal_id]).get(goal_id, [])
        shown = [version for version in versions if version.revision <= revision]
        earlier = before_change(shown, today=today) if shown else None
        if earlier is None:
            raise GoalRefused("GOAL_NOT_UNDONE", "This change can't be undone any more. Change the goal instead.")
        after = {**before, **{name: earlier.get(name) for name in OWN}}
        if not changed_fields(before, after):
            return  # already undone: the same request again
        if _moved_since(versions, revision):
            raise GoalRefused("GOAL_CHANGED", _CHANGED)
        _write(session, goal_id, before, after, why=reason(before, after, undoing=True), author=author, today=today)
