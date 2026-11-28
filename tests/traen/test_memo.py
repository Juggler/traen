"""The request-scoped analytics memo (traen.memo): dedup inside a context,
plain calls outside, no leakage between contexts."""

from __future__ import annotations

from traen.memo import analytics_memo, memo_active, memoized


def test_memoized_computes_once_inside_context():
    calls = []

    def compute():
        calls.append(1)
        return len(calls)

    with analytics_memo():
        assert memoized(("k",), compute) == 1
        assert memoized(("k",), compute) == 1  # cached
        assert memoized(("other",), compute) == 2  # distinct key computes
    assert len(calls) == 2


def test_memoized_is_plain_call_outside_context():
    calls = []
    for _ in range(3):
        memoized(("k",), lambda: calls.append(1))
    assert len(calls) == 3
    assert not memo_active()


def test_contexts_do_not_share_state():
    with analytics_memo():
        assert memoized(("k",), lambda: "first") == "first"
    with analytics_memo():
        assert memoized(("k",), lambda: "second") == "second"


def test_memo_active_flag():
    assert not memo_active()
    with analytics_memo():
        assert memo_active()
    assert not memo_active()


# --- fail-closed tenancy (require_explicit_athlete) -------------------------
# Placed here rather than a new file: small, shares no fixtures.


def test_fail_closed_mode_blocks_scoped_tables_but_not_registry():
    """With require_explicit_athlete() active and NO athlete scope entered:
    registry (unscoped) reads keep working, scoped-table access fails loudly in
    Postgres (the ''::uuid policy cast), and current_athlete_id() raises —
    a forgotten use_athlete() can never silently hit the default tenant.

    Postgres casts the setting when it plans the read or when it reads a row. A pooled connection
    holds a prepared, already-planned read, so on an empty table nothing was cast and the read
    answered nothing, silently (one whole-suite run): one activity is on record first."""
    import datetime as dt

    import pytest
    from sqlalchemy import select

    import traen.db.context as ctx
    from tests.traen.activity_fixtures import add_activity
    from traen.db.identity import User
    from traen.db.models import ActivityResult
    from traen.db.session import open_session

    with ctx.use_athlete(ctx.DEFAULT_ATHLETE_ID), open_session() as s:
        add_activity(s, dt.datetime(2026, 10, 1, 8, 0), key="scoped-row", provider="test")
    ctx.require_explicit_athlete()  # reset by the autouse conftest fixture

    with pytest.raises(ctx.MissingAthleteContextError):
        ctx.current_athlete_id()

    with open_session() as s:  # unscoped registry read still works
        s.execute(select(User.subject)).all()

    with pytest.raises(Exception, match="invalid input syntax|athlete"):
        with open_session() as s:
            s.execute(select(ActivityResult)).all()

    # ...and an explicit scope restores normal behavior.
    with ctx.use_athlete(ctx.DEFAULT_ATHLETE_ID), open_session() as s:
        s.execute(select(ActivityResult)).all()
