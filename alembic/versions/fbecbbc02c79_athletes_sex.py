"""athletes.sex — the athlete's sex moves off the season plan onto the athlete

Revision ID: fbecbbc02c79
Revises: e7b2c9d4f1a6
Create Date: 2026-10-16

The MCP pivot's D2 (wiki/overall-project/mcp-pivot/tool-review.md §7, the owner's
decision of 2026-10-16). The stored sex is one input of one load formula: Banister's
TRIMP weights the HR load differently for women and men, on the sync transform and on
the forecast of an HR-only bout (``traen.transformers.garmin.hr_load_model``). It lived
on the season plan (``plan_macro.athlete_profile.sex``), which the pivot stops serving;
left there, a female athlete's HR load would switch silently to the men's weighting the
day the season plan goes. So it moves onto the athlete registry, beside the timezone.

ADDITIVE: a nullable column, filled by COPYING the stored value verbatim — the same
text, no normalising, so every reader decides exactly as before (``hr_load_model``
lower-cases and strips it; any value but a female one, and NULL, take the men's
weighting, as they always have). Nothing is deleted or rewritten: the season plan keeps
its profile, sex included. An athlete with no season plan, no profile or no sex in it
gets NULL. From here the column is written only by ``traen athlete set-sex``.

``plan_macro`` has row-level security with FORCE, so a migration role that is subject
to it sees no row until the tenant setting names the athlete; one that bypasses it sees
every row. The copy therefore runs per athlete with the setting stamped (as
``f6a2b4c8d901`` does) AND names the athlete in its WHERE, which is right under either
role, and puts the setting back as it found it. ``athletes`` itself is the unscoped
operator registry: no policy is touched.

Stacked on the current head (never an edit of an existing migration).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "fbecbbc02c79"
down_revision: str | None = "e7b2c9d4f1a6"
branch_labels: str | None = None
depends_on: str | None = None

_COPY_SQL = """
DO $$
DECLARE
    target_athlete_id uuid;
    stored_sex text;
    previous_tenant text := current_setting('app.athlete_id', true);
BEGIN
    FOR target_athlete_id IN SELECT id FROM athletes LOOP
        PERFORM set_config('app.athlete_id', target_athlete_id::text, true);
        stored_sex := NULL;
        SELECT plan_macro.athlete_profile ->> 'sex' INTO stored_sex
          FROM plan_macro
         WHERE plan_macro.athlete_id = target_athlete_id;
        IF stored_sex IS NOT NULL THEN
            UPDATE athletes SET sex = stored_sex WHERE id = target_athlete_id;
        END IF;
    END LOOP;
    PERFORM set_config('app.athlete_id', coalesce(previous_tenant, ''), true);
END $$;
"""


def upgrade() -> None:
    op.add_column("athletes", sa.Column("sex", sa.Text(), nullable=True))
    op.execute(_COPY_SQL)


def downgrade() -> None:
    # The season plan still holds every value the upgrade copied. A value recorded with
    # `traen athlete set-sex` since the upgrade goes with the column: re-record it after
    # the next upgrade, which copies only what the season plan holds.
    op.drop_column("athletes", "sex")
