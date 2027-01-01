"""The athlete's own write of their week, from their Profile (``traen.app.schedule_api``), as ``entry_edit`` makes it.

All of an entry is the athlete's (``traen.plan.schedule_own``). A planned day that now falls outside their week says so
(``traen.plan.my_week``); nothing is moved for it.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any, Final

from sqlalchemy.orm import Session

from traen.coach.items import frozen
from traen.coach.items.entry_edit import CHANGED, INVALID, OwnKind
from traen.coach.items.own_edit import OwnEditRefused
from traen.coach.items.write import Placed, after_call_fault
from traen.plan import schedule_own
from traen.schemas.plan_items import SCHEDULE_OWN_FIELDS, ScheduleFormat, canonical

_OVER: Final = "These days are over, so they can't be changed any more."
_DAY_PAST: Final = "The last day has passed. Choose today or a later day."


def _guard(session: Session, entry_id: str, before: Mapping[str, Any] | None, item: ScheduleFormat,
           today: dt.date) -> None:
    """An entry keeps its type; the frozen guard and the week as a whole take it; and it is not over already."""
    after = canonical(item)
    if before is not None:
        if before.get("schedule_type") != item.schedule_type:
            raise OwnEditRefused("ENTRY_INVALID", INVALID)
        if frozen.refusal(dict(before), after, kind="schedule", today=today) is not None:
            raise OwnEditRefused("SCHEDULE_CLOSED", _OVER)
    if schedule_own.days_past(after, today):
        raise OwnEditRefused("SCHEDULE_DAY_PAST", _DAY_PAST)
    if after_call_fault(session, [Placed(item_id=entry_id, item=item)]) is not None:
        raise OwnEditRefused("ENTRY_CHANGED", CHANGED)  # another time per day stands by now


SCHEDULE: Final = OwnKind(
    kind="schedule", fields=SCHEDULE_OWN_FIELDS, changed_fields=schedule_own.changed_fields,
    before_change=lambda versions, today: schedule_own.before_change(versions, today=today),
    reason=schedule_own.reason, gone="This is no longer in your week.", guard=_guard)
