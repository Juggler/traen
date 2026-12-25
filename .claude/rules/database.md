---
paths:
  - "alembic/**/*"
  - "traen/db/**/*"
---

# The database

- Schema changes are Alembic migrations kept equal to the ORM (`test_migrations_match_models` runs `alembic
  check`). Production has run every migration on `main`: never edit one in place, always stack a new one (an
  edit never runs in production: the 2026-07-10 outage, `alembic/versions/a3d47e9c51b0_*`).
- The deploy migrates before it rolls the container, so a column or table the running image names leaves in
  two releases: first the code stops naming it (the ORM's `exclude_properties`), then a later migration drops
  it (D105). Set `lock_timeout` in every migration.
- An ORM model leaves with its migration and its `register_models` entry (`traen/db/session.py`).
- The RLS policies live in the migrations: bootstrap a database only with `traen coach upgrade`. Grants of the
  read-only role: `traen/db/readonly_grants.py`.
- This is tier 2 (`AGENTS.md`, "Who decides what"), and a new table or column answers principle 19 in
  `PRINCIPLES.md` first.
