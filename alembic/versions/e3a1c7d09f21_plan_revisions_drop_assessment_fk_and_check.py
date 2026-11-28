"""plan_revisions: drop the foreign key and the check that bind it to the capability assessments

Revision ID: e3a1c7d09f21
Revises: fbecbbc02c79
Create Date: 2026-10-31

First of the drop stack (worklog D4): ``capability_target_assessments`` cannot go while
``fk_plan_rev_assessment`` references it (``e8a6c2d54f76`` drops the table). The check
``ck_plan_rev_capability_cites_assessment`` goes with it: it required a ``capability`` justification
to name an assessment, and there is nothing left to name.

The columns stay, and no row is touched. ``plan_revisions.assessment_id`` and
``justification_kind`` are history the plan-history read still carries (production on 2026-10-31:
no row of 719 sets ``assessment_id``, no row is a ``capability`` justification);
``ck_plan_rev_justification_kind`` stays.

The downgrade adds both back NOT VALID, as ``5989e65f68e5`` created them: a validating scan would
evaluate the table's RLS policy, whose setting is unset in a migration. Its order is the stack's own:
by the time it runs, ``e8a6c2d54f76``'s downgrade has recreated the assessments.

Stacked on the current head (never an edit of an existing migration: every migration on ``main``
has already run against production).
"""

from __future__ import annotations

from alembic import op

revision: str = "e3a1c7d09f21"
down_revision: str | None = "fbecbbc02c79"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.drop_constraint("fk_plan_rev_assessment", "plan_revisions", type_="foreignkey")
    op.drop_constraint("ck_plan_rev_capability_cites_assessment", "plan_revisions", type_="check")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE plan_revisions ADD CONSTRAINT ck_plan_rev_capability_cites_assessment "
        "CHECK ((justification_kind = 'capability') = (assessment_id IS NOT NULL)) NOT VALID"
    )
    op.execute(
        "ALTER TABLE plan_revisions ADD CONSTRAINT fk_plan_rev_assessment "
        "FOREIGN KEY (athlete_id, assessment_id) "
        "REFERENCES capability_target_assessments (athlete_id, id) NOT VALID"
    )
