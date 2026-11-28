"""The read-only production role must keep every secret the schema holds hidden.

`traen/db/readonly_grants.py` grants SELECT on every table to `claude_readonly` and then
revokes `SECRET_TABLES`, the one list of secret tables, which both `traen coach upgrade` (after
every migration) and the operator's `scripts/infra/bootstrap_db.py grants` apply. That list is
therefore the whole secret boundary for a session that reads production: a new table holding
ciphertext would become readable on the next deploy. These tests turn that into a build failure,
and keep `scripts/prod_readonly_role.sql` from growing a second copy of the grants.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path

import traen.db
from traen.db.base import Base
from traen.db.readonly_grants import COLUMN_FENCED_TABLES, FENCED_TABLES, SECRET_TABLES, grant_block

SQL = Path(__file__).resolve().parents[3] / "scripts" / "prod_readonly_role.sql"


def _sql_statements() -> str:
    """The operator file without its comments: what actually executes."""
    return "\n".join(line.split("--", 1)[0] for line in SQL.read_text(encoding="utf-8").splitlines())


def _schema_tables() -> dict:
    """Every ORM table: each `traen/db/*models.py` module, plus `identity` (users, athletes)."""
    for module in pkgutil.iter_modules(traen.db.__path__):
        if module.name.endswith("models") or module.name == "identity":
            importlib.import_module(f"traen.db.{module.name}")
    return Base.metadata.tables


def test_every_hidden_table_exists():
    tables = _schema_tables()
    hidden = {*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES}
    assert {"garmin_credentials", "push_subscriptions"} <= hidden
    assert hidden <= set(tables), f"the REVOKE names tables the schema lacks: {sorted(hidden - set(tables))}"


def test_every_table_holding_ciphertext_is_hidden():
    # Secrets at rest are Fernet ciphertext in `*_enc` columns (traen/db/garmin_models.py).
    encrypted = {
        name for name, table in _schema_tables().items() if any(c.name.endswith("_enc") for c in table.columns)
    }
    assert encrypted, "no *_enc column found — the convention this test relies on has moved"
    assert encrypted <= set(SECRET_TABLES), f"readable ciphertext: {sorted(encrypted - set(SECRET_TABLES))}"


def test_the_revoke_follows_the_grant_and_names_every_fenced_object():
    block = grant_block()
    grant = block.index('GRANT SELECT ON ALL TABLES IN SCHEMA public TO "claude_readonly"')
    revokes = [i for i, s in enumerate(block) if s.startswith("REVOKE")]
    assert len(revokes) == 1 and grant < revokes[0]
    revoked = {*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES}
    assert set(re.findall(r'"(\w+)"', block[revokes[0]])) == {*revoked, "claude_readonly"}
    # After the revoke, only each column-fenced table's readable columns are granted back.
    after = block[revokes[0] + 1:]
    assert len(after) == len(COLUMN_FENCED_TABLES)
    for statement, (table, fence) in zip(after, COLUMN_FENCED_TABLES.items(), strict=True):
        listed = ", ".join(f'"{c}"' for c in fence.readable)
        assert statement == f'GRANT SELECT ({listed}) ON "{table}" TO "claude_readonly"'
        assert not set(fence.fenced) & set(re.findall(r'"(\w+)"', statement))


def test_a_listed_column_that_is_missing_is_left_out_of_the_grant():
    block = grant_block({"page_cache": ["athlete_id", "page"]})
    assert block[-1] == 'GRANT SELECT ("athlete_id", "page") ON "page_cache" TO "claude_readonly"'
    assert grant_block({"page_cache": []})[-1].startswith("REVOKE ALL ON ")


def test_the_operator_file_holds_no_second_copy_of_the_grants():
    # One definition: the file creates the role and its settings; the table grants are the
    # package's. Its transaction is bootstrap_db.apply_grants', so it carries none of its own.
    body = _sql_statements().upper()
    assert "GRANT SELECT" not in body and "REVOKE" not in body
    assert "BEGIN;" not in body and "COMMIT;" not in body


def test_no_password_is_committed():
    assert "PASSWORD" not in _sql_statements().upper()
    assert all("PASSWORD" not in s.upper() for s in grant_block())
