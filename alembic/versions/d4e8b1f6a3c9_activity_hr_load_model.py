"""activity_results.hr_load_model — which HR formula produced a row's HR-based load

Session stimulus W3f (decision D6): the HR load becomes the published convention,
Banister's TRIMP on the athlete's directly observed HRmax with the sex-specific
weighting, normalised to one hour at LTHR = 100. Where no observed HRmax exists, today's
variant (LTHR in HRmax's place, the men's weighting) stays and is named. This column
names which one scored the row: ``TRIMP_HRMAX_MEN | TRIMP_HRMAX_WOMEN | TRIMP_LTHR``
(``traen.enums.HrLoadModel``; members stored by NAME, the ``load_basis`` convention).

Nullable: NULL on a row with no HR figure, and on every row transformed before this
landed. ``traen db retransform`` fills it; nothing is backfilled here. The table already
has RLS and FORCE; a column needs no policy. Stacked on the current head (never an edit
of an existing migration). No row changes.

Revision ID: d4e8b1f6a3c9
Revises: b7d3f9a2c4e6
Create Date: 2026-09-29
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d4e8b1f6a3c9"
down_revision: str | None = "b7d3f9a2c4e6"
branch_labels: str | None = None
depends_on: str | None = None

hr_load_model_enum = sa.Enum("TRIMP_HRMAX_MEN", "TRIMP_HRMAX_WOMEN", "TRIMP_LTHR", name="hr_load_model")


def upgrade() -> None:
    # add_column does not create the type on Postgres; do it explicitly.
    hr_load_model_enum.create(op.get_bind(), checkfirst=True)
    op.add_column("activity_results", sa.Column("hr_load_model", hr_load_model_enum, nullable=True))


def downgrade() -> None:
    op.drop_column("activity_results", "hr_load_model")
    hr_load_model_enum.drop(op.get_bind(), checkfirst=True)
