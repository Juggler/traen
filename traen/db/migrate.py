"""Alembic migration entry point — the one way the schema is created/evolved.

Production and tests both bring the database to head through `run_migrations()`;
the models never create their own tables (the one `create_all`, in
`tests/traen/db/test_head_schema.py`, renders them into a throwaway schema to compare).
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic.config import Config

from alembic import command

_ROOT = Path(__file__).resolve().parents[2]


def alembic_config() -> Config:
    """Alembic config with an absolute script location and the app's DATABASE_URL
    (env.py sets the URL from settings, so this works from any working directory)."""
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "alembic"))
    return cfg


def run_migrations() -> None:
    """Bring the database to the latest Alembic revision (upgrade head).

    Runs inside ordinary app commands now (``coach.migrate_to_head`` bootstraps a
    fresh DB through Alembic so RLS is never absent), whose ``--json`` stdout must stay
    clean — so alembic's INFO migration chatter ("Context impl …", "Running
    upgrade …") is silenced here. Warnings and errors still surface.
    """
    logging.getLogger("alembic").setLevel(logging.WARNING)
    command.upgrade(alembic_config(), "head")
