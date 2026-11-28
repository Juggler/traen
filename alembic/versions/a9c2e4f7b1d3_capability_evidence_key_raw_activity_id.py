"""re-key the capability ledger's peak evidence onto raw_activity_id

Revision ID: a9c2e4f7b1d3
Revises: f5a2c8e14b73
Create Date: 2026-08-22

A DATA migration; the schema does not change. ``capability_observations`` rows
derived from peak efforts carried ``evidence_key = peak:{ActivityResult.id}:…``,
and ``ActivityResult`` rows are deleted and re-inserted by every transform, so
every ``traen db retransform`` left the whole ledger referencing dead ids: a
plain ``capability refresh`` reported ``updated 0``, inserted a parallel
population under the new ids, and the ledger double-counted until somebody ran
``--rebuild`` (2026-07-31, 2026-08-12, 2026-08-22). The deriver now keys on
``raw_activities.id`` (``traen/analytics/capability/evidence_key.py``), which a
transform updates in place. This migration brings the LIVE rows onto that key so
the first refresh after deploy updates them in place instead of minting twins.

Rules, each applied by ``plan_peak_key_rewrite`` (pure; unit-tested):

- **Idempotent.** A row already in the raw-keyed form is untouched.
- **A dead result id is left alone and counted.** There is no record of which
  raw a deleted result belonged to; guessing would be the "unknown becomes a
  number" failure gap 1 refuses. The next ``capability refresh --rebuild``
  sweeps the uncited ones; a cited one is evidence of record and stays.
- **A collision on ``ux_cap_obs_evidence_key`` keeps one row.** When two rows
  would land on the same raw-keyed key (a raw carrying two result rows — the
  2026-08-12 duplicate-collapse shape — or a row the new code already derived
  beside a legacy one), the keeper is the cited row if there is one, else the
  row already in the new form, else the most recently refreshed; the uncited
  losers are deleted BEFORE the keeper is re-keyed. **Never a cited row**: a
  group with more than one cited member is skipped whole and counted.
- **The id is not re-minted.** It is the target of two tenant-bound FKs
  (``capability_target_assessments.current_observation_id``,
  ``capability_assessment_evidence.observation_id``); the upsert in
  ``refresh_observations`` matches on the key, so a row whose id is no longer
  ``uuid5(key)`` is still found.

Tenancy: every scoped table here is under FORCED row-level security. The
migration walks ``athletes`` and enters each tenant's scope with
``set_config('app.athlete_id', …)`` — the shape f6a2b4c8d901 / c9e4f1a7b230 use —
AND names the athlete in every predicate. The second is not redundant: the
production owner role carries BYPASSRLS, under which an unfiltered read would
return every tenant's rows and the collision grouping would cross tenants (two
athletes may legitimately hold the same key; the constraint is per athlete).

Runs inside Alembic's single transaction, so a failure leaves the ledger as it
was. Counts go to stderr (stdout is reserved for ``--json``) and to the
``alembic.runtime.migration`` logger.
"""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections import Counter

import sqlalchemy as sa

from alembic import op

revision = "a9c2e4f7b1d3"
down_revision = "f5a2c8e14b73"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

_PEAK_ROWS = sa.text(
    """
    SELECT co.id, co.athlete_id, co.evidence_key, co.evidence_ref, co.updated_at,
           (EXISTS (SELECT 1 FROM capability_assessment_evidence cae
                     WHERE cae.athlete_id = co.athlete_id AND cae.observation_id = co.id)
            OR EXISTS (SELECT 1 FROM capability_target_assessments cta
                        WHERE cta.athlete_id = co.athlete_id
                          AND cta.current_observation_id = co.id)) AS cited
      FROM capability_observations co
     WHERE co.athlete_id = :aid AND co.evidence_key LIKE :prefix
    """
)
_LIVE_RESULTS = sa.text(
    "SELECT id, raw_activity_id FROM activity_results WHERE athlete_id = :aid"
)
_DELETE = sa.text(
    "DELETE FROM capability_observations WHERE athlete_id = :aid AND id = :id"
)
_REWRITE = sa.text(
    """
    UPDATE capability_observations
       SET evidence_key = :key, evidence_ref = CAST(:ref AS json)
     WHERE athlete_id = :aid AND id = :id
    """
)


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[a9c2e4f7b1d3] {message}\n")


def upgrade() -> None:
    # Imported HERE, not at module level: the auto-merge gate imports every
    # migration module in an environment holding only `alembic` + `sqlalchemy`
    # (`auto-merge.yml`, `--only alembic-single-head`), and this planner is a
    # Pydantic module. A module-level import fails that gate with a
    # ModuleNotFoundError that reads as a second head (2026-08-22, #130).
    # `check_migration_module_imports` in the harness now enforces the rule.
    from traen.analytics.capability.evidence_key import (
        PEAK_KEY_PREFIX,
        StoredPeakObservation,
        plan_peak_key_rewrite,
    )

    bind = op.get_bind()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    totals: Counter = Counter()

    for athlete_id in athlete_ids:
        # The GUC is text; every uuid predicate below is bound as a uuid.UUID so
        # the driver sends the uuid OID and no `uuid = text` inference is needed.
        bind.execute(
            sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)}
        )
        rows = [
            StoredPeakObservation(
                id=row.id, athlete_id=row.athlete_id, evidence_key=row.evidence_key,
                evidence_ref=row.evidence_ref, cited=bool(row.cited), updated_at=row.updated_at,
            )
            for row in bind.execute(
                _PEAK_ROWS, {"aid": athlete_id, "prefix": f"{PEAK_KEY_PREFIX}%"}
            )
        ]
        if not rows:
            continue
        raw_id_for_result: dict[uuid.UUID, uuid.UUID] = {
            row.id: row.raw_activity_id
            for row in bind.execute(_LIVE_RESULTS, {"aid": athlete_id})
        }
        plan = plan_peak_key_rewrite(rows, raw_id_for_result=raw_id_for_result)

        # Deletions first: a collision loser may already hold the keeper's
        # target key, and the unique constraint is checked per statement.
        for observation_id in plan.deletions:
            bind.execute(_DELETE, {"aid": athlete_id, "id": observation_id})
        for rewrite in plan.rewrites:
            bind.execute(
                _REWRITE,
                {
                    "aid": athlete_id,
                    "id": rewrite.observation_id,
                    "key": rewrite.evidence_key,
                    "ref": json.dumps(rewrite.evidence_ref),
                },
            )

        counts = plan.counts
        totals.update(counts)
        _say(
            f"athlete {athlete_id}: {len(rows)} peak rows; "
            + ", ".join(f"{name} {value}" for name, value in counts.items())
        )

    _say(
        f"done over {len(athlete_ids)} athlete(s): "
        + (", ".join(f"{name} {value}" for name, value in totals.items()) or "no peak rows")
    )


def downgrade() -> None:
    """Deliberately a no-op.

    The legacy keys named result ids that may no longer exist, so they cannot be
    reconstructed; and nothing needs them — every derived row is re-derivable by
    ``traen capability refresh --rebuild`` against whichever key format the
    deployed code mints. Downgrading the code without rebuilding would leave the
    raw-keyed rows as stale twins, which is exactly the state ``--rebuild``
    already repairs.
    """
