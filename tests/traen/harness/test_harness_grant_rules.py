"""The harness checks behind the grant step (plan-store package 2): no migration names a role, and every
SECURITY DEFINER function a migration creates revokes PUBLIC. Each is shown red on a planted offender.
``tests/traen/test_readonly_grants.py`` holds the fenced models equal to the literal ``FENCED_TABLES``."""

from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

import pytest

from scripts.harness import ci_infra

ROOT = Path(__file__).resolve().parents[3]
VERSIONS = ROOT / "alembic" / "versions"


def _versions(tmp_path: Path, **plants: str) -> Path:
    """A scratch versions folder: one planted migration per keyword (file stem -> source)."""
    folder = tmp_path / "versions"
    folder.mkdir()
    for stem, source in plants.items():
        (folder / f"{stem}.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return folder


# ── migration-role-names ─────────────────────────────────────────────────────────


def test_the_real_migrations_name_no_role_in_executed_sql():
    result = ci_infra.check_migration_role_names()
    assert result.ok, result.detail


def test_a_grant_to_a_role_in_a_migration_fails(tmp_path):
    folder = _versions(tmp_path, aaaa00000001_grant='''
        """Gives traen_app what it needs (a docstring may name it)."""
        from alembic import op


        def upgrade() -> None:
            """claude_readonly reads it on the next deploy."""
            # traen_owner owns it: a comment may name it too.
            op.execute("GRANT SELECT ON plan_items TO claude_readonly")
    ''')
    result = ci_infra.check_migration_role_names(folder)
    assert not result.ok
    assert "aaaa00000001_grant.py:9  names claude_readonly" in result.detail
    assert result.detail.count("names") == 1  # the docstrings and the comment are not read


def test_a_role_in_an_fstring_or_a_constant_fails_and_one_in_a_sql_comment_does_not(tmp_path):
    folder = _versions(tmp_path, aaaa00000002_fstring='''
        from alembic import op

        ROLE = "traen_app"


        def upgrade() -> None:
            op.execute(f"REVOKE DELETE ON athletes FROM {ROLE}")
            op.execute("CREATE TABLE t (id int) -- traen_owner owns it")
    ''')
    result = ci_infra.check_migration_role_names(folder)
    assert not result.ok
    assert result.detail.count("names traen_app") == 2  # the constant itself and the f-string using it
    assert "traen_owner" not in result.detail


def test_a_role_named_in_another_case_fails(tmp_path):
    folder = _versions(tmp_path, aaaa00000003_case='''
        from alembic import op


        def upgrade() -> None:
            op.execute('GRANT SELECT ON plan_items TO "CLAUDE_READONLY"')
            op.execute("REVOKE DELETE ON athletes FROM Traen_App")
    ''')
    result = ci_infra.check_migration_role_names(folder)
    assert not result.ok
    assert "names CLAUDE_READONLY" in result.detail and "names Traen_App" in result.detail


@pytest.mark.parametrize("statement", [
    "GRANT SELECT ON plan_items TO PUBLIC",
    "grant select on all tables in schema public to public",
    "REVOKE ALL ON page_cache FROM PUBLIC",
    'GRANT USAGE ON SCHEMA ops TO "public"',
])
def test_a_table_or_schema_privilege_for_public_fails(tmp_path, statement):
    folder = _versions(tmp_path, aaaa00000004_public=f'''
        from alembic import op


        def upgrade() -> None:
            op.execute('{statement}')
    ''')
    result = ci_infra.check_migration_role_names(folder)
    assert not result.ok and "grants to or revokes from PUBLIC" in result.detail


def test_revoking_a_routine_from_public_and_reading_a_public_table_are_allowed(tmp_path):
    folder = _versions(tmp_path, aaaa00000005_routine='''
        from alembic import op


        def upgrade() -> None:
            op.execute("REVOKE EXECUTE ON FUNCTION item_text(text) FROM PUBLIC")
            op.execute("REVOKE ALL ON PROCEDURE ops.tidy() FROM PUBLIC")
            op.execute("INSERT INTO t SELECT a.id FROM public.athletes a")
    ''')
    assert ci_infra.check_migration_role_names(folder).ok


# ── migration-no-definer ─────────────────────────────────────────────────────────


def test_the_real_migrations_create_no_definer_routine_but_the_allowed_one():
    result = ci_infra.check_migration_no_definer()
    assert result.ok, result.detail


def test_the_page_cache_trigger_function_is_found_and_only_its_grandfathered_entry_passes_it(monkeypatch):
    # The function is created through an f-string; the check resolves the name, so the grandfathered
    # entry is what passes it (no revoke follows it there), not a scan that never saw it.
    monkeypatch.setattr(ci_infra, "MIGRATION_DEFINER_GRANDFATHERED", frozenset())
    result = ci_infra.check_migration_no_definer()
    assert not result.ok
    assert "e3b7c5a9d2f4_page_cache.py  bump_athlete_data_version: created anew without REVOKE" in result.detail
    monkeypatch.setattr(ci_infra, "MIGRATION_DEFINER_NAMES", frozenset())
    result = ci_infra.check_migration_no_definer()
    assert "bump_athlete_data_version: no SECURITY DEFINER routine may be created" in result.detail


DEFINER = '''
    from alembic import op

    _NAME = "item_text"


    def upgrade() -> None:
        op.execute(
            f"CREATE FUNCTION {_NAME}(i text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
            "SET search_path = pg_catalog, public AS $$ SELECT content::text FROM plan_items WHERE id = i $$"
        )
'''


def _second_folder(tmp_path: Path, stem: str, source: str) -> Path:
    folder = tmp_path / f"second_{stem}"
    folder.mkdir()
    (folder / f"{stem}.py").write_text(textwrap.dedent(source), encoding="utf-8")
    return folder


REVOKED = '''        op.execute(f"REVOKE EXECUTE ON FUNCTION {_NAME}(text) FROM PUBLIC")
'''


def test_a_definer_function_fails(tmp_path):
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000001_definer=DEFINER))
    assert not result.ok
    assert "bbbb00000001_definer.py  item_text: no SECURITY DEFINER routine may be created" in result.detail


def test_a_definer_function_fails_even_with_execute_revoked_from_public(tmp_path):
    # Revoking from PUBLIC keeps no aggregate over it from the read-only role (measured): still refused.
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000002_revoked=DEFINER + REVOKED))
    assert not result.ok
    assert "bbbb00000002_revoked.py  item_text: no SECURITY DEFINER routine may be created" in result.detail


TRIGGER_ANEW = '''
    from alembic import op


    def upgrade() -> None:
        op.execute(
            "CREATE OR REPLACE FUNCTION bump_athlete_data_version() RETURNS trigger LANGUAGE plpgsql "
            "SECURITY DEFINER SET search_path = pg_catalog, public AS $$ BEGIN RETURN NULL; END $$"
        )
'''


def test_the_allowed_trigger_function_created_anew_needs_the_revoke(tmp_path):
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000003_anew=TRIGGER_ANEW))
    assert not result.ok and "bump_athlete_data_version: created anew without REVOKE" in result.detail
    revoke = '        op.execute("REVOKE EXECUTE ON FUNCTION bump_athlete_data_version() FROM PUBLIC")\n'
    assert ci_infra.check_migration_no_definer(_second_folder(tmp_path, "bbbb00000004_anew", TRIGGER_ANEW + revoke)).ok


def test_a_revoke_before_the_allowed_function_or_from_another_role_does_not_count(tmp_path):
    before = '''
        from alembic import op


        def upgrade() -> None:
            op.execute("REVOKE EXECUTE ON FUNCTION bump_athlete_data_version() FROM PUBLIC")
            op.execute("CREATE OR REPLACE FUNCTION public.bump_athlete_data_version() RETURNS trigger "
                       "LANGUAGE plpgsql SECURITY DEFINER AS $$ BEGIN RETURN NULL; END $$")
            op.execute("REVOKE EXECUTE ON FUNCTION bump_athlete_data_version() FROM someone")
    '''
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000005_before=before))
    assert not result.ok and "bbbb00000005_before.py  bump_athlete_data_version: created anew" in result.detail


def test_a_function_made_definer_by_alter_fails(tmp_path):
    altered = '''
        from alembic import op


        def upgrade() -> None:
            op.execute("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$")
            op.execute("ALTER FUNCTION f() SECURITY DEFINER")
            op.execute("REVOKE EXECUTE ON FUNCTION f() FROM PUBLIC")
    '''
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000006_alter=altered))
    assert not result.ok and "bbbb00000006_alter.py  f: no SECURITY DEFINER routine" in result.detail


def test_a_definer_procedure_fails_with_or_without_the_revoke(tmp_path):
    procedure = '''
        from alembic import op


        def upgrade() -> None:
            op.execute("CREATE PROCEDURE tidy() LANGUAGE sql SECURITY DEFINER AS $$ DELETE FROM t $$")
    '''
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000007_procedure=procedure))
    assert not result.ok and "bbbb00000007_procedure.py  tidy: no SECURITY DEFINER routine" in result.detail
    revoked = procedure + '''        op.execute("REVOKE EXECUTE ON PROCEDURE tidy() FROM PUBLIC")
'''
    result = ci_infra.check_migration_no_definer(_second_folder(tmp_path, "bbbb00000008_procedure", revoked))
    assert not result.ok and "bbbb00000008_procedure.py  tidy" in result.detail


def test_a_schema_qualified_definer_function_fails_with_or_without_the_revoke(tmp_path):
    qualified = '''
        from alembic import op


        def upgrade() -> None:
            op.execute('CREATE FUNCTION "ops".peek() RETURNS text LANGUAGE sql SECURITY DEFINER AS $$ SELECT 1 $$')
    '''
    result = ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000009_qualified=qualified))
    assert not result.ok and "bbbb00000009_qualified.py  peek: no SECURITY DEFINER routine" in result.detail
    revoked = qualified + '''        op.execute("REVOKE EXECUTE ON FUNCTION ops.peek() FROM PUBLIC")
'''
    result = ci_infra.check_migration_no_definer(_second_folder(tmp_path, "bbbb00000010_qualified", revoked))
    assert not result.ok and "bbbb00000010_qualified.py  peek" in result.detail


def test_an_invoker_function_is_allowed(tmp_path):
    invoker = '''
        from alembic import op


        def upgrade() -> None:
            op.execute("CREATE FUNCTION g() RETURNS int LANGUAGE sql SECURITY INVOKER AS $$ SELECT 1 $$")
    '''
    assert ci_infra.check_migration_no_definer(_versions(tmp_path, bbbb00000011_invoker=invoker)).ok


def test_a_role_planted_in_a_scratch_migration_fails_the_real_check(scratch_tree):
    plant = scratch_tree / "alembic" / "versions" / "cccc00000001_plant.py"
    shutil.copy(VERSIONS / "8f75de16fc5b_plan_change_log.py", plant)
    assert ci_infra.check_migration_role_names().ok
    anchor = 'op.execute("SET LOCAL lock_timeout = \'5s\'")'
    grant = '\n    op.execute("GRANT SELECT ON tool_calls TO claude_readonly")'
    plant.write_text(plant.read_text(encoding="utf-8").replace(anchor, anchor + grant), encoding="utf-8")
    result = ci_infra.check_migration_role_names()
    assert not result.ok and "cccc00000001_plant.py" in result.detail
