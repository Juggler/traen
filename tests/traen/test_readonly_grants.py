"""`traen coach upgrade` re-applies the read-only role's grants after the migrations (WP32).

A role named ``claude_readonly`` in the test cluster would send every other ``coach upgrade``
test down the grant path (roles are cluster-wide). These tests point the module's role constant at
``pg_checkpoint`` instead: a predefined NOLOGIN role (PostgreSQL 15+) that exists in every
cluster and holds no table or schema privilege, so ``has_table_privilege`` /
``has_schema_privilege`` show exactly what the block granted. Table ACLs are per database, and
the fixture revokes everything it granted, so the worker's database is left as it was. A refused
query, which only a login shows, is ``tests/traen/db/test_privilege_login.py``'s.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner

from tests.traen.conftest import TEST_DATABASE_URL
from traen.cli import app
from traen.db import readonly_grants
from traen.db.tenancy import provision_user

STAND_IN = "pg_checkpoint"
PROBE = "wp32_probe_after_grant"


@pytest.fixture()
def owner():
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield engine
    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {PROBE}"))
        conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {STAND_IN}"))
        conn.execute(text(f"REVOKE ALL ON SCHEMA public FROM {STAND_IN}"))
    engine.dispose()


@pytest.fixture()
def stand_in(monkeypatch, owner):
    monkeypatch.setattr(readonly_grants, "READONLY_ROLE", STAND_IN)
    return owner


def _can(engine, privilege: str, table: str, role: str = STAND_IN) -> bool:
    with engine.connect() as conn:
        query = text("SELECT has_table_privilege(:r, :t, :p)")
        return conn.execute(query, {"r": role, "t": table, "p": privilege}).scalar()


def _public_tables(engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars())


def _create_probe(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE {PROBE} (id int)"))


def _upgrade():
    return CliRunner().invoke(app, ["coach", "upgrade"])


def test_a_table_created_after_the_last_grant_is_readable_after_the_command(stand_in):
    assert _upgrade().exit_code == 0
    _create_probe(stand_in)
    assert not _can(stand_in, "SELECT", PROBE)

    result = _upgrade()

    assert result.exit_code == 0, result.output
    assert "readonly_grants_applied" in result.output
    assert _can(stand_in, "SELECT", PROBE)


def _can_column(engine, table: str, column: str, role: str = STAND_IN) -> bool:
    with engine.connect() as conn:
        query = text("SELECT has_column_privilege(:r, :t, :c, 'SELECT')")
        return conn.execute(query, {"r": role, "t": table, "c": column}).scalar()


def _model_columns(table: str) -> list[str]:
    from traen.db.base import Base
    from traen.db.session import register_models

    register_models()
    return [c.name for c in Base.metadata.tables[table].columns]


def test_the_fenced_objects_stay_unreadable_although_every_table_is_granted_first(stand_in):
    result = _upgrade()

    assert result.exit_code == 0, result.output
    for table in (*readonly_grants.SECRET_TABLES, *readonly_grants.FENCED_TABLES):
        assert not _can(stand_in, "SELECT", table), table
    for table, fence in readonly_grants.COLUMN_FENCED_TABLES.items():
        assert not _can(stand_in, "SELECT", table), table
        for column in _model_columns(table):
            assert _can_column(stand_in, table, column) == (column in fence.readable), (table, column)
    assert not _can_column(stand_in, "page_cache", "payload")  # pinned apart from the list it is checked by
    closed = {*readonly_grants.SECRET_TABLES, *readonly_grants.FENCED_TABLES, *readonly_grants.COLUMN_FENCED_TABLES}
    others = set(_public_tables(stand_in)) - closed
    assert others and all(_can(stand_in, "SELECT", t) for t in others)
    # What is unreadable on purpose is never warned about on every deploy.
    assert "readonly_grants_tables_unreadable" not in result.output
    assert "readonly_grants_columns_unlisted" not in result.output


def test_the_stored_pages_content_is_the_one_column_closed():
    """Every column of ``page_cache`` is on one of its two lists, and only ``payload`` is closed."""
    fence = readonly_grants.COLUMN_FENCED_TABLES["page_cache"]
    assert sorted((*fence.readable, *fence.fenced)) == sorted(_model_columns("page_cache"))
    assert fence.fenced == ("payload",)
    assert not set(fence.readable) & set(fence.fenced)


def test_no_command_on_the_read_only_role_reads_the_stored_pages_content():
    """The one read of ``page_cache.payload`` is ``serve_page``'s, and only the web app calls it: no
    command (``traen tool``, ``traen doctor``, ``scripts/prod/traen_prod.py`` without ``--write``)
    reaches it, ``BUILD_COMMIT`` set or not, so the fence turns no read-only run into a 42501. The
    sync's rebuild probes the readable columns only."""
    from pathlib import Path

    traen = Path(readonly_grants.__file__).resolve().parents[1]
    readers = {
        p.relative_to(traen.parent).as_posix() for p in traen.rglob("*.py")
        if "payload FROM page_cache" in p.read_text(encoding="utf-8")
    }
    assert readers == {"traen/pages/cache.py"}
    callers = {
        p.relative_to(traen.parent).as_posix() for p in traen.rglob("*.py")
        if "serve_page(" in p.read_text(encoding="utf-8") and p.parent.name != "pages"
    }
    assert callers == {"traen/app/rest.py"}
    cache = (traen / "pages" / "cache.py").read_text(encoding="utf-8")
    probe = cache.split("_PROBE = text(", 1)[1].split('""")', 1)[0]
    assert "payload" not in probe


def test_the_item_stores_two_tables_are_fenced_and_their_models_marked():
    """The literal list, and the marked models (inheritance included) equal to it: the item store's two
    tables, pinned by name, so dropping one from the list and its mark together still fails here."""
    from traen.db.base import Base
    from traen.db.session import register_models

    register_models()
    assert readonly_grants.FENCED_TABLES == ("plan_items", "plan_item_revisions")
    marked = {m.class_.__tablename__ for m in Base.registry.mappers if getattr(m.class_, "__fenced__", False)}
    assert marked == set(readonly_grants.FENCED_TABLES)


def test_the_counts_views_are_pinned_and_the_revisions_append_only():
    assert readonly_grants.COUNT_VIEWS == {
        "plan_item_counts": ("kind_group", "is_open", "overdue_weeks", "items", "content_bytes"),
        "plan_item_revision_counts": ("kind_group", "revisions", "content_bytes"),
        "plan_week_roles": ("week_key", "role"),
    }
    assert "plan_item_revisions" in readonly_grants.APPEND_ONLY_TABLES


def test_a_renamed_readable_column_warns_and_a_new_column_stays_closed(stand_in, monkeypatch):
    fence = readonly_grants.COLUMN_FENCED_TABLES["page_cache"]
    renamed = readonly_grants.ColumnFence(
        readable=tuple(c for c in fence.readable if c != "built_at") + ("stored_at",), fenced=fence.fenced
    )
    monkeypatch.setitem(readonly_grants.COLUMN_FENCED_TABLES, "page_cache", renamed)

    result = _upgrade()

    assert result.exit_code == 0, result.output  # a rename never strands a deploy
    assert "readonly_grants_columns_missing" in result.output and "page_cache.stored_at" in result.output
    assert "readonly_grants_columns_unlisted" in result.output and "page_cache.built_at" in result.output
    assert not _can_column(stand_in, "page_cache", "built_at")
    assert _can_column(stand_in, "page_cache", "page")


def test_the_append_only_step_is_skipped_without_the_app_role(owner):
    result = _upgrade()

    assert result.exit_code == 0, result.output
    assert "append_only_skipped" in result.output and "role absent" in result.output


def test_a_failing_append_only_step_fails_the_command_after_the_fence_ran(stand_in, monkeypatch):
    def refuse():
        raise readonly_grants.AppendOnlyError("traen_app: may delete from tool_calls")

    monkeypatch.setattr(readonly_grants, "refresh_append_only", refuse)
    result = _upgrade()

    assert result.exit_code == 1
    assert "readonly_grants_applied" in result.output  # both steps always run
    assert "append_only_failed" in result.output and "may delete from tool_calls" in result.output


def test_role_absent_the_command_succeeds_and_changes_nothing(monkeypatch, owner):
    monkeypatch.setattr(readonly_grants, "READONLY_ROLE", "traen_wp32_no_such_role")
    with owner.connect() as conn:
        acl = "SELECT relname, relacl::text FROM pg_class WHERE relnamespace = 'public'::regnamespace ORDER BY 1"
        before = conn.execute(text(acl)).all()

    result = _upgrade()

    assert result.exit_code == 0, result.output
    assert "readonly_grants_skipped" in result.output and "role absent" in result.output
    with owner.connect() as conn:
        assert conn.execute(text(acl)).all() == before


def test_a_failing_statement_rolls_the_block_back_and_fails_the_command(stand_in, monkeypatch):
    assert _upgrade().exit_code == 0
    _create_probe(stand_in)
    monkeypatch.setattr(readonly_grants, "SECRET_TABLES", (*readonly_grants.SECRET_TABLES, "wp32_no_such_table"))

    result = _upgrade()

    assert result.exit_code == 1
    assert "readonly_grants_failed" in result.output and "UndefinedTable" in result.output
    # The exception's text (which can quote a connection string) is never printed.
    assert "does not exist" not in result.output and "://" not in result.output
    # The GRANT that ran before the failing REVOKE rolled back with it.
    assert not _can(stand_in, "SELECT", PROBE)
    assert _can(stand_in, "SELECT", "athletes")
    assert not _can(stand_in, "SELECT", "garmin_credentials")


def test_a_block_that_leaves_a_secret_readable_rolls_back_and_fails(stand_in, monkeypatch):
    # A REVOKE that silently does nothing (a non-owner only gets a WARNING) is caught by the
    # check inside the transaction, not by the statement's own error.
    assert _upgrade().exit_code == 0
    _create_probe(stand_in)
    no_revoke = readonly_grants.grant_block()[:2]
    monkeypatch.setattr(readonly_grants, "grant_block", lambda *_: no_revoke)

    result = _upgrade()

    assert result.exit_code == 1
    assert "ReadonlyGrantError" in result.output and "garmin_credentials" in result.output
    assert not _can(stand_in, "SELECT", "garmin_credentials")
    assert not _can(stand_in, "SELECT", PROBE)


def test_an_ungrantable_non_secret_table_warns_and_never_fails_the_command(stand_in, monkeypatch):
    # Stands in for a table another role owns, where the owner's GRANT on it is a no-op: the
    # block's last statement takes the probe's grant away again. A debugging role that cannot
    # read a table must never stop a deploy; only a readable secret does.
    _create_probe(stand_in)
    block = (*readonly_grants.grant_block(), f'REVOKE ALL ON {PROBE} FROM "{STAND_IN}"')
    monkeypatch.setattr(readonly_grants, "grant_block", lambda *_: block)

    result = _upgrade()

    assert result.exit_code == 0, result.output
    assert "readonly_grants_tables_unreadable" in result.output and PROBE in result.output
    assert not _can(stand_in, "SELECT", PROBE)
    assert _can(stand_in, "SELECT", "athletes")  # the rest of the block committed
    for table in readonly_grants.SECRET_TABLES:
        assert not _can(stand_in, "SELECT", table), table


def test_the_role_gains_select_and_schema_usage_only(stand_in):
    assert _upgrade().exit_code == 0

    for table in _public_tables(stand_in):
        for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            assert not _can(stand_in, privilege, table), (privilege, table)
    with stand_in.connect() as conn:
        usage, create = conn.execute(
            text("SELECT has_schema_privilege(:r, 'public', 'USAGE'), has_schema_privilege(:r, 'public', 'CREATE')"),
            {"r": STAND_IN},
        ).one()
    assert usage and not create


def test_provisioning_applies_no_grants(stand_in):
    # provision_user migrates (migrate_to_head) on every provisioning; only the command grants.
    _create_probe(stand_in)
    provision_user("wp32-grants-probe|subject")
    assert not _can(stand_in, "SELECT", PROBE)
    assert not _can(stand_in, "SELECT", "athletes")


def test_the_grants_connect_as_the_migration_role_not_the_runtime_one(stand_in, monkeypatch):
    # In the migrate Job APP_DATABASE_URL is traen_app, which owns no table and cannot grant;
    # DATABASE_URL is traen_owner, the role Alembic migrates as.
    _create_probe(stand_in)
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql+psycopg://nobody:x@127.0.0.1:1/nowhere")

    assert readonly_grants.refresh_readonly_grants() == readonly_grants.GrantRefresh(applied=True)
    assert _can(stand_in, "SELECT", PROBE)
