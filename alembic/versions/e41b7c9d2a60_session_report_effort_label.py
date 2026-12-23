"""session_reports takes effort_label, fresh and minutes_in_reserve: the session's hardest part (D308)

Three nullable columns and two checks on them. No row is touched: every record stands as "not said". What each
column holds: ``traen/db/session_report_models.py``.

The first statement bounds every lock this takes: after five seconds the upgrade fails instead of queueing
readers behind it, and the deploy can be run again.

**Downgrade** refuses while any record holds an answer: the athlete gave it, and it has no place below this
revision.

Revision ID: e41b7c9d2a60
Revises: d5e2b8c41a07
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e41b7c9d2a60"
down_revision = "d5e2b8c41a07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("session_reports", sa.Column("effort_label", sa.Text(), nullable=True))
    op.add_column("session_reports", sa.Column("fresh", sa.Boolean(), nullable=True))
    op.add_column("session_reports", sa.Column("minutes_in_reserve", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_session_report_effort_label", "session_reports",
        "effort_label IS NULL OR effort_label IN ('all_out', 'race', 'hard', 'normal')",
    )
    op.create_check_constraint(
        "ck_session_report_minutes_in_reserve_range", "session_reports",
        "minutes_in_reserve IS NULL OR (minutes_in_reserve BETWEEN 0 AND 600)",
    )


def downgrade() -> None:
    """Refuses while an answer is held. FORCE hides every row from the owner, the role a downgrade runs as,
    so it is lifted for the count in this same transaction (a refusal rolls the lift back) and set again."""
    bind = op.get_bind()
    op.execute("ALTER TABLE session_reports NO FORCE ROW LEVEL SECURITY")
    held = bind.execute(sa.text(
        "SELECT count(*) FROM session_reports "
        "WHERE effort_label IS NOT NULL OR fresh IS NOT NULL OR minutes_in_reserve IS NOT NULL"
    )).scalar_one()
    op.execute("ALTER TABLE session_reports FORCE ROW LEVEL SECURITY")
    if held:
        raise RuntimeError(f"session_reports holds {held} effort answers of the athlete: they have nowhere to go")
    op.drop_constraint("ck_session_report_minutes_in_reserve_range", "session_reports", type_="check")
    op.drop_constraint("ck_session_report_effort_label", "session_reports", type_="check")
    op.drop_column("session_reports", "minutes_in_reserve")
    op.drop_column("session_reports", "fresh")
    op.drop_column("session_reports", "effort_label")
