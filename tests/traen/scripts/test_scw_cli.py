"""The operator scripts' `scw` helper never lets a secret into an error (m002).

`scripts/infra/scw_cli.py` runs the Scaleway CLI for the bootstrap, the log reader and the
secret copy. A secret read's output IS the secret, so every failure must name the command
and the exit code and nothing it printed. These drive the helper with a fake CLI.
"""

from __future__ import annotations

import base64
import json
import subprocess

import pytest

from scripts.infra import scw_cli

SECRET = "s3cret-value"
ENCODED = base64.b64encode(SECRET.encode()).decode()


@pytest.fixture
def fake_scw(monkeypatch: pytest.MonkeyPatch):
    """Make the next `scw` call exit with `returncode` and print `stdout`; record its argv."""
    calls: list[list[str]] = []

    def install(*, returncode: int = 0, stdout: str = "") -> list[list[str]]:
        monkeypatch.setattr(scw_cli, "binary", lambda: "scw")

        def run(argv, **_):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="")

        monkeypatch.setattr(scw_cli.subprocess, "run", run)
        return calls

    return install


def test_json_out_reads_past_the_windows_permissions_warning(fake_scw) -> None:
    calls = fake_scw(stdout='WARNING: configuration file permissions are too permissive\n[{"id": "x"}]')
    assert scw_cli.json_out("rdb", "instance", "list") == [{"id": "x"}]
    assert calls == [["scw", "rdb", "instance", "list", "-o", "json"]]


def test_secret_value_reads_the_latest_enabled_version_and_decodes_it(fake_scw) -> None:
    calls = fake_scw(stdout=json.dumps({"revision": 2, "data": ENCODED}))
    assert scw_cli.secret_value("DATABASE_URL") == SECRET
    assert "secret-path=/traen" in calls[0]
    assert "secret-name=DATABASE_URL" in calls[0]
    assert "revision=latest_enabled" in calls[0]


@pytest.mark.parametrize(
    ("returncode", "stdout"),
    [
        (1, json.dumps({"data": ENCODED})),  # the CLI failed after printing the value
        (0, f"{SECRET} with no JSON at all"),
        (0, '{"data": "' + SECRET + '"'),  # truncated JSON
        (0, json.dumps({"data": SECRET + "!"})),  # not base64
        (0, json.dumps({"value": ENCODED})),  # no data field
    ],
)
def test_a_failed_secret_read_never_echoes_what_the_cli_printed(fake_scw, returncode: int, stdout: str) -> None:
    fake_scw(returncode=returncode, stdout=stdout)
    with pytest.raises(scw_cli.ScwError) as exc:
        scw_cli.secret_value("DATABASE_URL")
    message = str(exc.value)
    assert "/traen/DATABASE_URL" in message
    assert SECRET not in message and ENCODED not in message
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


def test_binary_prefers_scw_bin(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    exe = tmp_path / "scw-custom"
    exe.write_text("")
    monkeypatch.setenv("SCW_BIN", str(exe))
    assert scw_cli.binary() == str(exe)


CONFIG = """\
secret_key: default-key
default_project_id: p-default
profiles:
  traen:
    secret_key: traen-key
    default_project_id: p-traen
"""


@pytest.fixture
def config_home(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """A home whose Scaleway config holds `text` (none when `text` is None)."""

    def write(text: str | None):
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        if text is not None:
            path = tmp_path / ".config" / "scw" / "config.yaml"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return tmp_path

    return write


def test_the_default_profile_is_the_top_level_and_the_others_sit_under_profiles(config_home) -> None:
    config_home(CONFIG)
    assert scw_cli.operator_profile("default")["secret_key"] == "default-key"
    assert scw_cli.operator_profile("traen")["default_project_id"] == "p-traen"


@pytest.mark.parametrize(
    ("text", "said"),
    [(None, "cannot read the Scaleway config"), (": [", "cannot read the Scaleway config"),
     ("profiles: {}", "no secret key for Scaleway profile 'traen'"),
     ("- a list", "no secret key for Scaleway profile 'traen'")],
)
def test_a_missing_profile_or_unreadable_config_is_a_scw_error_naming_no_value(config_home, text, said) -> None:
    home = config_home(text)
    with pytest.raises(scw_cli.ScwError) as exc:
        scw_cli.operator_profile("traen")
    assert said in str(exc.value) and str(home) in str(exc.value)
