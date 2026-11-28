"""The commitment store and its write path — gap 22 §4, §8.1, §8.3.

Two things asserted here are not about commitments at all, and are the reason the
file is longer than the store: the `declared_at` stamp cannot be forged or
refreshed (gap 20 found both directions), and every skip write has a matching
CLEAR exercised (gap 9 lost explicit nulls on three separate paths, each with a
passing set-only test).
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from traen.coach import commitments as store
from traen.db.commitment_models import StandingCommitmentRow
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import session_scope
from traen.plan.commitment_read import list_commitments, to_model
from traen.plan.commitments import StandingCommitment, expand_occurrences

_MON = dt.date(2026, 8, 10)


def _stored(s, commitment_id: str) -> StandingCommitment:
    row = s.execute(select(StandingCommitmentRow).where(StandingCommitmentRow.id == commitment_id)).scalar_one()
    return to_model(row)


def _declaration(**kw) -> StandingCommitment:
    base = {
        "label": "Bike commute",
        "sport": "bike",
        "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "estimated_load": 17.0},
        "load_basis": "device",
        "consumes_availability": False,
        "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45},
    }
    base.update(kw)
    return StandingCommitment.model_validate(base)


# ── round trip ───────────────────────────────────────────────────────────────


def test_a_declaration_round_trips_through_the_store(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=dt.date(2026, 8, 9))
    assert saved.id and saved.id.startswith("c_") and len(saved.id) == 12
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        got = _stored(s, saved.id)
    assert got == saved
    assert got.recurrence.times_per_day == 2
    assert got.expected.estimated_load == 17.0


def test_the_stored_rule_expands_to_the_same_occurrences_as_the_model(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        store.put_commitment(s, _declaration(), today=dt.date(2026, 8, 9))
        rows = list_commitments(s)
    got = expand_occurrences(
        rows, start=_MON, end=_MON + dt.timedelta(days=6), unavailable_sports_by_day={}
    )
    assert len(got) == 10


# ── declared_at: stamped once, never refreshed, never forged ────────────────


def test_declared_at_is_stamped_with_today_not_with_what_the_submission_claimed(engine):
    """Gap 20's finding, in the other store: a declaration made today must not be
    able to present itself as contemporaneous with a week months past."""
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(
            s, _declaration(declared_at="2000-01-01"), today=dt.date(2026, 8, 9)
        )
    assert saved.declared_at == "2026-08-09"


def test_declared_at_survives_an_ordinary_edit_rather_than_moving_to_today(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        first = store.put_commitment(s, _declaration(), today=dt.date(2026, 8, 9))
        edited = store.put_commitment(
            s, _declaration(id=first.id, label="Bike commute (new job)"),
            today=dt.date(2026, 9, 30),
        )
    assert edited.declared_at == "2026-08-09"
    assert edited.label == "Bike commute (new job)"


def test_an_edit_bumps_the_revision(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        first = store.put_commitment(s, _declaration(), today=_MON)
        store.put_commitment(s, _declaration(id=first.id, note="n"), today=_MON)
        row = s.execute(
            select(StandingCommitmentRow).where(StandingCommitmentRow.id == first.id)
        ).scalar_one()
        assert row.revision == 2


# ── ended, never deleted ─────────────────────────────────────────────────────


def test_ending_a_commitment_keeps_the_row(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        ended = store.end_commitment(s, saved.id, on=dt.date(2026, 8, 12))
        assert ended.active_to == dt.date(2026, 8, 12)
        assert len(list_commitments(s, include_ended=True)) == 1
        assert list_commitments(s, include_ended=False) == []


def test_an_ended_commitment_still_expands_for_the_window_it_covered(engine):
    """The whole reason the row survives: a dose window read from March needs last
    spring's commute to still exist."""
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        store.end_commitment(s, saved.id, on=dt.date(2026, 8, 11))
        rows = list_commitments(s)
    got = expand_occurrences(
        rows, start=_MON, end=_MON + dt.timedelta(days=6), unavailable_sports_by_day={}
    )
    assert {o.day for o in got} == {_MON, dt.date(2026, 8, 11)}


def test_the_store_exposes_no_delete_function_at_all():
    """`feedback_never_delete_athlete_data`, made checkable. Ending is the only exit."""
    assert not [n for n in dir(store) if "delete" in n.lower() or "remove" in n.lower()]


def test_ending_before_it_started_is_refused_as_a_correction_not_an_ending(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(active_from=dt.date(2026, 8, 1)), today=_MON)
        with pytest.raises(store.CommitmentError, match="never stood"):
            store.end_commitment(s, saved.id, on=dt.date(2026, 7, 1))


# ── skips: set THEN CLEAR, every time ────────────────────────────────────────


def test_a_skip_can_be_added_and_then_cleared(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        with_skip = store.add_skip(
            s, saved.id, start_date=dt.date(2026, 8, 11), end_date=dt.date(2026, 8, 13),
            reason="Summer holiday", today=dt.date(2026, 8, 1),
        )
        assert len(with_skip.recurrence.skips) == 1
        assert with_skip.recurrence.skips[0].declared_at == "2026-08-01"

        cleared = store.clear_skip(
            s, saved.id, start_date=dt.date(2026, 8, 11), end_date=dt.date(2026, 8, 13),
            reason="summer HOLIDAY",  # the key is casefolded, as gap 20's is
        )
        assert cleared.recurrence.skips == []


def test_clearing_a_skip_that_was_never_declared_is_an_error_not_a_silent_noop(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        with pytest.raises(store.CommitmentError, match="no skip"):
            store.clear_skip(s, saved.id, start_date=_MON, end_date=_MON, reason="nope")


def test_two_skips_over_the_SAME_span_with_different_reasons_both_survive(engine):
    """Gap 20's review found this exact collapse: a span-only key made a valid
    macro uneditable after its first write, because two legitimate declarations
    over one span resolved to one identity."""
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        store.add_skip(s, saved.id, start_date=_MON, end_date=_MON,
                       reason="holiday", today=_MON)
        got = store.add_skip(s, saved.id, start_date=_MON, end_date=_MON,
                             reason="bike in the shop", today=_MON)
    assert {sk.reason for sk in got.recurrence.skips} == {"holiday", "bike in the shop"}


def test_the_same_skip_twice_is_refused(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        store.add_skip(s, saved.id, start_date=_MON, end_date=_MON, reason="holiday", today=_MON)
        with pytest.raises(store.CommitmentError, match="already has a skip"):
            store.add_skip(s, saved.id, start_date=_MON, end_date=_MON,
                           reason="Holiday", today=_MON)


def test_an_existing_skips_declared_at_is_not_refreshed_by_an_unrelated_edit(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        saved = store.put_commitment(s, _declaration(), today=_MON)
        store.add_skip(s, saved.id, start_date=_MON, end_date=_MON,
                       reason="holiday", today=dt.date(2026, 7, 1))
        current = _stored(s, saved.id)
        edited = store.put_commitment(
            s, current.model_copy(update={"note": "unrelated edit"}),
            today=dt.date(2026, 12, 25),
        )
    assert edited.recurrence.skips[0].declared_at == "2026-07-01"


# ── RLS: a commitment is scoped to its athlete ──────────────────────────────


def test_a_commitment_is_invisible_to_another_athlete(engine):
    import uuid as _uuid

    from traen.db.coach import seed_athlete

    other = _uuid.UUID("00000000-0000-0000-0000-0000000000dd")
    with use_athlete(other):
        seed_athlete(engine)
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        store.put_commitment(s, _declaration(), today=_MON)
    with use_athlete(other), session_scope(engine) as s:
        assert list_commitments(s) == []


def test_the_sport_constraint_holds_the_sport_vocabulary():
    # The database's check is the vocabulary's second home (it lives in a migration production ran),
    # so this holds it equal to `SportName`, the one the tools and readers take.
    import re
    from typing import get_args

    from sqlalchemy import CheckConstraint

    from traen.enums import SportName

    (check,) = [
        c
        for c in StandingCommitmentRow.__table__.constraints
        if isinstance(c, CheckConstraint) and c.name == "ck_commitment_sport"
    ]
    assert tuple(re.findall(r"'([a-z]+)'", str(check.sqltext))) == get_args(SportName)
