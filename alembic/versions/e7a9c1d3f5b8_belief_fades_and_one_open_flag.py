"""belief fades and one open load-watch flag per trend — the phase 3b review of the agent design

- ``athlete_claims.fades`` and ``coaching_beliefs.fades`` (P3b-01): how many review dates a
  belief was kept on too little evidence since it was last confirmed. Each lowers its
  derived confidence one step (``low`` is the floor); a confirmation resets it. The design
  session's answer on G11: a belief past its review date that nothing confirms or
  contradicts is kept on too little evidence, one confidence step lower, with a new review
  date — step 2's rule 8, "trusted less, not deleted". ``NOT NULL DEFAULT 0``: every
  existing row starts unfaded, and the add is a catalogue change, no table rewrite.
- ``athlete_claim_revisions.verb`` admits ``keep``, the revision that fade writes on the
  claim's trail (``ck_athlete_claim_revision_verb`` is replaced, not edited in place).
- ``uq_load_watch_open_trend`` (P3b-13): at most one ``open`` load-watch flag per trend, a
  partial unique index, where G13 held it by code under the routine lock alone.

Stacked on the current head (never an edit of an existing migration: every migration on
``main`` has already run against production). No row changes.

Revision ID: e7a9c1d3f5b8
Revises: c5e7a9b1d3f6
Create Date: 2026-09-28
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "e7a9c1d3f5b8"
down_revision: str | None = "c5e7a9b1d3f6"
branch_labels: str | None = None
depends_on: str | None = None

_OLD_VERBS = ("record", "migrate", "confirm", "contradict", "retire", "supersede")
_NEW_VERBS = (*_OLD_VERBS, "keep")


def _verbs(values: tuple[str, ...]) -> str:
    return "verb IN ('" + "', '".join(values) + "')"


def upgrade() -> None:
    for table in ("athlete_claims", "coaching_beliefs"):
        op.add_column(table, sa.Column("fades", sa.Integer(), server_default=sa.text("0"), nullable=False))
    op.create_check_constraint("ck_athlete_claim_fades", "athlete_claims", "fades >= 0")
    op.create_check_constraint("ck_coaching_belief_fades", "coaching_beliefs", "fades >= 0")
    op.drop_constraint("ck_athlete_claim_revision_verb", "athlete_claim_revisions", type_="check")
    op.create_check_constraint("ck_athlete_claim_revision_verb", "athlete_claim_revisions", _verbs(_NEW_VERBS))
    op.create_index(
        "uq_load_watch_open_trend", "load_watch_flags", ["athlete_id", "trend_key"], unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def downgrade() -> None:
    op.drop_index("uq_load_watch_open_trend", table_name="load_watch_flags")
    op.drop_constraint("ck_athlete_claim_revision_verb", "athlete_claim_revisions", type_="check")
    op.create_check_constraint("ck_athlete_claim_revision_verb", "athlete_claim_revisions", _verbs(_OLD_VERBS))
    op.drop_constraint("ck_coaching_belief_fades", "coaching_beliefs", type_="check")
    op.drop_constraint("ck_athlete_claim_fades", "athlete_claims", type_="check")
    for table in ("coaching_beliefs", "athlete_claims"):
        op.drop_column(table, "fades")
