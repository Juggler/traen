"""How a derived observation was IDENTIFIED: the evidence key, and the re-key planner.

The module serves only the applied migration ``a9c2e4f7b1d3``, which imports
``PEAK_KEY_PREFIX``, ``StoredPeakObservation`` and ``plan_peak_key_rewrite`` on every fresh
``traen coach upgrade``, so those and what they use must stay importable; nothing else is
kept. The deriver that minted these keys left in #662 (WP30), and the table it wrote,
``capability_observations``, was dropped by ``c07893e12031`` (WP32); the rest of this
docstring is the history the migration's rules rest on.

One module, because three things had to agree about the key and did not:

- ``derive.py`` minted it for peak-derived rows,
- ``race_observation.py`` minted it for race rows,
- the migration that re-keyed the live ledger had to produce the SAME string the
  deriver would produce on its next run, or a refresh after the migration inserted
  a parallel population instead of updating in place — the exact failure this
  module existed to end.

THE KEY NAMES THE RAW ACTIVITY, NEVER THE RESULT ROW
====================================================

``peak:{raw_activity_id}:{measure}:{anchor}``. Gap 1's PR-2 note chose
``ActivityResult.id`` "so a rebuild converges", assuming the activity row
survives a retransform. It does not: ``SyncService._transform_raw`` DELETES the
result row and inserts a fresh one, so every ``traen db retransform`` (and the
windowed retransform a sync performs when a late FIT arrives) minted new result
ids, every stored key referenced a dead id, a plain ``capability refresh``
reported ``updated 0`` and inserted a parallel population under the new ids,
and the ledger double-counted until somebody ran ``--rebuild`` (2026-07-31:
1 990 stale rows; 2026-08-12: the whole ledger re-minted; 2026-08-22: 160
doubled rows in one athlete's 180-day window, ``n_observations`` reading 2x).

``raw_activities.id`` is updated in place by both a re-sync and a retransform
and is never re-minted — which is why ``session_reports`` and the commitment
attribution already key on it. The race key (``race:{race_id}:{leg_id}``) never
had the problem: a race id is minted once and is immutable by construction.

The key's length is the reason the prefix could not change to mark the new
form: ``peak:`` + a 36-character uuid + ``:sustained_speed:10000m`` is exactly
the column's 64 characters. So an old-form and a new-form key are told apart
by WHAT THE UUID RESOLVES TO (a result id or a raw id) and by ``evidence_ref``,
which names the raw under ``raw_activity_id`` and the result under the legacy
``activity_result_id`` — never both.

WHY THE ID IS NOT RE-MINTED WITH THE KEY
========================================

A derived row's primary key was ``uuid5(namespace, evidence_key)`` so that a
first derivation of new evidence landed on a deterministic row. The migration
rewrites keys, not ids: an observation's id was then the target of two tenant-bound
foreign keys (``capability_target_assessments.current_observation_id``,
``capability_assessment_evidence.observation_id``, both tables since dropped), and the
upsert in ``refresh_observations`` (removed in #662) matched on the KEY, so a row whose id
no longer equalled ``uuid5(key)`` was still found and updated in place. The key, never
the id recomputed from it, was the lookup.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

PEAK_KEY_PREFIX = "peak:"

#: The evidence_ref field that names the durable source activity. A legacy ref named
#: the result under ``activity_result_id`` instead.
RAW_ACTIVITY_REF = "raw_activity_id"

_CFG = ConfigDict(extra="forbid")


def peak_evidence_ref(raw_activity_id: uuid.UUID) -> dict:
    """What a peak-derived row records about its source: the raw activity, only.

    Deliberately NOT the current ``ActivityResult.id``: a convenience copy goes
    stale at the next transform, and a stale id that looks joinable is worse
    than no id.
    """
    return {RAW_ACTIVITY_REF: str(raw_activity_id)}


class PeakEvidenceKey(BaseModel):
    """A peak key, parsed. ``activity_id`` is whichever uuid the key carries —
    a raw id in the current form, a result id in the legacy form."""

    model_config = _CFG

    activity_id: uuid.UUID
    measure: str
    anchor_label: str


def parse_peak_evidence_key(evidence_key: str) -> PeakEvidenceKey | None:
    """``None`` for anything that is not a well-formed peak key (a race key, say)."""
    if not evidence_key.startswith(PEAK_KEY_PREFIX):
        return None
    parts = evidence_key[len(PEAK_KEY_PREFIX):].split(":")
    if len(parts) != 3:
        return None
    try:
        activity_id = uuid.UUID(parts[0])
    except ValueError:
        return None
    if not parts[1] or not parts[2]:
        return None
    return PeakEvidenceKey(activity_id=activity_id, measure=parts[1], anchor_label=parts[2])


# ── the re-key planner (pure; the migration and its test both call it) ──────


class StoredPeakObservation(BaseModel):
    """One ``capability_observations`` row as migration ``a9c2e4f7b1d3`` reads it."""

    model_config = _CFG

    id: uuid.UUID
    athlete_id: uuid.UUID
    evidence_key: str
    evidence_ref: dict | None = None
    #: Referenced by ``capability_assessment_evidence`` or cited as an assessment's
    #: ``current_observation_id`` when the migration ran. It never deleted a cited row.
    cited: bool = False
    updated_at: datetime | None = None


class KeyRewrite(BaseModel):
    model_config = _CFG

    observation_id: uuid.UUID
    athlete_id: uuid.UUID
    evidence_key: str
    evidence_ref: dict


class PeakKeyRewritePlan(BaseModel):
    """What the migration will do, and the counts it logs.

    ``deletions`` are applied BEFORE ``rewrites``: a collision loser that already
    holds the target key (a row derived by the new code) must be gone before the
    keeper's UPDATE lands on ``ux_cap_obs_evidence_key``.
    """

    model_config = _CFG

    rewrites: list[KeyRewrite] = Field(default_factory=list)
    deletions: list[uuid.UUID] = Field(default_factory=list)
    #: Already in the raw-keyed form; untouched. Makes the migration idempotent.
    already_raw_keyed: int = 0
    #: Legacy form whose result id no longer exists. Left untouched and counted:
    #: the next ``capability refresh --rebuild`` (a command removed in #662) swept
    #: the uncited ones, and a cited one was evidence of record and stayed.
    unmappable: int = 0
    #: Not a peak key at all (race, outcome…); untouched.
    other: int = 0
    #: Collision groups resolved: one keeper re-keyed, the rest deleted.
    collisions_resolved: int = 0
    #: Collision groups left entirely untouched because more than one member is
    #: cited — deleting either would void an audit trail.
    collisions_skipped: int = 0

    @property
    def counts(self) -> dict[str, int]:
        return {
            "rewritten": len(self.rewrites),
            "deleted": len(self.deletions),
            "already_raw_keyed": self.already_raw_keyed,
            "unmappable": self.unmappable,
            "other": self.other,
            "collisions_resolved": self.collisions_resolved,
            "collisions_skipped": self.collisions_skipped,
        }


class _Candidate(BaseModel):
    model_config = _CFG

    row: StoredPeakObservation
    raw_activity_id: uuid.UUID
    measure: str
    anchor_label: str
    already_raw_keyed: bool


def _keeper_rank(candidate: _Candidate) -> tuple:
    """Who survives a collision. Lower sorts first.

    1. A cited row — it cannot be deleted, so it must be the keeper.
    2. A row already in the raw-keyed form — it was derived by the current
       code, so it is the freshest description of the effort.
    3. The most recently refreshed row.
    4. The id, so the choice is deterministic when everything above ties.
    """
    row = candidate.row
    updated = row.updated_at.timestamp() if row.updated_at is not None else float("-inf")
    return (
        0 if row.cited else 1,
        0 if candidate.already_raw_keyed else 1,
        -updated,
        str(row.id),
    )


def plan_peak_key_rewrite(
    rows: Iterable[StoredPeakObservation],
    *,
    raw_id_for_result: Mapping[uuid.UUID, uuid.UUID],
) -> PeakKeyRewritePlan:
    """Decide, row by row, how the legacy result-keyed ledger becomes raw-keyed.

    ``raw_id_for_result`` maps every LIVE ``activity_results.id`` to its
    ``raw_activity_id``. A legacy key whose result id is absent from it is dead
    and is left alone — there is no record of which raw a deleted result
    belonged to, and guessing from dates would be the "unknown becomes a
    number" failure gap 1 refuses.

    Collisions are grouped per ``(athlete_id, target key)``: the unique
    constraint is ``(athlete_id, evidence_key)``, and two athletes may hold the
    same key legitimately, so grouping on the key alone would merge tenants.
    """
    plan = PeakKeyRewritePlan()
    groups: dict[tuple[uuid.UUID, str], list[_Candidate]] = {}

    for row in rows:
        parsed = parse_peak_evidence_key(row.evidence_key)
        if parsed is None:
            plan.other += 1
            continue
        ref = row.evidence_ref or {}
        if ref.get(RAW_ACTIVITY_REF) == str(parsed.activity_id):
            candidate = _Candidate(
                row=row, raw_activity_id=parsed.activity_id, measure=parsed.measure,
                anchor_label=parsed.anchor_label, already_raw_keyed=True,
            )
        else:
            raw_id = raw_id_for_result.get(parsed.activity_id)
            if raw_id is None:
                plan.unmappable += 1
                continue
            candidate = _Candidate(
                row=row, raw_activity_id=raw_id, measure=parsed.measure,
                anchor_label=parsed.anchor_label, already_raw_keyed=False,
            )
        target = (
            f"{PEAK_KEY_PREFIX}{candidate.raw_activity_id}:"
            f"{candidate.measure}:{candidate.anchor_label}"
        )
        groups.setdefault((row.athlete_id, target), []).append(candidate)

    for (athlete_id, target), candidates in groups.items():
        if len(candidates) == 1:
            only = candidates[0]
            if only.already_raw_keyed:
                plan.already_raw_keyed += 1
            else:
                plan.rewrites.append(KeyRewrite(
                    observation_id=only.row.id, athlete_id=athlete_id,
                    evidence_key=target, evidence_ref=peak_evidence_ref(only.raw_activity_id),
                ))
            continue

        if sum(1 for c in candidates if c.row.cited) > 1:
            plan.collisions_skipped += 1
            continue

        ordered = sorted(candidates, key=_keeper_rank)
        keeper, losers = ordered[0], ordered[1:]
        plan.collisions_resolved += 1
        plan.deletions.extend(loser.row.id for loser in losers)
        if keeper.already_raw_keyed:
            plan.already_raw_keyed += 1
        else:
            plan.rewrites.append(KeyRewrite(
                observation_id=keeper.row.id, athlete_id=athlete_id,
                evidence_key=target, evidence_ref=peak_evidence_ref(keeper.raw_activity_id),
            ))
    return plan
