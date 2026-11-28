"""question_register + message_replies — the agent design's G7 (question register, input router)

- ``question_register`` (athlete-scoped, RLS + FORCE): one row per open question — its
  owner, the evidence that would settle it, a follow-up date and an outcome
  (``traen.db.interactions_models.RegisterEntry``). Never deleted.
- ``message_replies`` (athlete-scoped, RLS + FORCE): the athlete's reply to a coach
  message, verbatim (``traen.db.interactions_models.MessageReply``).

Stacked on the current head (never an edit of an existing migration). Two new tables:
no rows change.

Revision ID: b4d6f8a0c2e5
Revises: a7c9e1b3d5f2
Create Date: 2026-09-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "b4d6f8a0c2e5"
down_revision: str | None = "a7c9e1b3d5f2"
branch_labels: str | None = None
depends_on: str | None = None

_SCOPED_TABLES = ("question_register", "message_replies")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "question_register",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("owner", sa.Text(), nullable=False),
        sa.Column("settled_by", sa.Text(), nullable=False),
        sa.Column("follow_up_on", sa.Date(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("question_id", sa.Text(), nullable=True),
        sa.Column("answer_state", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), server_default="open", nullable=False),
        sa.Column("outcome_note", sa.Text(), nullable=True),
        sa.Column("settled_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("run_key", sa.Text(), nullable=True),
        sa.Column("created_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        _athlete_id(),
        sa.CheckConstraint(_in("answer_state", ("not_asked", "awaiting", "answered", "missing")),
                           name="ck_register_answer_state"),
        sa.CheckConstraint(_in("outcome", ("open", "unresolved", "answered", "dropped")), name="ck_register_outcome"),
        sa.CheckConstraint("(outcome = 'open') OR (outcome_note IS NOT NULL)", name="ck_register_outcome_note"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["question_id"], ["questions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "source_key", name="uq_register_source"),
    )
    op.create_index(op.f("ix_question_register_athlete_id"), "question_register", ["athlete_id"], unique=False)
    op.create_index(op.f("ix_question_register_question_id"), "question_register", ["question_id"], unique=False)
    op.create_index("ix_register_owner_outcome", "question_register", ["athlete_id", "owner", "outcome"],
                    unique=False)

    op.create_table(
        "message_replies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), server_default="athlete", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        _athlete_id(),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], ["email_log.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_message_replies_athlete_id"), "message_replies", ["athlete_id"], unique=False)
    op.create_index(op.f("ix_message_replies_message_id"), "message_replies", ["message_id"], unique=False)

    # RLS: the tenant policy of the rest of the athlete-scoped store. The traen role
    # owns the tables, so FORCE is required; db/session.py stamps app.athlete_id.
    for table in _SCOPED_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )


def downgrade() -> None:
    for table in _SCOPED_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index(op.f("ix_message_replies_message_id"), table_name="message_replies")
    op.drop_index(op.f("ix_message_replies_athlete_id"), table_name="message_replies")
    op.drop_table("message_replies")
    op.drop_index("ix_register_owner_outcome", table_name="question_register")
    op.drop_index(op.f("ix_question_register_question_id"), table_name="question_register")
    op.drop_index(op.f("ix_question_register_athlete_id"), table_name="question_register")
    op.drop_table("question_register")
