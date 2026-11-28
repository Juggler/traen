"""The kinds vocabulary stays in lockstep with the switch columns and the copy."""

from __future__ import annotations

from sqlalchemy import Boolean

from traen.db.notification_models import NotificationPreference
from traen.notifications.kinds import KIND_COPY, SHOWN_KINDS, SWITCHABLE_KINDS, NotificationKind, kind_copy


def _switch_columns() -> set[str]:
    return {
        c.name for c in NotificationPreference.__table__.columns
        if isinstance(c.type, Boolean)
    }


def test_every_switchable_kind_is_a_boolean_column_and_vice_versa():
    assert {k.value for k in SWITCHABLE_KINDS} == _switch_columns()


def test_the_test_send_has_no_switch():
    assert NotificationKind.TEST not in SWITCHABLE_KINDS
    assert NotificationKind.TEST not in KIND_COPY


def test_every_switch_carries_athlete_facing_copy():
    for kind in SWITCHABLE_KINDS:
        copy = kind_copy(kind)
        assert copy.kind is kind and copy.label and copy.description.endswith(".")


def test_the_card_shows_check_ins_and_plan_changes_and_nothing_else():
    """The two kinds a live producer sends (create_check_in; put_sessions, plan_revert),
    in the card's order, worded for the athlete without a coach in them."""
    assert SHOWN_KINDS == (NotificationKind.QUESTION, NotificationKind.PLAN_CHANGE)
    assert set(SHOWN_KINDS) == set(SWITCHABLE_KINDS)
    assert [kind_copy(k).label for k in SHOWN_KINDS] == ["Check-ins", "Plan changes"]
    assert not any("coach" in (kind_copy(k).label + kind_copy(k).description).lower() for k in SHOWN_KINDS)
