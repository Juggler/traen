"""plan_revisions.prediction — the immutable prediction record on a session's revision

Session stimulus W2c (the doc's W2 item 6). A prediction that can be recomputed after
the fact is not a prediction: a changed anchor, zone set or table would rewrite what was
expected, and every score would drift with it. So a write that creates or changes a run,
bike or swim session records what it predicts — W1's prescription analysis, the
forecast load and its basis, W2b's expected HR and RPE, with the anchors and their
provenance, the zone sets, the table hashes and the issuing build — on the revision it
cuts, in its own transaction (``traen.analytics.prediction``).

A revision is already written once per write and scoped by RLS (the table has RLS and
FORCE; a column needs no policy), so the record inherits those properties. Nullable:
NULL on every other row, and on every session revision from before this landed, which
reads "not predicted" — nothing is backfilled.

Never edited and never backfilled: a trigger refuses any UPDATE that changes the column,
a set record or a NULL one. The write inserts the revision with its record; a later write
cuts a new revision with a new record instead.

Stacked on the current head (never an edit of an existing migration).

Revision ID: e7b2c9d4f1a6
Revises: d4e8b1f6a3c9
Create Date: 2026-10-02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7b2c9d4f1a6"
down_revision: str | None = "d4e8b1f6a3c9"
branch_labels: str | None = None
depends_on: str | None = None

_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION plan_revision_prediction_immutable()
RETURNS trigger AS $$
BEGIN
    IF NEW.prediction IS DISTINCT FROM OLD.prediction THEN
        RAISE EXCEPTION 'plan revision %: a prediction record is never edited or backfilled (session stimulus W2c)',
            OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER plan_revision_prediction_immutable
    BEFORE UPDATE OF prediction ON plan_revisions
    FOR EACH ROW EXECUTE FUNCTION plan_revision_prediction_immutable();
"""

_TRIGGER_DROP_SQL = """
DROP TRIGGER IF EXISTS plan_revision_prediction_immutable ON plan_revisions;
DROP FUNCTION IF EXISTS plan_revision_prediction_immutable();
"""


def upgrade() -> None:
    op.add_column(
        "plan_revisions",
        sa.Column("prediction", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
    )
    op.execute(_TRIGGER_SQL)


def downgrade() -> None:
    op.execute(_TRIGGER_DROP_SQL)
    op.drop_column("plan_revisions", "prediction")
