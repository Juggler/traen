"""plan_weeks.readiness_rules + plan_weeks.rule_outcomes — the weekly -> daily edge (#362)

Revision ID: d7f3a9c2e5b1
Revises: e1f5a9c3d7b2
Create Date: 2026-09-19

The block-design skill has required ``readiness_rules`` in the week record since
the brief's §15.9 (2026-07-29) — "If RPE for Tuesday's easy run was >4, reduce
Thursday's tempo by 20%" — and the week row had nowhere to hold one: ``notes``
and ``structure`` are its only authored columns, so a rule authored on Sunday
had no mechanism on Thursday. Two nullable JSONB lists now ride on the row:

- ``readiness_rules`` — the weekly's structured conditionals (``ReadinessRule``:
  target, condition, action, evaluate_on, expires, when_missing), authored
  through ``put_week``;
- ``rule_outcomes`` — what the daily did with each one on the day it was due
  (``RuleOutcome``: rule_id, date, outcome, observed), written only through the
  scoped ``record_rule_outcome`` verb and carried forward by every ``put_week``.

NULL on both is "nothing authored / nothing recorded", exactly what every
existing row means; the loader reads NULL as an empty list.

Stacked on the current head (never an edit of an existing migration: every
migration on ``main`` has already run against production).
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d7f3a9c2e5b1"
down_revision: str | None = "e1f5a9c3d7b2"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    for column in ("readiness_rules", "rule_outcomes"):
        op.add_column(
            "plan_weeks",
            sa.Column(
                column,
                postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
                nullable=True,
            ),
        )


def downgrade() -> None:
    op.drop_column("plan_weeks", "rule_outcomes")
    op.drop_column("plan_weeks", "readiness_rules")
