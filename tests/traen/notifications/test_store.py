"""The notification store: idempotent devices, RLS-scoped rows, lazy switches."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from tests.traen.notifications.helpers import device_keys
from traen.db.context import use_athlete
from traen.db.notification_models import PushSubscription
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.notifications import store
from traen.notifications.kinds import NotificationKind

ENDPOINT = "https://web.push.apple.com/QAbc"


def test_reposting_the_same_endpoint_refreshes_the_one_row():
    aid = provision_user("a@example.com")
    first, second = device_keys(), device_keys()
    with use_athlete(aid), open_session() as s:
        a = store.upsert_subscription(s, endpoint=ENDPOINT, user_agent="iPhone Safari", **first)
        store.mark_failed(s, a.id, "push service answered 500")
        seen_before = a.last_seen_at
    with use_athlete(aid), open_session() as s:
        b = store.upsert_subscription(s, endpoint=ENDPOINT, **second)  # no user agent this time
        assert b.id == a.id  # the same device, not a second row
        assert b.p256dh == second["p256dh"]  # a rotated key is taken
        assert b.user_agent == "iPhone Safari"  # an absent label keeps the known one
        assert b.last_error is None  # a device that came back is a live device
        assert b.last_seen_at >= seen_before
        assert len(store.list_subscriptions(s)) == 1


def test_devices_are_athlete_scoped():
    a, b = provision_user("a@example.com"), provision_user("b@example.com")
    with use_athlete(a), open_session() as s:
        store.upsert_subscription(s, endpoint=ENDPOINT, **device_keys())
    with use_athlete(b), open_session() as s:
        assert store.list_subscriptions(s) == []
        # The same endpoint under another athlete is another device row (the
        # unique key is per athlete), and the other athlete cannot remove it.
        store.upsert_subscription(s, endpoint=ENDPOINT, **device_keys())
    with use_athlete(a), open_session() as s:
        [mine] = store.list_subscriptions(s)
    with use_athlete(b), open_session() as s:
        assert store.remove_subscription(s, mine.id) is False
    with use_athlete(a), open_session() as s:
        assert store.remove_subscription(s, mine.id) is True
        assert s.execute(select(PushSubscription)).scalars().all() == []


def test_switches_default_on_without_a_row_and_flip_on_first_write():
    aid = provision_user("a@example.com")
    with use_athlete(aid), open_session() as s:
        assert store.get_preferences(s) is None
        assert {kind.value: store.enabled(None, kind) for kind in store.SWITCHABLE_KINDS} == {
            "question": True, "plan_change": True,
        }
        assert store.enabled(None, NotificationKind.TEST) is True
        row = store.set_preferences(s, {"plan_change": False})
        assert store.enabled(row, NotificationKind.PLAN_CHANGE) is False
        assert store.enabled(row, NotificationKind.QUESTION) is True
        assert store.enabled(row, NotificationKind.TEST) is True  # never switchable
    with use_athlete(aid), open_session() as s:
        assert store.enabled(store.get_preferences(s), NotificationKind.PLAN_CHANGE) is False


def test_an_unknown_kind_is_refused():
    aid = provision_user("a@example.com")
    with use_athlete(aid), open_session() as s:
        with pytest.raises(ValueError, match="unknown notification kinds"):
            store.set_preferences(s, {"weather": True})
