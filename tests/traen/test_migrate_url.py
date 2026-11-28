"""A `%` in DATABASE_URL reaches the migrations intact.

A password holding `@`, `/` or `%` is percent-encoded in a URL, and `alembic/env.py` once wrote the
URL into Alembic's configparser, which read the `%` as interpolation: every migration, the deploy's
`traen coach upgrade` among them, failed before it began.
"""

from __future__ import annotations

import io
import os

from sqlalchemy.engine import make_url

from alembic import command
from traen.db.migrate import alembic_config


def _percent_encoded(url: str) -> str:
    """``url`` with every byte of its password percent-encoded: the same password, spelled with ``%``."""
    parts = make_url(url)
    password = "".join(f"%{byte:02X}" for byte in parts.password.encode())
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.drivername}://{parts.username}:{password}@{parts.host}{port}/{parts.database}"


def test_a_percent_encoded_password_reaches_the_migrations(monkeypatch):
    url = _percent_encoded(os.environ["DATABASE_URL"])
    assert "%" in url
    monkeypatch.setenv("DATABASE_URL", url)
    config = alembic_config()
    config.stdout = io.StringIO()
    command.current(config)  # env.py online: connects with the decoded password, reads the revision
    assert "(head)" in config.stdout.getvalue()
