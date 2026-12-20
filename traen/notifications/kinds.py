"""The closed vocabulary of notification kinds, and the copy each switch shows.

One list, read by three places: the preference columns on
``notification_preferences`` (one Boolean per switchable kind — asserted in
lockstep by ``tests/traen/notifications/test_kinds.py``), the profile card
(served through ``GET /api/notifications`` so the UI never carries its own
copy), and the dispatcher (which consults the matching switch before a send).

The card shows :data:`SHOWN_KINDS` — the two switches: check-ins (a check-in the athlete's
Claude scheduled, and the evening reminder when one on Today is still unanswered) and a plan
change it wrote.

A kind is governed by one switch (:func:`switch_for`): ``CHECK_IN_REMINDER`` by the check-ins
switch, since both are about the questions on Today, so turning check-ins off silences both.
``TEST`` has no switch: it is the athlete pressing "send a test" on the card, which is consent
enough for that one message.
"""

from __future__ import annotations

import enum

from pydantic import BaseModel, ConfigDict


class NotificationKind(str, enum.Enum):
    QUESTION = "question"  # create_check_in scheduled a check-in, or update_check_in moved one
    PLAN_CHANGE = "plan_change"  # put_sessions, put_plan_items or plan_revert changed the plan
    # The evening reminder (traen/notifications/evening.py): a check-in Today asks is still unanswered.
    CHECK_IN_REMINDER = "check_in_reminder"
    TEST = "test"  # the athlete's own test send from the profile card
    # The in-app coach answered while the athlete was away from the Coach screen (traen.chat.turns). No
    # switch: the athlete asked the question, which is consent enough to hear that the answer is in.
    COACH_REPLY = "coach_reply"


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
        description="A new check-in is on your dashboard, or today's is still unanswered at 8 pm.",
    ),
    NotificationKind.PLAN_CHANGE: KindCopy(
        kind=NotificationKind.PLAN_CHANGE,
        label="Plan changes",
        description="A planned session was added, changed, moved or removed, or your plan was updated.",
    ),
}


def kind_copy(kind: NotificationKind) -> KindCopy:
    return KIND_COPY[kind]


#: The kinds sent under another kind's switch: the reminder is a check-in push, on the check-ins switch.
_SWITCHED_BY: dict[NotificationKind, NotificationKind] = {
    NotificationKind.CHECK_IN_REMINDER: NotificationKind.QUESTION,
}


def switch_for(kind: NotificationKind) -> NotificationKind | None:
    """The switch that governs ``kind`` (a member of :data:`SWITCHABLE_KINDS`), or None for a kind
    no switch governs (``TEST``, ``COACH_REPLY``)."""
    switch = _SWITCHED_BY.get(kind, kind)
    return switch if switch in SWITCHABLE_KINDS else None
