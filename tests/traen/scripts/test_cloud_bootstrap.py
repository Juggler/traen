"""The cloud start-up step runs only in a cloud session, never drops a database, and
never fails or floods the session it starts.

`scripts/session_hydrate.sh` is every session's SessionStart hook, local and cloud
alike; in a claude.ai/code container it runs `scripts/cloud_bootstrap.sh`. Both are
driven here the way the hook drives them: bash in a subprocess, with a chosen
environment, in a scratch directory laid out like the repo. The tools the bootstrap
calls (uv, npm, the Postgres commands, sudo) are stubs on PATH that record what they
were asked, so nothing here installs a package or touches a database.

Linux only, like the containers the scripts are for. On Windows, point
TRAEN_TEST_BASH at Git Bash to run them anyway.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
BASH = os.environ.get("TRAEN_TEST_BASH") or (None if sys.platform == "win32" else shutil.which("bash"))
STEPS = ("python_deps", "postgres", "web_deps", "spa", "chromium")

pytestmark = pytest.mark.skipif(
    BASH is None, reason="bash scripts for Linux containers; set TRAEN_TEST_BASH to run them on Windows"
)


def _hydrate(root: Path, bootstrap: str | None, **env: str) -> subprocess.CompletedProcess:
    """Run session_hydrate.sh from a scratch copy, with a fake bootstrap beside it."""
    (root / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "scripts" / "session_hydrate.sh", root / "scripts")
    if bootstrap is not None:
        (root / "scripts" / "cloud_bootstrap.sh").write_text(bootstrap, encoding="utf-8", newline="\n")
    inherited = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_REMOTE"}
    # GIT_DIR at nothing, so the hydrate's git steps fail here instead of reaching a real repo.
    inherited["GIT_DIR"] = str(root / "no-repo")
    return subprocess.run(
        [BASH, "scripts/session_hydrate.sh"],
        cwd=root,
        env={**inherited, **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("env", "runs"),
    [
        ({}, False),
        ({"CLAUDE_CODE_REMOTE": "true"}, True),
        ({"CLAUDE_CODE_REMOTE": "false"}, False),
    ],
    ids=["local", "cloud", "remote-false"],
)
def test_the_bootstrap_runs_only_in_a_cloud_session(tmp_path, env, runs):
    result = _hydrate(tmp_path, 'echo ran > "$(dirname "$0")/../bootstrap-ran"\n', **env)
    assert result.returncode == 0
    assert (tmp_path / "bootstrap-ran").exists() is runs


def test_a_missing_or_failing_bootstrap_never_blocks_the_session(tmp_path):
    assert _hydrate(tmp_path / "missing", None, CLAUDE_CODE_REMOTE="true").returncode == 0
    assert _hydrate(tmp_path / "failing", "exit 1\n", CLAUDE_CODE_REMOTE="true").returncode == 0


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, env=_GIT_ENV, check=True, capture_output=True, text=True
    ).stdout.strip()


_GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "CLAUDE_CODE_REMOTE"},
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def _commit(cwd: Path, name: str) -> None:
    (cwd / name).write_text(name, encoding="utf-8")
    _git(cwd, "add", name)
    _git(cwd, "commit", "-q", "-m", name)


@pytest.mark.parametrize(
    ("local", "says"),
    [
        ("even", "main is already at origin/main."),
        ("behind", "main fast-forwarded to origin/main."),
        ("ahead", "main is 1 commit(s) ahead of origin/main, left as-is."),
    ],
)
def test_the_sync_line_says_what_happened_to_main(tmp_path, local, says):
    """A merge with nothing to do exits 0, so the line once said "fast-forwarded" for an
    even or ahead `main` that had not moved; a session then trusted a sync that never was."""
    origin, work, other = tmp_path / "origin.git", tmp_path / "work", tmp_path / "other"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    (work / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "session_hydrate.sh", work / "scripts")
    _git(work, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(work, "add", "scripts")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "push", "-q", "origin", "main")
    if local == "behind":
        _git(tmp_path, "clone", "-q", str(origin), str(other))
        _commit(other, "upstream")
        _git(other, "push", "-q", "origin", "main")
    elif local == "ahead":
        _commit(work, "local")

    result = subprocess.run(
        [BASH, "scripts/session_hydrate.sh"], cwd=work, env=_GIT_ENV, capture_output=True, text=True, timeout=60
    )

    assert result.returncode == 0
    assert result.stdout.strip() == f"session_hydrate: {says}", result.stdout


# Each stub records its call, prints the kind of noise a real install does, fails when
# named in STUB_FAIL, and then leaves behind what the real tool would.
STUB_ACTIONS = {
    "uv": 'if [ "$1" = sync ]; then mkdir -p .venv/bin && cp "$(dirname "$0")/python-stub" .venv/bin/python; fi\n',
    # STUB_BLOCKED: the proxy refuses the browser download, then the installer's own errors.
    "python-stub": (
        'if [ -n "${STUB_BLOCKED:-}" ]; then\n'
        "  echo \"Error: Download failed: server returned code 403 body 'request blocked: no rule"
        " or allowlist entry allows host \\\"cdn.playwright.dev\\\"'\"\n"
        '  printf "Failed to install browsers\\nError: Download failure, code=1\\n"; exit 1\n'
        "fi\n"
    ),
    "npm": (
        'case "$*" in\n'
        '  "--prefix web ci") mkdir -p web/node_modules ;;\n'
        '  "--prefix web run build") mkdir -p web/dist && touch web/dist/index.html ;;\n'
        "esac\n"
    ),
    "pg_isready": 'if [ -n "${PG_DOWN_ONCE:-}" ] && [ ! -e "$PG_DOWN_ONCE" ]; then touch "$PG_DOWN_ONCE"; exit 1; fi\n',
    "pg_ctlcluster": "",
    "service": "",
    "sudo": '[ "$1" = -u ] && shift 2\nexec "$@"\n',
    "psql": 'cat >>"$STUB_LOG.sql"\n',
}


def _stubs(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, action in STUB_ACTIONS.items():
        called = "python" if name == "python-stub" else name
        path = bin_dir / name
        path.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "{called} $*" >>"$STUB_LOG"\n'
            f'for i in $(seq 40); do echo "{called}: noise $i"; done\n'
            f'case " ${{STUB_FAIL:-}} " in *" {called} "*) exit 1 ;; esac\n' + action,
            encoding="utf-8",
            newline="\n",
        )
        path.chmod(0o755)
    return bin_dir


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "scripts" / "cloud_bootstrap.sh", root / "scripts")
    shutil.copy(REPO / "scripts" / "test_db.sql", root / "scripts")
    (root / "web" / "src").mkdir(parents=True)
    (root / "web" / "src" / "main.js").write_text("export {};\n", encoding="utf-8")
    (root / "web" / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
    return root


def _bootstrap(root: Path, **env: str) -> tuple[subprocess.CompletedProcess, str]:
    """One run against the stubs; returns the result and the calls it made."""
    scratch = root.parent
    calls = scratch / "calls.log"
    calls.unlink(missing_ok=True)
    (scratch / "tmp").mkdir(exist_ok=True)
    # Never the running session's own env file: run inside a cloud session, the
    # bootstrap would put this scratch venv on that session's PATH.
    inherited = {k: v for k, v in os.environ.items() if k != "CLAUDE_ENV_FILE"}
    result = subprocess.run(
        [BASH, "scripts/cloud_bootstrap.sh"],
        cwd=root,
        env={
            **inherited,
            "PATH": f"{scratch / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(calls),
            "TMPDIR": str(scratch / "tmp"),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result, calls.read_text(encoding="utf-8") if calls.exists() else ""


def test_a_clean_run_does_every_step_and_says_so_in_one_line(tmp_path):
    _stubs(tmp_path)
    env_file = tmp_path / "claude.env"
    result, calls = _bootstrap(_repo(tmp_path), CLAUDE_ENV_FILE=str(env_file))

    assert result.returncode == 0
    assert len(result.stdout.splitlines()) == 1, result.stdout
    assert all(f"{step} ok" in result.stdout for step in STEPS), result.stdout
    assert "not on PATH" not in result.stdout
    for call in (
        "uv sync --locked --extra dev",
        "npm --prefix web ci",
        "npm --prefix web run build",
        "python -m playwright install chromium",
    ):
        assert call in calls
    assert 'export PATH="' in env_file.read_text(encoding="utf-8")
    assert ".venv/bin" in env_file.read_text(encoding="utf-8")


def test_a_rerun_reinstalls_and_rebuilds_only_what_changed(tmp_path):
    _stubs(tmp_path)
    root = _repo(tmp_path)
    first, _ = _bootstrap(root)
    assert "The venv is not on PATH" in first.stdout  # no CLAUDE_ENV_FILE to put it there
    main_js, lockfile = root / "web" / "src" / "main.js", root / "web" / "package-lock.json"
    # "Older" and "newer" by the clock the bootstrap compares with: the build's own
    # mtime, stamped by a child process on the real clock. Never time.time(), which the
    # time-travel canary moves for this process alone.
    built = (root / "web" / "dist" / "index.html").stat().st_mtime

    past = built - 3600
    for path in (main_js, lockfile):
        os.utime(path, (past, past))
    _, calls = _bootstrap(root)
    assert "npm" not in calls

    future = built + 3600
    os.utime(main_js, (future, future))
    _, calls = _bootstrap(root)
    assert "npm --prefix web run build" in calls
    assert "npm --prefix web ci" not in calls

    lockfile.write_text('{"lockfileVersion": 3, "changed": true}\n', encoding="utf-8")
    _, calls = _bootstrap(root)
    assert "npm --prefix web ci" in calls


def test_postgres_is_started_and_created_but_never_dropped(tmp_path):
    _stubs(tmp_path)
    result, calls = _bootstrap(_repo(tmp_path), PG_DOWN_ONCE=str(tmp_path / "pg-was-down"))

    assert "postgres ok" in result.stdout
    assert "pg_ctlcluster 16 main start" in calls
    sql = (tmp_path / "calls.log.sql").read_text(encoding="utf-8")
    assert sql == (REPO / "scripts" / "test_db.sql").read_text(encoding="utf-8")
    assert "CREATE DATABASE" in _statements(sql) and "NOT EXISTS" in _statements(sql)
    assert "DROP" not in _statements(sql).upper()


def _statements(sql: str) -> str:
    """The SQL with its `--` comment lines dropped."""
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def test_every_setup_makes_the_test_role_from_the_one_sql_file():
    """Four setups made the role and databases with four SQL blocks that had already drifted
    (only one granted CREATEDB to a role made without it). Each now pipes scripts/test_db.sql,
    and only dev_postgres.sh, which recreates on purpose, drops first."""
    setups = {
        "scripts/dev_postgres.sh": '< "$(dirname "$0")/test_db.sql"',
        "scripts/cloud_bootstrap.sh": "< scripts/test_db.sql",
        ".github/workflows/checks.yml": "< scripts/test_db.sql",
        ".github/workflows/time-travel.yml": "< scripts/test_db.sql",
    }
    for path, pipes in setups.items():
        text = (REPO / path).read_text(encoding="utf-8")
        assert pipes in text, path
        assert "CREATE ROLE" not in text and "CREATE DATABASE" not in text, path
    assert "DROP DATABASE" in (REPO / "scripts" / "dev_postgres.sh").read_text(encoding="utf-8")
    assert "DROP" not in _statements((REPO / "scripts" / "test_db.sql").read_text(encoding="utf-8")).upper()


def test_failures_are_reported_briefly_and_never_raised(tmp_path):
    _stubs(tmp_path)
    env_file = tmp_path / "claude.env"
    result, _ = _bootstrap(_repo(tmp_path), STUB_FAIL="uv npm psql", CLAUDE_ENV_FILE=str(env_file))

    assert result.returncode == 0
    assert all(f"{step} FAILED" in result.stdout for step in STEPS), result.stdout
    # The summary, then each failed step's name and its last three lines — never the
    # 40 lines of noise every stub printed.
    assert len(result.stdout.splitlines()) <= 1 + 4 * len(STEPS), result.stdout
    assert not env_file.exists()


def test_a_blocked_browser_download_names_the_network_setting(tmp_path):
    # Seen in a cloud session on 2026-11-21: the tail showed only the installer's errors,
    # never the proxy's refusal above them.
    _stubs(tmp_path)
    result, _ = _bootstrap(_repo(tmp_path), STUB_BLOCKED="1")

    assert result.returncode == 0
    assert "chromium FAILED" in result.stdout, result.stdout
    assert "cdn.playwright.dev" in result.stdout.splitlines()[-1], result.stdout
