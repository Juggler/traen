"""findings, corrections and the result's heart-rate layer (WP47 PR 1)

Code notes that something is off in a recording (``findings``), and a correction lies over the recording as a
layer the transform reads (``corrections``), withdrawn and never deleted. Both athlete-scoped, keyed by the
provider's activity like ``activity_flags`` (no foreign key to a row, so a retransform and a resync find them
again). One nullable column on ``activity_results``, ``hr_layer``: what a transform under a correction stores,
NULL on every row today. Nothing existing is dropped or altered, and no row changes.

- ``findings``: type (``hr_stretch``), shape, ``[start_s, end_s)``, the detector's version, the triggering
  numbers, a status (``open``, ``corrected``); once per shape, stretch and version (``uq_finding_stretch``).
- ``corrections``: channel (``heart_rate``), stretch, method (``estimate_same_output`` with its ``params``, or
  ``no_reading``), who made it (``job``, ``athlete``, ``operator``), the finding it answers through
  ``(athlete_id, finding_id)`` (a foreign-key check bypasses row-level security), ``withdrawn_at`` with its
  ``withdraw_reason``.

The tenant policy of the rest of the store, forced, and the ``bump_athlete_data_version`` trigger (migration
``e3b7c5a9d2f4``): the transform the pages' modules import reads both tables, so a write to either moves the
athlete's data version and no page is served stale. ``traen_app`` gets its DML through the owner's default
privileges.

Revision ID: b8d2f4a6c913
Revises: f2a6c8e4b179
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa

import traen.db.base  # the UTCDateTime custom type used in the column definitions
from alembic import op

revision: str = "b8d2f4a6c913"
down_revision: str | None = "f2a6c8e4b179"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("findings", "corrections")
_TRIGGER = "bump_athlete_data_version"


def _athlete_id() -> sa.Column:
    return sa.Column(
        "athlete_id", sa.Uuid(), server_default=sa.text("current_setting('app.athlete_id')::uuid"), nullable=False
    )


def _tenant(table: str) -> None:
    # RLS: the tenant policy of the rest of the athlete-scoped store. The migrating role owns the table, so
    # FORCE is required; db/session.py stamps app.athlete_id.
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_tenant_isolation ON {table} "
        "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
        "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
    )
    op.execute(
        f"CREATE CONSTRAINT TRIGGER {_TRIGGER} AFTER INSERT OR UPDATE OR DELETE ON {table} "
        f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {_TRIGGER}('athlete_id')"
    )


def upgrade() -> None:
    op.create_table(
        "findings",
        sa.Column("finding_type", sa.String(length=20), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("provider_activity_id", sa.String(length=255), nullable=False),
        sa.Column("shape", sa.String(length=30), nullable=False),
        sa.Column("start_s", sa.Integer(), nullable=False),
        sa.Column("end_s", sa.Integer(), nullable=False),
        sa.Column("detector_version", sa.Integer(), nullable=False),
        sa.Column("numbers", sa.JSON(), nullable=False),
        sa.Column("output_channel", sa.String(length=30), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("found_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("status_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("finding_type IN ('hr_stretch')", name="ck_finding_type"),
        sa.CheckConstraint("status IN ('open', 'corrected')", name="ck_finding_status"),
        sa.CheckConstraint("start_s >= 0 AND end_s > start_s", name="ck_finding_stretch"),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("athlete_id", "id", name="uq_finding_athlete_id"),
    )
    op.create_index(op.f("ix_findings_athlete_id"), "findings", ["athlete_id"], unique=False)
    op.create_index(
        "uq_finding_stretch",
        "findings",
        ["athlete_id", "provider", "provider_activity_id", "finding_type", "shape", "start_s", "end_s",
         "detector_version"],
        unique=True,
    )
    op.create_table(
        "corrections",
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("provider_activity_id", sa.String(length=255), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("start_s", sa.Integer(), nullable=False),
        sa.Column("end_s", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("params", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("made_by", sa.String(length=20), nullable=False),
        sa.Column("finding_id", sa.Uuid(), nullable=True),
        sa.Column("made_at", traen.db.base.UTCDateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("withdrawn_at", traen.db.base.UTCDateTime(), nullable=True),
        sa.Column("withdraw_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        _athlete_id(),
        sa.CheckConstraint("channel IN ('heart_rate')", name="ck_correction_channel"),
        sa.CheckConstraint("method IN ('estimate_same_output', 'no_reading')", name="ck_correction_method"),
        sa.CheckConstraint("made_by IN ('job', 'athlete', 'operator')", name="ck_correction_made_by"),
        sa.CheckConstraint("start_s >= 0 AND end_s > start_s", name="ck_correction_stretch"),
        sa.CheckConstraint("(method = 'estimate_same_output') = (params IS NOT NULL)", name="ck_correction_params"),
        sa.CheckConstraint(
            "(withdrawn_at IS NULL) = (withdraw_reason IS NULL) "
            "AND (withdraw_reason IS NULL OR withdraw_reason ~ '[^[:space:]]')",
            name="ck_correction_withdrawn",
        ),
        sa.ForeignKeyConstraint(["athlete_id"], ["athletes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["athlete_id", "finding_id"], ["findings.athlete_id", "findings.id"], name="fk_correction_finding",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_corrections_athlete_id"), "corrections", ["athlete_id"], unique=False)
    op.create_index(
        "ix_corrections_activity", "corrections", ["athlete_id", "provider", "provider_activity_id"], unique=False
    )
    for table in _TABLES:
        _tenant(table)
    op.add_column("activity_results", sa.Column("hr_layer", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    """Refuses while a correction exists: a correction is a decision someone made about a recording, and this
    table is the only place it is. Findings are the detector's, which a scan writes again, so they go.

    FORCE hides every row from the owner, the role a downgrade runs as, and with no athlete in scope its policy
    raises on the unset setting. So it is lifted first, in this same transaction: the count is of the whole
    table, and a refusal rolls the lift back with everything else.
    """
    op.execute("ALTER TABLE corrections NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(sa.text("SELECT count(*) FROM corrections")).scalar_one()
    if held:
        raise RuntimeError(
            f"corrections holds {held} row(s) of decisions about recordings with nowhere to go below this "
            "revision; export them first. Nothing was changed."
        )
    op.drop_column("activity_results", "hr_layer")
    for table in reversed(_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON {table}")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_corrections_activity", table_name="corrections")
    op.drop_index(op.f("ix_corrections_athlete_id"), table_name="corrections")
    op.drop_table("corrections")
    op.drop_index("uq_finding_stretch", table_name="findings")
    op.drop_index(op.f("ix_findings_athlete_id"), table_name="findings")
    op.drop_table("findings")
