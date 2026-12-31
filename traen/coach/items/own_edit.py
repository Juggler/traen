"""What the athlete's own writes of a plan item share: a goal (``goal_edit``) and an entry of their week
(``schedule_edit``), each changed on their Profile.

Such a write is a plan item's like a coach's: one transaction under the athlete's item lock, one revision with its
author and reason, through the item's format and the frozen guard. It differs in what it rests on:

- **No brief, but the item as shown.** The brief gate has a coach read the plan it is about to change. The athlete reads
  the item on the screen, which sends the revision it showed: a write is refused where what is theirs in it moved since
  (``traen.plan.own_changes.moved_since``). A coach's write of its own part, or a confirmation, moves nothing of theirs
  and refuses nothing.
- **No measure stamp.** A stamp is where the measures stood when a coach wrote, so the coach's last one stays.
- **A repeat succeeds.** A change that leaves the item as it is writes nothing, whatever revision it names, so a request
  sent again after a lost answer is neither refused nor written twice.

The coach learns of it as of any write: the brief token it holds goes stale, and its next brief prints the item as it is
and the change, as the athlete's. Planned sessions are not touched: what they become is the coach's to plan.

A refusal's sentence is read by the athlete (:class:`OwnEditRefused`), never the plan store's own, which is written for
a coach. An undo here takes back what is the athlete's alone and never a coach's write whole
(``undo.undo_item_write``).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.coach.items.write import Landing, land
from traen.db.plan_item_models import PlanItem
from traen.refusal import Refused
from traen.schemas.plan_items import ItemFormat, is_item_id


class OwnEditRefused(Refused):
    """The athlete's own write refused: ``code`` says which refusal (the app gives it its HTTP status,
    ``traen.app.refusals``), the message is a sentence or two the athlete can read."""

    def __init__(self, code: str, sentence: str) -> None:
        super().__init__(sentence, code=code)


def own_row(session: Session, item_id: str, kind: str) -> PlanItem | None:
    """The athlete's stored item of ``kind`` with this id, or None where they have none."""
    if not is_item_id(item_id):
        return None
    return session.scalars(select(PlanItem).where(PlanItem.id == item_id, PlanItem.kind == kind)).one_or_none()


def land_own(session: Session, item_id: str, item: ItemFormat, *, exists: bool, why: str, author: str,
             today: dt.date) -> None:
    """Cut one revision of the athlete's own write, with no measure stamp (the module docstring)."""
    land(session, [Landing(item_id=item_id, item=item, exists=exists)], author=author, reason=why, links=None,
         stamp_measures=_unstamped, today=today)


def _unstamped(session: Session, item: ItemFormat, *, today: dt.date, items: object) -> None:
    return None
