"""The Scaleway database URLs require TLS, and the bootstrap keeps it (m002 TASK-005).

Terraform composes DATABASE_URL, APP_DATABASE_URL and CLAUDE_READONLY_URL in
`infra/scaleway/database.tf`. Scaleway's PostgreSQL offers TLS but cannot be made to refuse
a plaintext connection, so the URLs are where TLS is required (SEC-007): the first test
fails a format that drops `sslmode=require` or `channel_binding=require`.

`scripts/infra/bootstrap_db.py` reads those URLs from Secret Manager (through
`scripts/infra/scw_cli.py`, tested in `test_scw_cli.py`) and turns them into libpq
connections. The rest pin its pure parts: the URL conversion keeps TLS, and the password is
decoded exactly.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.infra import bootstrap_db

DATABASE_TF = Path(__file__).resolve().parents[3] / "infra" / "scaleway" / "database.tf"
URL = (
    "postgresql+psycopg://traen_app:p%40ss%2Fword@192.0.2.1:5432/traen"
    "?sslmode=require&channel_binding=require"
)


def test_terraform_composes_every_database_url_with_tls_required() -> None:
    formats = re.findall(r'"(postgresql\+psycopg://[^"]*)"', DATABASE_TF.read_text(encoding="utf-8"))
    assert formats, "no database URL format found in infra/scaleway/database.tf"
    for fmt in formats:
        query = parse_qs(urlsplit(fmt).query)
        assert query.get("sslmode") == ["require"], fmt
        assert query.get("channel_binding") == ["require"], fmt


def test_libpq_url_swaps_the_driver_and_keeps_tls() -> None:
    assert bootstrap_db.libpq_url(URL) == (
        "postgresql://traen_app:p%40ss%2Fword@192.0.2.1:5432/traen?sslmode=require&channel_binding=require"
    )


def test_libpq_url_can_name_another_database() -> None:
    assert bootstrap_db.libpq_url(URL, "rdb") == (
        "postgresql://traen_app:p%40ss%2Fword@192.0.2.1:5432/rdb?sslmode=require&channel_binding=require"
    )


def test_password_is_percent_decoded() -> None:
    assert bootstrap_db.password_of(URL) == "p@ss/word"


def test_a_url_without_a_password_stops() -> None:
    with pytest.raises(SystemExit, match="no password"):
        bootstrap_db.password_of("postgresql+psycopg://traen_app@host:1/traen")


# ── `grants`: both steps attempted, then every check read-only ───────────────────
#
# The real statements run against stand-in roles in tests/traen/db/test_privilege_login.py; here the
# steps are stubbed (the read-only step creates `claude_readonly` by name, which no test cluster may
# hold) and the order and the exit status are pinned on the real test database's transactions.


def _owner_connection():
    import os

    import psycopg

    return psycopg.connect(os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1),
                           autocommit=True)


def test_a_failed_app_step_still_runs_the_readonly_step_and_the_checks_and_exits_1(monkeypatch, capsys) -> None:
    from traen.db import readonly_grants

    ran: list[str] = []

    def app_step(cur):
        ran.append("app")
        raise readonly_grants.AppendOnlyError("traen_app: may delete from athletes")

    def readonly_step(cur, password):
        ran.append("readonly")
        return readonly_grants.GrantWarnings()

    def audit(cur):
        cur.execute("SELECT current_setting('transaction_read_only')")
        ran.append(f"audit read_only={cur.fetchone()[0]}")
        return readonly_grants.PrivilegeAudit(readonly_checked=True, app_checked=True, exposures=[])

    monkeypatch.setattr(bootstrap_db, "apply_app_grants", app_step)
    monkeypatch.setattr(bootstrap_db, "apply_readonly_role", readonly_step)
    monkeypatch.setattr(readonly_grants, "privilege_audit", audit)
    with _owner_connection() as conn:
        assert bootstrap_db.apply_grants(conn.cursor(), "x") == 1
    assert ran == ["app", "readonly", "audit read_only=on"]
    assert "FAILED traen_app grants (rolled back): AppendOnlyError: traen_app: may delete from athletes" in (
        capsys.readouterr().err)


def test_an_exposure_after_both_steps_exits_1_and_names_it(monkeypatch, capsys) -> None:
    from traen.db import readonly_grants

    monkeypatch.setattr(bootstrap_db, "apply_app_grants", lambda cur: ["public"])
    monkeypatch.setattr(bootstrap_db, "apply_readonly_role", lambda cur, pw: readonly_grants.GrantWarnings())
    exposure = "claude_readonly: holds a privilege on page_cache.payload"
    monkeypatch.setattr(readonly_grants, "privilege_audit", lambda cur: readonly_grants.PrivilegeAudit(
        readonly_checked=True, app_checked=True, exposures=[exposure]))
    with _owner_connection() as conn:
        assert bootstrap_db.apply_grants(conn.cursor(), "x") == 1
    err = capsys.readouterr().err
    assert "EXPOSED claude_readonly: holds a privilege on page_cache.payload" in err

    monkeypatch.setattr(readonly_grants, "privilege_audit", lambda cur: readonly_grants.PrivilegeAudit(
        readonly_checked=True, app_checked=True, exposures=[]))
    with _owner_connection() as conn:
        assert bootstrap_db.apply_grants(conn.cursor(), "x") == 0


def test_a_database_error_in_a_step_prints_its_type_and_sqlstate_only(monkeypatch, capsys) -> None:
    import psycopg

    from traen.db import readonly_grants

    def readonly_step(cur, password):
        cur.execute("SELECT * FROM no_such_table_p2a")

    monkeypatch.setattr(bootstrap_db, "apply_app_grants", lambda cur: ["public"])
    monkeypatch.setattr(bootstrap_db, "apply_readonly_role", readonly_step)
    monkeypatch.setattr(readonly_grants, "privilege_audit", lambda cur: readonly_grants.PrivilegeAudit(
        readonly_checked=False, app_checked=False))
    with _owner_connection() as conn:
        assert bootstrap_db.apply_grants(conn.cursor(), "x") == 1
    err = capsys.readouterr().err
    undefined = psycopg.errors.UndefinedTable.__name__
    assert f"FAILED claude_readonly grants (rolled back): {undefined}, SQLSTATE 42P01" in err
    assert "no_such_table_p2a" not in err
