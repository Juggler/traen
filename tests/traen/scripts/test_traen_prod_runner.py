"""`scripts/prod/traen_prod.py` — the operator's production runner: what it relays, and
what it keeps out of the relay. No database and no Secret Manager: the credential and
the child are stand-ins."""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.prod import traen_prod

ROOT = Path(__file__).resolve().parents[3]

URL = "postgresql+psycopg://claude_readonly:pw-SECRET-1234@203.0.113.65:5432/rdb?sslmode=require"


def test_the_scrub_hides_the_url_the_password_and_the_host_libpq_names():
    scrub = traen_prod._scrubber(URL)
    line = (
        'connection to server at "203.0.113.65", port 5432 failed: FATAL:  too many connections for role '
        '"claude_readonly" (postgresql://claude_readonly:pw-SECRET-1234@203.0.113.65:5432/rdb)'
    )
    out = scrub(line)
    assert "pw-SECRET-1234" not in out and "203.0.113.65" not in out
    assert 'too many connections for role "claude_readonly"' in out  # the diagnosis survives


def test_the_relay_survives_a_console_that_cannot_encode_the_documents(monkeypatch, tmp_path):
    """A Windows console or redirect encodes in cp1252, which has no arrow or times sign:
    the relay used to die on the first one, after the command itself had succeeded."""
    document = "Base → build · 4 × 8/side @ 28 kg\n"
    monkeypatch.setattr(traen_prod, "database_url", lambda write: URL)
    monkeypatch.setattr(
        traen_prod.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout=document, stderr="", returncode=0)
    )
    out, err = io.BytesIO(), io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="cp1252", newline=""))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(err, encoding="cp1252"))

    code = traen_prod.main(["--subject", "someone@example.com", "--workdir", str(tmp_path), "--", "plan", "show"])
    sys.stdout.flush()

    assert code == 0
    assert out.getvalue().decode("utf-8") == document


@pytest.mark.parametrize("command", [
    ["tool", "plan_items"], ["tool"], ["--", "tool", "plan_brief"],
], ids=["read", "bare", "second-dashes"])
def test_tool_with_write_is_refused_before_the_credential_is_fetched(monkeypatch, capsys, command):
    """``traen tool`` on the app's role would print item text the read-only role is fenced from
    (security L1), and record a call on production."""
    def fetched(write):
        raise AssertionError("the credential was fetched")

    monkeypatch.setattr(traen_prod, "database_url", fetched)
    with pytest.raises(SystemExit) as caught:
        traen_prod.main(["--subject", "someone@example.com", "--write", "--", *command])
    assert caught.value.code == 2
    assert "tool" in capsys.readouterr().err


def test_the_help_says_tool_is_refused_under_write(capsys):
    """Issue 829: ``traen tool`` records each call in ``tool_calls`` on the app's role; it is refused
    there now, so the runner's help says so where ``--write`` is offered."""
    with pytest.raises(SystemExit):
        traen_prod.main(["--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "`tool` is refused" in out
    assert "tool_calls" in traen_prod.__doc__


def _deployed_zone() -> str:
    """The deployment's process zone: the image's ``ENV TZ``."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    (deployed,) = re.findall(r"^ENV TZ=(\S+)", dockerfile, flags=re.MULTILINE)
    return deployed


def test_every_runtime_runs_in_the_images_zone():
    """"Today" and every day key of an athlete with no stored zone follow the process zone, which
    is written in four places: the image, the container's and Jobs' environment, the Jobs' slot
    runner and this runner's child. A zone changed in one of them alone would split the calendar."""
    deployed = _deployed_zone()
    (container,) = re.findall(r'^\s*TZ\s*=\s*"([^"]+)"', (ROOT / "infra/scaleway/app.tf").read_text(encoding="utf-8"),
                              flags=re.MULTILINE)
    (slots,) = re.findall(r"^export TZ=(\S+)", (ROOT / "cron/run.sh").read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert container == slots == traen_prod.DEPLOYMENT_TZ == deployed


@pytest.mark.parametrize("operators", [None, "UTC", "America/New_York"])
def test_the_child_runs_in_the_deployments_zone_whatever_the_operators(monkeypatch, tmp_path, operators):
    """An athlete with no stored zone reads the process zone: a retransform run from a UTC container
    moved old logs' starts by two hours."""
    deployed = _deployed_zone()
    if operators is None:
        monkeypatch.delenv("TZ", raising=False)
    else:
        monkeypatch.setenv("TZ", operators)
    handed = {}

    def child(*args, **kwargs):
        handed.update(kwargs["env"])
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    monkeypatch.setattr(traen_prod, "database_url", lambda write: URL)
    monkeypatch.setattr(traen_prod.subprocess, "run", child)
    traen_prod.main(["--subject", "someone@example.com", "--workdir", str(tmp_path), "--", "plan", "show"])

    assert handed["TZ"] == deployed
    assert "TZ" in traen_prod.__doc__


def test_no_operator_key_is_a_plain_refusal_not_a_traceback(monkeypatch, tmp_path):
    """With no key in the environment and no Scaleway config, the runner says so and stops; it
    used to raise FileNotFoundError from the config read."""
    for name in ("SCW_SECRET_KEY", "SCW_DEFAULT_PROJECT_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    with pytest.raises(SystemExit) as exc:
        traen_prod.database_url(write=False)
    assert "cannot read the Scaleway config" in str(exc.value.code)
    assert "SCW_SECRET_KEY" in str(exc.value.code)
