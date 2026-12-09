import json
import logging
import sys

import structlog
from typer.testing import CliRunner

from traen.cli import app

runner = CliRunner()


def test_sync_requires_a_target(monkeypatch):
    """`traen sync` with neither --athlete nor --all is a usage error (multi-tenant)."""
    result = runner.invoke(app, ["sync"])
    assert result.exit_code != 0  # BadParameter → non-zero exit


def test_sync_athlete_json_emits_per_athlete_results(monkeypatch):
    """`sync --athlete <subject> --json` emits a JSON list of per-athlete results."""
    from traen.db.tenancy import provision_user

    provision_user("dev@example.com")
    fake = {"new_activities": 3, "transformed": 3, "transform_failed": 0, "wellness_days": 7}
    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", lambda days=None: fake)

    result = runner.invoke(app, ["sync", "--athlete", "dev@example.com", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output) == [{"subject": "dev@example.com", **fake}]


def test_sync_skips_an_athlete_whose_pull_is_already_running(monkeypatch):
    """WP31: the Job's pull goes through ``sync_current_athlete`` and so meets the athlete's pull
    lock. While the dashboard or the ``sync_now`` tool pulls that athlete, the Job skips them (that
    pull is landing the same data) rather than pull beside it, and the skip is not a failure; the
    athletes beside them still sync. Both locks are try-locks, so the Job (batch key, then pull
    key) and the app (pull key, then batch key) can never wait on each other."""
    from traen.db.locks import athlete_pull_lock_key, try_hold_advisory_lock
    from traen.db.tenancy import provision_user
    from traen.garmin import service

    busy = provision_user("busy@example.com")
    provision_user("free@example.com")
    monkeypatch.setattr(service.store, "get_credentials", lambda s: {
        "token_version": 1, "token": "t", "password": None, "api_key": None,
    })
    fake = {"new_activities": 1, "transformed": 1, "transform_failed": 0, "wellness_days": 2}
    monkeypatch.setattr(service, "_pull", lambda creds, days: dict(fake))

    held = try_hold_advisory_lock(athlete_pull_lock_key(busy), what="test")
    try:
        result = runner.invoke(app, ["sync", "--all", "--json"])
        alone = runner.invoke(app, ["sync", "--athlete", "busy@example.com", "--json"])
    finally:
        held.release()
    assert result.exit_code == 0, result.output
    synced = {r["subject"]: r for r in json.loads(result.stdout.strip().splitlines()[-1])}
    assert "busy@example.com" not in synced
    assert synced["free@example.com"] == {"subject": "free@example.com", **fake}  # the JSON keeps its shape
    assert "busy@example.com: a pull is already running" in result.output
    assert alone.exit_code == 0 and json.loads(alone.stdout.strip().splitlines()[-1]) == []


def test_sync_unprovisioned_athlete_is_skipped(monkeypatch):
    """An unknown subject is reported (no crash) — and a run where NOTHING
    synced exits non-zero so a scheduled sync can't stay green while the
    mirror silently goes stale."""
    result = runner.invoke(app, ["sync", "--athlete", "nobody@example.com", "--json"])
    assert result.exit_code == 1
    assert "not a provisioned user" in result.output  # skipped, not crashed


def test_sync_partial_transform_failure_warns(monkeypatch):
    """A partial transform surfaces a WARNING in the per-athlete line (no special exit code)."""
    from traen.db.tenancy import provision_user

    provision_user("dev@example.com")
    fake = {"new_activities": 2, "transformed": 1, "transform_failed": 1, "wellness_days": 7}
    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", lambda days=None: fake)

    result = runner.invoke(app, ["sync", "--athlete", "dev@example.com"])
    assert result.exit_code == 0
    assert "WARNING" in result.output and "failed to transform" in result.output


def test_noisy_garmin_loggers_are_silenced():
    from traen.cli import configure_logging

    configure_logging()
    for name in ("garth", "garminconnect", "urllib3"):
        assert logging.getLogger(name).level >= logging.CRITICAL, \
            f"{name} logger should be silenced to avoid traceback noise"


def test_a_logged_exception_prints_without_its_frames_locals(capsys):
    """The CLI runs against production through scripts/prod/traen_prod.py, and a frame's
    locals can hold the database URL: the default rich traceback printed them all
    (179 KB for one refused connection), so the CLI logs a plain one."""
    from traen.cli import app, configure_logging

    configure_logging()

    def connect():
        url = "postgresql://ro:LOCAL-SECRET-SENTINEL@db.example:5432/traen"  # noqa: F841 — a frame local
        raise RuntimeError("too many connections for role")

    try:
        connect()
    except RuntimeError:
        structlog.get_logger("test").warning("lookup failed", exc_info=True)
    err = capsys.readouterr().err

    assert "RuntimeError: too many connections for role" in err
    assert "LOCAL-SECRET-SENTINEL" not in err
    assert app.pretty_exceptions_show_locals is False  # nor an uncaught one


def test_configure_logging_routes_structlog_to_stderr():
    """configure_logging() installs a PrintLoggerFactory backed by sys.stderr,
    so FIT-failure warnings and other log lines never contaminate the JSON
    document that agents parse from stdout.

    Runtime (per-invocation) configuration, NOT import-time: a module-level
    structlog.configure leaked global state into the rest of the test suite.
    Global config is reset afterwards for the same reason.
    """
    from traen.cli import configure_logging

    try:
        configure_logging()
        config = structlog.get_config()
        factory = config.get("logger_factory")
        assert isinstance(factory, structlog.PrintLoggerFactory), (
            f"Expected PrintLoggerFactory, got {type(factory)}"
        )
        assert factory._file is sys.stderr, (
            "structlog logger_factory must write to sys.stderr, not stdout"
        )
    finally:
        structlog.reset_defaults()


def test_sync_all_isolates_one_athletes_unexpected_failure(monkeypatch):
    """--all: an unexpected exception for one athlete is reported and the rest
    still sync (partial success exits 0)."""
    from traen.db.context import current_athlete_id
    from traen.db.tenancy import provision_user

    a_ok = provision_user("ok@example.com")
    provision_user("boom@example.com")

    def fake_sync(days=None):
        if current_athlete_id() == a_ok:
            return {"new_activities": 1, "transformed": 1, "transform_failed": 0, "wellness_days": 1}
        raise RuntimeError("connection reset mid-pull")

    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", fake_sync)
    result = runner.invoke(app, ["sync", "--all"])
    assert result.exit_code == 0
    assert "ok@example.com: 1 new activities" in result.output
    assert "boom@example.com: sync failed: connection reset mid-pull" in result.output


def test_sync_all_every_athlete_failing_exits_nonzero(monkeypatch):
    from traen.db.tenancy import provision_user

    provision_user("a@example.com")

    def fake_sync(days=None):
        raise RuntimeError("Garmin down")

    monkeypatch.setattr("traen.garmin.service.sync_current_athlete", fake_sync)
    result = runner.invoke(app, ["sync", "--all"])
    assert result.exit_code == 1
