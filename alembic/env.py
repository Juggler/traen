"""Alembic environment for traen's single Postgres database.

The URL and the target metadata come from the app, not alembic.ini: the URL is
`TraenSettings.database_url` (so CLI/CI/prod all migrate the DB they're pointed at)
and the metadata is the one `Base` that carries every table (Garmin mirror + the
canonical plan tables).

The URL goes to SQLAlchemy directly, never through Alembic's config: that is a
configparser, which reads a `%` as interpolation, and a password holding `@`, `/` or
`%` is percent-encoded in a URL, so every migration failed before it began
(`tests/traen/test_migrate_url.py`).
"""

from sqlalchemy import create_engine, pool

from alembic import context
from traen.config import get_settings
from traen.db.base import Base
from traen.db.session import register_models

# Register every table on Base.metadata before autogenerate/compare: the one list of model modules
# (``register_models``), so a new module cannot be missed here.
register_models()

database_url = get_settings().database_url

# NB: no fileConfig(alembic.ini) here. run_migrations() runs inside ordinary app
# commands (upgrade bootstraps a fresh DB through Alembic so RLS is never absent),
# and the app owns logging — structlog to stderr, stdout reserved for --json. Left
# to alembic, fileConfig would install a console handler and spam migration INFO
# onto that reserved stdout.

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(database_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
