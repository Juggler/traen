"""The closed vocabulary of notification kinds, and the copy each switch shows.

One list, read by three places: the preference columns on
``notification_preferences`` (one Boolean per switchable kind — asserted in
lockstep by ``tests/traen/notifications/test_kinds.py``), the profile card
(served through ``GET /api/notifications`` so the UI never carries its own
copy), and the dispatcher (which consults the matching switch before a send).

The card shows :data:`SHOWN_KINDS` — the two kinds something live sends: a
check-in the athlete's Claude scheduled and a plan change it wrote.

``TEST`` has no switch: it is the athlete pressing "send a test" on the card,
which is consent enough for that one message.
"""

from __future__ import annotations

import enum

from pydantic import BaseModel, ConfigDict


class NotificationKind(str, enum.Enum):
    QUESTION = "question"  # create_check_in scheduled a check-in, or update_check_in moved one
    PLAN_CHANGE = "plan_change"  # put_sessions, put_plan_items or plan_revert changed the plan
    TEST = "test"  # the athlete's own test send from the profile card


class KindCopy(BaseModel):
    """What the profile card shows beside one switch."""

    model_config = ConfigDict(frozen=True)

    kind: NotificationKind
    label: str
    description: str


#: The kinds that have a switch. Every member here is a Boolean column on
#: ``NotificationPreference``, and the dispatcher honours each one.
SWITCHABLE_KINDS: tuple[NotificationKind, ...] = (
    NotificationKind.QUESTION,
    NotificationKind.PLAN_CHANGE,
)

#: The switches the profile card shows, in its order: the kinds a live producer
#: sends (``create_check_in`` and ``update_check_in``; ``put_sessions``, ``put_plan_items`` and
#: ``plan_revert``). The API reads
#: and flips these and no others.
SHOWN_KINDS: tuple[NotificationKind, ...] = (
    NotificationKind.QUESTION,
    NotificationKind.PLAN_CHANGE,
)

KIND_COPY: dict[NotificationKind, KindCopy] = {
    NotificationKind.QUESTION: KindCopy(
        kind=NotificationKind.QUESTION,
        label="Check-ins",
        description="A new check-in question is on your dashboard.",
    ),
    NotificationKind.PLAN_CHANGE: KindCopy(
        kind=NotificationKind.PLAN_CHANGE,
        label="Plan changes",
        description="A planned session was added, changed, moved or removed, or your plan was updated.",
    ),
}


def kind_copy(kind: NotificationKind) -> KindCopy:
    return KIND_COPY[kind]
