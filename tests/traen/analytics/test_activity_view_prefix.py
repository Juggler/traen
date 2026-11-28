"""``find_activity_by_prefix`` resolves an id prefix in SQL, not by loading the archive."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import event

from tests.traen.activity_fixtures import add_activity
from traen.analytics.activity_view import find_activity_by_prefix
from traen.db.models import ActivityResult


def _activity(session, *, activity_id: uuid.UUID, key: str) -> ActivityResult:
    return add_activity(session, dt.datetime(2026, 8, 1, 7, tzinfo=dt.timezone.utc), minutes=45, key=key,
                        id=activity_id)


def test_prefix_resolves_short_dashed_and_full_forms(db_session):
    a = _activity(db_session, activity_id=uuid.UUID("3099e264-1111-4111-8111-000000000001"), key="a")
    _activity(db_session, activity_id=uuid.UUID("7f00e264-2222-4222-8222-000000000002"), key="b")

    # The 8-char prefix recent_activities publishes, the dashed prefix a user
    # might paste, and the full id — all one row.
    for ref in ("3099e264", "3099E264", "3099e264-1111", str(a.id)):
        found = find_activity_by_prefix(db_session, ref)
        assert found is not None and found.id == a.id, ref

    assert find_activity_by_prefix(db_session, "deadbeef") is None
    assert find_activity_by_prefix(db_session, "") is None


def test_ambiguous_prefix_is_none_not_a_guess(db_session):
    _activity(db_session, activity_id=uuid.UUID("abcd0000-1111-4111-8111-000000000001"), key="a")
    _activity(db_session, activity_id=uuid.UUID("abcd0000-2222-4222-8222-000000000002"), key="b")
    assert find_activity_by_prefix(db_session, "abcd0000") is None
    assert find_activity_by_prefix(db_session, "abcd0000-1111") is not None


def test_lookup_does_not_load_the_whole_archive(db_session):
    for i in range(25):
        _activity(db_session, activity_id=uuid.uuid4(), key=f"k{i}")
    target = _activity(db_session, activity_id=uuid.UUID("0a0a0a0a-3333-4333-8333-000000000003"), key="t")
    db_session.flush()

    statements: list[str] = []

    @event.listens_for(db_session.get_bind(), "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    try:
        found = find_activity_by_prefix(db_session, "0a0a0a0a")
    finally:
        event.remove(db_session.get_bind(), "before_cursor_execute", _capture)

    assert found is not None and found.id == target.id
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1
    # The prefix travels INTO the query; the archive is not fetched and filtered.
    assert "LIKE" in selects[0].upper()
