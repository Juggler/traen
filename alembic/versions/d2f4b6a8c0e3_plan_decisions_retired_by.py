"""plan_decisions.retired_by — who took a decision's subject out of the plan (the phase 2
review of the agent design, P2-02)

A decision whose session or block leaves the plan is retired. Until now the row said
only that ("its session left the plan"), so a key session the chat or the daily removed
read exactly like the weekly author's own retirement of it, and the learning digest
(G11) would score the author's expectation as if the author had dropped it. The removing
write's author now rides on the row (``retired_by``), and its reason in
``retired_reason``; a retired row must name who retired it.

Stacked on the current head (never an edit of an existing migration). A nullable column
and a CHECK that every existing row already satisfies (no decision has been retired in
production: G6 is not merged). No rows change.

Revision ID: d2f4b6a8c0e3
Revises: c6e8a0b2d4f7
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d2f4b6a8c0e3"
down_revision: str | None = "c6e8a0b2d4f7"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("plan_decisions", sa.Column("retired_by", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_plan_decision_retired_names_who", "plan_decisions", "(status = 'retired') = (retired_by IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_plan_decision_retired_names_who", "plan_decisions", type_="check")
    op.drop_column("plan_decisions", "retired_by")
