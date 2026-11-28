"""The evidence key names the RAW activity, and the re-key planner is pure.

No database. The planner is the logic the ``a9c2e4f7b1d3`` migration runs per
tenant; every rule it promises is pinned here as a table of inputs and outputs,
so the migration's behaviour on the live ledger is decided by a unit test rather
than discovered in a release command.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from traen.analytics.capability.evidence_key import (
    RAW_ACTIVITY_REF,
    StoredPeakObservation,
    parse_peak_evidence_key,
    peak_evidence_ref,
    plan_peak_key_rewrite,
)

#: The legacy evidence_ref field: a result id, re-minted by every transform.
LEGACY_RESULT_REF = "activity_result_id"

ATHLETE = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
OTHER = uuid.UUID("00000000-0000-0000-0000-0000000000a2")
RAW = uuid.UUID("11111111-1111-1111-1111-111111111111")
RESULT = uuid.UUID("22222222-2222-2222-2222-222222222222")
RESULT_TWIN = uuid.UUID("33333333-3333-3333-3333-333333333333")
DEAD = uuid.UUID("44444444-4444-4444-4444-444444444444")
LIVE = {RESULT: RAW, RESULT_TWIN: RAW}
T0 = datetime(2026, 8, 1, tzinfo=timezone.utc)


def _legacy(result_id: uuid.UUID, anchor: str = "1200s", **over) -> StoredPeakObservation:
    """A row as the pre-re-key deriver wrote it: keyed and referenced by result id."""
    kwargs = dict(
        id=uuid.uuid4(), athlete_id=ATHLETE,
        evidence_key=f"peak:{result_id}:sustained_power:{anchor}",
        evidence_ref={LEGACY_RESULT_REF: str(result_id)},
    )
    kwargs.update(over)
    return StoredPeakObservation(**kwargs)


def _current(raw_id: uuid.UUID, anchor: str = "1200s", **over) -> StoredPeakObservation:
    """A row as the deriver writes it now."""
    kwargs = dict(
        id=uuid.uuid4(), athlete_id=ATHLETE,
        evidence_key=f"peak:{raw_id}:sustained_power:{anchor}",
        evidence_ref={RAW_ACTIVITY_REF: str(raw_id)},
    )
    kwargs.update(over)
    return StoredPeakObservation(**kwargs)


# ── the formats ─────────────────────────────────────────────────────────────


def test_peak_ref_names_the_raw_only():
    """No convenience copy of the result id: it would be dead after the next
    transform, and a stale id that looks joinable is worse than none."""
    assert peak_evidence_ref(RAW) == {RAW_ACTIVITY_REF: str(RAW)}
    assert LEGACY_RESULT_REF not in peak_evidence_ref(RAW)


def test_a_race_key_is_not_a_peak_key():
    assert parse_peak_evidence_key("race:r_4dcd2da54c:l_1a2b3c4d5e") is None


def test_parse_round_trips_and_rejects_malformed_keys():
    parsed = parse_peak_evidence_key(f"peak:{RAW}:sustained_speed:5000m")
    assert parsed is not None
    assert (parsed.activity_id, parsed.measure, parsed.anchor_label) == (RAW, "sustained_speed", "5000m")
    assert parse_peak_evidence_key("peak:abc:sustained_power:1200s") is None
    assert parse_peak_evidence_key(f"peak:{RAW}:sustained_power") is None
    assert parse_peak_evidence_key("manual:1") is None


# ── the planner ─────────────────────────────────────────────────────────────


def test_a_live_legacy_row_is_rewritten_onto_its_raw():
    row = _legacy(RESULT)
    plan = plan_peak_key_rewrite([row], raw_id_for_result=LIVE)
    assert plan.counts == {
        "rewritten": 1, "deleted": 0, "already_raw_keyed": 0, "unmappable": 0,
        "other": 0, "collisions_resolved": 0, "collisions_skipped": 0,
    }
    (rewrite,) = plan.rewrites
    assert rewrite.observation_id == row.id
    assert rewrite.athlete_id == ATHLETE
    assert rewrite.evidence_key == f"peak:{RAW}:sustained_power:1200s"
    assert rewrite.evidence_ref == {RAW_ACTIVITY_REF: str(RAW)}


def test_a_row_already_in_the_new_form_is_untouched():
    """Idempotency: running the migration twice changes nothing the second time."""
    plan = plan_peak_key_rewrite([_current(RAW)], raw_id_for_result=LIVE)
    assert plan.rewrites == [] and plan.deletions == []
    assert plan.already_raw_keyed == 1


def test_a_dead_result_id_is_left_alone_and_counted():
    """No record says which raw a deleted result belonged to, so no guess is
    made. `--rebuild` sweeps the uncited ones; a cited one is evidence of record."""
    for cited in (False, True):
        plan = plan_peak_key_rewrite([_legacy(DEAD, cited=cited)], raw_id_for_result=LIVE)
        assert plan.rewrites == [] and plan.deletions == []
        assert plan.unmappable == 1


def test_non_peak_keys_are_not_the_planners_business():
    rows = [
        StoredPeakObservation(id=uuid.uuid4(), athlete_id=ATHLETE, evidence_key="race:r_1:l_1"),
        StoredPeakObservation(id=uuid.uuid4(), athlete_id=ATHLETE, evidence_key="manual:1"),
    ]
    plan = plan_peak_key_rewrite(rows, raw_id_for_result=LIVE)
    assert plan.other == 2 and plan.rewrites == [] and plan.deletions == []


def test_collision_with_a_row_the_new_code_already_derived_keeps_the_new_row():
    """A legacy row and a current-form row for the same raw and anchor would land
    on one key. The current-form row is the freshest description of the effort:
    it survives, the legacy twin is deleted, and the deletion is ordered before
    any rewrite so the unique constraint never sees both."""
    legacy, current = _legacy(RESULT), _current(RAW)
    plan = plan_peak_key_rewrite([legacy, current], raw_id_for_result=LIVE)
    assert plan.collisions_resolved == 1
    assert plan.deletions == [legacy.id]
    assert plan.rewrites == []
    assert plan.already_raw_keyed == 1


def test_collision_between_two_live_legacy_twins_keeps_the_most_recently_refreshed():
    """The 2026-08-12 shape: a raw carrying two result rows, each with its own
    observation. One is re-keyed, the other deleted."""
    older = _legacy(RESULT, updated_at=T0)
    newer = _legacy(RESULT_TWIN, updated_at=T0 + timedelta(days=1))
    plan = plan_peak_key_rewrite([older, newer], raw_id_for_result=LIVE)
    assert plan.collisions_resolved == 1
    assert plan.deletions == [older.id]
    assert [r.observation_id for r in plan.rewrites] == [newer.id]
    assert plan.rewrites[0].evidence_key == f"peak:{RAW}:sustained_power:1200s"


def test_a_cited_twin_is_the_keeper_whatever_its_form_or_age():
    """A cited row can never be deleted, so it must be the one that survives —
    even when an uncited twin is newer or already in the new form."""
    cited = _legacy(RESULT, cited=True, updated_at=T0)
    newer = _current(RAW, updated_at=T0 + timedelta(days=1))
    plan = plan_peak_key_rewrite([cited, newer], raw_id_for_result=LIVE)
    assert plan.deletions == [newer.id]
    assert [r.observation_id for r in plan.rewrites] == [cited.id]
    assert plan.collisions_resolved == 1


def test_two_cited_twins_are_skipped_whole():
    """Deleting either would void an audit trail, so the group is left exactly as
    it is and counted — the one outcome the migration refuses to decide."""
    first = _legacy(RESULT, cited=True)
    second = _legacy(RESULT_TWIN, cited=True)
    plan = plan_peak_key_rewrite([first, second], raw_id_for_result=LIVE)
    assert plan.rewrites == [] and plan.deletions == []
    assert plan.collisions_skipped == 1


def test_the_same_key_under_two_athletes_is_not_a_collision():
    """The unique constraint is (athlete_id, evidence_key): two tenants may hold
    identical keys, so grouping on the key alone would merge them."""
    mine = _legacy(RESULT)
    theirs = _legacy(RESULT, athlete_id=OTHER)
    plan = plan_peak_key_rewrite([mine, theirs], raw_id_for_result=LIVE)
    assert plan.collisions_resolved == 0 and plan.deletions == []
    assert {r.athlete_id for r in plan.rewrites} == {ATHLETE, OTHER}


def test_ties_resolve_deterministically():
    """Same form, same age, nothing cited: the id decides, so two runs of the
    planner over the same rows agree."""
    a = _legacy(RESULT, id=uuid.UUID(int=1))
    b = _legacy(RESULT_TWIN, id=uuid.UUID(int=2))
    first = plan_peak_key_rewrite([a, b], raw_id_for_result=LIVE)
    second = plan_peak_key_rewrite([b, a], raw_id_for_result=LIVE)
    assert first.deletions == second.deletions == [b.id]
    assert [r.observation_id for r in first.rewrites] == [a.id]
