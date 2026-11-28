"""`traen coach` CLI — `upgrade` (the Postgres plan store's schema)."""

import json

from alembic.script import ScriptDirectory
from sqlalchemy import text
from typer.testing import CliRunner

from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID
from traen.db.migrate import alembic_config


def test_coach_upgrade_cli_ensures_schema_and_reruns_clean(tmp_path, monkeypatch):

    # Alembic owns versioning; `coach upgrade` migrates to head and is idempotent,
    # reporting "up to date" once current.
    first = CliRunner().invoke(app, ["coach", "upgrade"])
    assert first.exit_code == 0, first.output
    assert "up to date" in first.output

    second = CliRunner().invoke(app, ["coach", "upgrade"])
    assert second.exit_code == 0, second.output
    assert "up to date" in second.output


def test_coach_upgrade_json_reports_status_only(tmp_path, monkeypatch):
    """The migrate Job runs `traen coach upgrade`; since the athlete wiki went it
    seeds no pages, so its JSON carries the status and nothing about pages."""
    result = CliRunner().invoke(app, ["coach", "upgrade", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) =={"status": "ok", "message": "schema is up to date"}


def test_coach_upgrade_bootstraps_a_fresh_database_without_seeding_an_athlete(fresh_database):
    """The migrate Job's command migrates and seeds nobody (WP32 step 5, D102): the CLI's
    default tenant is a placeholder no user belongs to, so a database the command bootstraps
    holds no athlete. ``athletes`` has no row-level security, so its count is the whole table;
    every ``coach_meta`` row references an athlete, so none can exist either, and the count
    under the default tenant's stamp is the row the old seed wrote."""
    for _ in range(2):  # the second run is the idempotent one a redeploy makes
        result = CliRunner().invoke(app, ["coach", "upgrade"])
        assert result.exit_code == 0, result.output

    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    with fresh_database.begin() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == head
        assert conn.execute(text("SELECT count(*) FROM athletes")).scalar_one() == 0
        conn.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(DEFAULT_ATHLETE_ID)})
        assert conn.execute(text("SELECT count(*) FROM coach_meta")).scalar_one() == 0


def test_coach_upgrade_refuses_a_runtime_role_that_bypasses_rls(monkeypatch):
    """The deploy stops when the runtime role is a superuser or holds BYPASSRLS: every tenant's
    isolation rests on that role being bound by row-level security. The test role is neither
    and cannot be made one (no CREATEROLE), so the posture query answers for it; the message
    names the role's posture and never a connection string."""
    from traen.db import coach

    monkeypatch.setattr(coach, "_runtime_role_posture", lambda session: ("app_owner", True, False))
    result = CliRunner().invoke(app, ["coach", "upgrade"])
    assert result.exit_code != 0
    assert isinstance(result.exception, coach.RlsBypassError)
    message = str(result.exception)
    assert "'app_owner'" in message and "superuser=True" in message and "bypassrls=False" in message
    assert "postgresql" not in message and "@" not in message
