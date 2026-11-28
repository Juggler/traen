"""corrections.method gains estimate_drift_aware (WP47 PR 2, part 1)

Two CHECKs are replaced; no column, no row changes.

- ``ck_correction_method``: the methods a correction may carry gain ``estimate_drift_aware``, the second
  estimate (``traen.hr_quality.estimate``). ``estimate_same_output`` keeps its stored meaning.
- ``ck_correction_params``: an estimate (either method) carries its parameters, and only an estimate does.

The way back restores the two CHECKs and refuses while a drift-aware correction exists: a correction is a
decision someone made about a recording, with nowhere to go below this revision.

Revision ID: d5a1c7e3f962
Revises: b3e7a1d5c829
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d5a1c7e3f962"
down_revision: str | None = "b3e7a1d5c829"
branch_labels: str | None = None
depends_on: str | None = None

_METHOD = "ck_correction_method"
_PARAMS = "ck_correction_params"


def upgrade() -> None:
    op.drop_constraint(_METHOD, "corrections", type_="check")
    op.drop_constraint(_PARAMS, "corrections", type_="check")
    op.create_check_constraint(
        _METHOD, "corrections", "method IN ('estimate_same_output', 'estimate_drift_aware', 'no_reading')",
    )
    op.create_check_constraint(
        _PARAMS, "corrections",
        "(method IN ('estimate_same_output', 'estimate_drift_aware')) = (params IS NOT NULL)",
    )


def downgrade() -> None:
    """Refuses while a drift-aware correction exists. FORCE hides every row from the owner a downgrade runs
    as, so it is lifted for the count and set again, in this same transaction (a refusal rolls both back)."""
    op.execute("ALTER TABLE corrections NO FORCE ROW LEVEL SECURITY")
    held = op.get_bind().execute(
        sa.text("SELECT count(*) FROM corrections WHERE method = 'estimate_drift_aware'")
    ).scalar_one()
    if held:
        raise RuntimeError(
            f"corrections holds {held} drift-aware correction(s) with nowhere to go below this revision; "
            "export them first. Nothing was changed."
        )
    op.execute("ALTER TABLE corrections FORCE ROW LEVEL SECURITY")
    op.drop_constraint(_METHOD, "corrections", type_="check")
    op.drop_constraint(_PARAMS, "corrections", type_="check")
    op.create_check_constraint(_METHOD, "corrections", "method IN ('estimate_same_output', 'no_reading')")
    op.create_check_constraint(_PARAMS, "corrections", "(method = 'estimate_same_output') = (params IS NOT NULL)")
