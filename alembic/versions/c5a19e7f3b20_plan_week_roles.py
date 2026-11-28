"""the week-roles view: each set week's role, for the operator (package 2, PR 3v)

One view, nothing else: no table, column or row changes, and nothing is dropped. ``plan_week_roles``
answers, for the athlete the session sets, one row per week item with status ``set``: its ``week_key``
(the envelope column, an ISO week, checked by ``ck_plan_item_week_key``) and its ``role``, read from the
item's content key ``role``.

Built as the item store's counts views are (``9d27b4e0a6c1``): default (owner) semantics, never
``security_invoker``, with ``security_barrier``, owned by the migrating role, so it reads under
``plan_items``' FORCE'd tenant policy for the athlete the session sets, and the read-only role, refused the
table, reads it. The grant step that runs after every migration grants it with every other relation
(``GRANT SELECT ON ALL TABLES``) and pins its columns, its definition and its barrier
(``traen.db.readonly_grants.COUNT_VIEWS``, ``COUNT_VIEW_DEFINITIONS``). This migration names no role.

``role`` is an allow-list written into the view, as ``kind_group`` is: one of the week roles
(``traen.schemas.plan_items.WeekRole``: step, hold, unload, taper, off), or NULL for anything else. The
database checks nothing inside ``content``, and the write path's format is code, so without the list a
bug or a hand write could put text under ``role`` and the view would hand it to the read-only role. The
kind and the status are fixed in the view too: a goal also has a ``role`` key, and it is prose. A role
added to ``WeekRole`` reads NULL until a new stacked migration replaces the view with the longer list
(this one is never edited); ``test_plan_week_roles_migration.py`` holds this list equal to ``WeekRole``,
so the addition fails CI first, and that new migration repoints the test at its own list or removes it.

What the operator learns from it that the counts views do not tell: each set week's role, by its ISO
week. Never text, never a status but ``set`` (rows with any other status are not shown at all).

Revision ID: c5a19e7f3b20
Revises: 9d27b4e0a6c1
Create Date: 2026-11-21
"""

from __future__ import annotations

from alembic import op

revision: str = "c5a19e7f3b20"
down_revision: str | None = "9d27b4e0a6c1"
branch_labels: str | None = None
depends_on: str | None = None

#: The week roles the view shows by name (``WeekRole``); any other value reads NULL.
ROLES = ("step", "hold", "unload", "taper", "off")
_ROLES_SQL = "(" + ", ".join(f"'{role}'" for role in ROLES) + ")"

_WEEK_ROLES = f"""
CREATE VIEW plan_week_roles WITH (security_barrier) AS
SELECT week_key,
       CASE WHEN content ->> 'role' IN {_ROLES_SQL} THEN content ->> 'role' END AS role
FROM plan_items
WHERE kind = 'week' AND status = 'set'
"""


def upgrade() -> None:
    # Creating the view takes a lock on plan_items that a long reader could hold; fail instead of waiting.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(_WEEK_ROLES)


def downgrade() -> None:
    """Drops the view. It stores nothing, so nothing is lost; the rows stay in ``plan_items``."""
    op.execute("DROP VIEW IF EXISTS plan_week_roles")
