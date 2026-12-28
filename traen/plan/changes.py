"""How many plan changes others made, as one number: what the coach chat's clock line says of the plan
(``traen.chat.clock``).

The chat's own code may not read the plan store (``chat-reads-through-tools``): what an item says reaches the
coach through a published tool, gated and recorded. That others changed something is not what it says, and a
coach that is not told plans on the plan it read before. So this module counts both trails and returns their
sum, nothing a row holds. It is apart from ``traen.plan.items_read``, which returns the rows, and from
``traen.db.scoped``, which the model jobs import (``model-jobs-fenced``).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanRevision
from traen.db.plan_item_models import PlanItemRevision
from traen.timezone import utc_stamp


def changes_by_others(s: Session, since: dt.datetime, *, than: str) -> int:
    """The revisions written after ``since`` in the sessions' and the items' trails by any author other
    than ``than``, one sum. The sessions' ``ts`` is text of one shape (``utc_stamp``), compared as text."""
    sessions = select(func.count()).select_from(PlanRevision).where(
        PlanRevision.ts > utc_stamp(since), PlanRevision.author != than)
    items = select(func.count()).select_from(PlanItemRevision).where(
        PlanItemRevision.ts > since, PlanItemRevision.author != than)
    return s.execute(sessions).scalar_one() + s.execute(items).scalar_one()
