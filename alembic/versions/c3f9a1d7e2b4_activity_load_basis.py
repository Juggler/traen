"""activity_results.load_basis replaces the estimated_load boolean

Revision ID: c3f9a1d7e2b4
Revises: d65e554ba82c
Create Date: 2026-09-03

``estimated_load`` was set for hrTSS, for pace-derived load and for the
duration fallback alike, so it read ``true`` on every run and on 100 % of the
last 90 days' load for both athletes (agent-data-pipeline audit §2.4): a flag
that carried no information. ``load_basis`` names the model that produced
``load_score`` instead — ``POWER | HR | PACE | CSS | RPE | PLANNED | EXPLICIT |
DURATION`` (``traen.enums.LoadBasis``; members stored by NAME, the convention
``hr_source`` / ``sporttype`` follow).

The new column is NULL on every existing row and stays that way here: the old
boolean cannot say whether a ``true`` was hr, pace or duration, so no backfill is
guessed from it. NULL means "not derived yet", every reader says so out loud,
and ``traen db retransform`` (§7 item 1 already asks the owner for one) is the
one way history gets a basis — the raw payloads and FIT bytes are stored, so the
transformer recomputes it without a Garmin round-trip.

The boolean is dropped in the same revision (no backward compatibility). Its
dashboard rendering survives as a DERIVED field: ``schemas/activity_detail.py``
keeps ``estimated_load`` and computes it from the basis, so ``web/`` is untouched.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "c3f9a1d7e2b4"
down_revision: str | None = "d65e554ba82c"
branch_labels: str | None = None
depends_on: str | None = None

load_basis_enum = sa.Enum(
    "POWER", "HR", "PACE", "CSS", "RPE", "PLANNED", "EXPLICIT", "DURATION", name="load_basis"
)


def upgrade() -> None:
    # add_column does not create the type on Postgres; do it explicitly.
    load_basis_enum.create(op.get_bind(), checkfirst=True)
    op.add_column("activity_results", sa.Column("load_basis", load_basis_enum, nullable=True))
    op.drop_column("activity_results", "estimated_load")


def downgrade() -> None:
    """Restores the column, not its values.

    The boolean carried no information (the reason this revision exists), so
    there is nothing to reconstruct: it comes back ``false`` everywhere, the
    way a fresh transform would have left a power-based ride. A re-run of
    ``traen db retransform`` on the downgraded code rewrites it honestly.
    """
    op.add_column(
        "activity_results",
        sa.Column("estimated_load", sa.Boolean(), server_default="false", nullable=False),
    )
    op.drop_column("activity_results", "load_basis")
    load_basis_enum.drop(op.get_bind(), checkfirst=True)
