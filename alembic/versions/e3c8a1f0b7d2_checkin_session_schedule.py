"""check-ins asked on planned-session days: questions.on_sport, questions.on_workout_type

A check-in could only be daily, so "worst foot pain on today's long run" was asked every day or
not at all. Two nullable columns name the planned session a ``cadence = 'sessions'`` check-in is
asked on (the sport, and optionally the workout type as the plan stores it), and one CHECK keeps
the three in step: ``sessions`` exactly when ``on_sport`` is set, and a workout type only with a
sport. Every existing row is ``daily`` or ``once`` with both columns NULL, so the CHECK holds on
the rows already stored; nothing is backfilled, nothing dropped. Which days a check-in is asked
is ``traen.interactions.schedule``.

The read-only role's grant step runs after every migration and covers the table as before; the
new columns hold a sport and a workout-type word, never athlete text.

Revision ID: e3c8a1f0b7d2
Revises: c5a19e7f3b20
Create Date: 2026-11-23
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "e3c8a1f0b7d2"
down_revision: str | None = "c5a19e7f3b20"
branch_labels: str | None = None
depends_on: str | None = None

_CHECK = "((cadence = 'sessions') = (on_sport IS NOT NULL)) AND (on_workout_type IS NULL OR on_sport IS NOT NULL)"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column("questions", sa.Column("on_sport", sa.Text(), nullable=True))
    op.add_column("questions", sa.Column("on_workout_type", sa.Text(), nullable=True))
    op.create_check_constraint("ck_question_sessions", "questions", _CHECK)


def downgrade() -> None:
    """Drops the CHECK and the two columns: a ``sessions`` row's planned session is lost, the row
    and its answers stay, asked on no day. Such a row then fails this CHECK on a later upgrade: set
    its ``cadence`` to ``daily`` (or end it) before upgrading again."""
    op.drop_constraint("ck_question_sessions", "questions", type_="check")
    op.drop_column("questions", "on_workout_type")
    op.drop_column("questions", "on_sport")
