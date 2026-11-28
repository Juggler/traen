"""activity_results.hr_source — which sensor produced the HR stream

Read off the FIT's ``device_info`` messages (see
``traen/transformers/fit_parser.classify_hr_source``). Nullable, and NULL keeps
its own meaning: rows transformed before this landed, and manual self-reports
that never had a device. ``UNKNOWN`` is the different statement "the FIT was
read and did not say".

Backfill is ``traen db retransform`` — the FIT bytes are already stored on
``raw_activities.fit_data``, so no Garmin re-download is needed.

Revision ID: d4c8f1b6e307
Revises: 5989e65f68e5
Create Date: 2026-07-31

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d4c8f1b6e307"
down_revision: str | None = "5989e65f68e5"
branch_labels: str | None = None
depends_on: str | None = None

# Members are stored by NAME (SQLAlchemy's default for Enum(PyEnum)) — matching
# sporttype / candidate_source_type, not the values_callable wellness enums.
hr_source_enum = sa.Enum("PAIRED_SENSOR", "WRIST_OPTICAL", "UNKNOWN", name="hr_source")


def upgrade() -> None:
    # add_column does not create the type on Postgres; do it explicitly.
    hr_source_enum.create(op.get_bind(), checkfirst=True)
    op.add_column("activity_results", sa.Column("hr_source", hr_source_enum, nullable=True))


def downgrade() -> None:
    op.drop_column("activity_results", "hr_source")
    hr_source_enum.drop(op.get_bind(), checkfirst=True)
