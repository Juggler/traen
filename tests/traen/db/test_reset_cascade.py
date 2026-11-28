"""Every table must empty when its athlete is deleted — the per-test reset depends on it.

``tests/traen/conftest.py`` resets the database between tests with ONE statement,
``DELETE FROM athletes``, and relies on every other table's ``athlete_id`` foreign
key cascading to empty it. A table without that key would keep its rows into the
next test, silently; one whose key is ``SET NULL`` would keep them with the athlete
blanked out; ``RESTRICT`` would make every reset fail. So both halves are pinned:
the models, where a new table is written, and the migrated schema, which is what
the DELETE actually runs against.
"""

from __future__ import annotations

from sqlalchemy import text

from traen.db.base import Base
from traen.db.session import get_engine, register_models


def _cascades_from_athletes(table) -> bool:
    return any(
        fk.column.table.name == "athletes"
        and fk.column.name == "id"
        and (fk.ondelete or "").upper() == "CASCADE"
        for fk in table.foreign_keys
    )


def test_every_model_table_cascades_from_athletes():
    register_models()
    tables = Base.metadata.tables
    missing = sorted(
        name for name, table in tables.items() if name != "athletes" and not _cascades_from_athletes(table)
    )

    assert len(tables) > 1
    assert not missing, (
        f"{missing} would survive the per-test reset: give each an athlete_id foreign key to "
        "athletes.id with ondelete='CASCADE' (traen.db.identity.athlete_id_column does exactly that)"
    )


def test_the_migrated_schema_cascades_every_table_from_athletes():
    with get_engine().connect() as conn:
        missing = conn.execute(
            text(
                """
                SELECT c.relname
                FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public'
                  AND c.relkind IN ('r', 'p')
                  AND c.relname NOT IN ('athletes', 'alembic_version')
                  AND NOT EXISTS (
                      SELECT 1 FROM pg_constraint k
                      WHERE k.conrelid = c.oid
                        AND k.contype = 'f'
                        AND k.confrelid = 'athletes'::regclass
                        AND k.confdeltype = 'c'
                  )
                ORDER BY c.relname
                """
            )
        ).scalars().all()
    assert missing == [], f"{missing} have no ON DELETE CASCADE foreign key to athletes in the migrated schema"
