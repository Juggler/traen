"""The pre-push hook runs the fast harness with the checkout's own interpreter, and only for `main`.

It ran a bare `python`, which on a machine whose `python` is a system interpreter without the
dev extras failed the guards on import, and where none was on PATH skipped the gate. It now runs
the venv's (`.venv/bin/python`, or `.venv/Scripts/python.exe` under Git Bash on Windows), falling
back to `python` only when no venv interpreter runs. Each interpreter here is a stub that records
how it was called, in a scratch tree laid out like the checkout.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".githooks" / "pre-push"
MAIN = "refs/heads/x 1111 refs/heads/main 2222\n"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the hook is a bash script; the stub interpreters are shebang scripts",
)


def _stub(path: Path, label: str, *, runs: bool = True, gate: int = 0) -> None:
    """An interpreter that logs each call under `label` and exits `gate`; `runs=False` is one the OS
    will not start. The hook's probe (`-c ""`) only asks whether it starts."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "exit 126\n" if not runs else f'[ "$1" = -c ] && exit 0\necho "{label} $*" >> "$STUB_LOG"\nexit {gate}\n'
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _push(tmp_path: Path, refs: str = MAIN, *, path_python: bool = False):
    """The hook as git runs it, from the tree's top, with a PATH that holds bash, cat and the stubs
    only, so no interpreter of this machine's is found."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("bash", "cat"):
        if not (bin_dir / tool).exists():
            (bin_dir / tool).symlink_to(shutil.which(tool))
    if path_python:
        _stub(bin_dir / "python", "path")
    log = tmp_path / "calls.log"
    env = {"PATH": str(bin_dir), "STUB_LOG": str(log), "HOME": str(tmp_path)}
    done = subprocess.run([shutil.which("bash"), str(HOOK)], cwd=tmp_path / "tree", input=refs, env=env,
                          capture_output=True, text=True, check=False)
    return done, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "tree").mkdir()
    return tmp_path / "tree"


def test_a_push_to_main_runs_the_fast_gate_with_the_venv_python(tmp_path, tree):
    _stub(tree / ".venv" / "bin" / "python", "venv")
    done, calls = _push(tmp_path, path_python=True)
    assert done.returncode == 0, done.stderr
    assert calls == ["venv scripts/harness/check_repo.py --fast"]
    assert ".venv/bin/python" in done.stderr and "working tree" in done.stderr


def test_under_git_bash_the_windows_venv_layout_is_used(tmp_path, tree):
    _stub(tree / ".venv" / "Scripts" / "python.exe", "venv-windows")
    done, calls = _push(tmp_path, path_python=True)
    assert done.returncode == 0, done.stderr
    assert calls == ["venv-windows scripts/harness/check_repo.py --fast"]


def test_a_venv_python_that_will_not_start_falls_back_to_python(tmp_path, tree):
    _stub(tree / ".venv" / "bin" / "python", "venv", runs=False)
    done, calls = _push(tmp_path, path_python=True)
    assert done.returncode == 0, done.stderr
    assert "with python," in done.stderr
    assert calls == ["path scripts/harness/check_repo.py --fast"]


def test_a_red_gate_blocks_the_push(tmp_path, tree):
    _stub(tree / ".venv" / "bin" / "python", "venv", gate=1)
    done, _ = _push(tmp_path)
    assert done.returncode == 1
    assert "pre-push blocked" in done.stderr


def test_no_interpreter_skips_with_a_word(tmp_path, tree):
    done, calls = _push(tmp_path)
    assert done.returncode == 0
    assert calls == [] and "skipping the main gate" in done.stderr


def test_a_push_to_another_branch_runs_nothing(tmp_path, tree):
    _stub(tree / ".venv" / "bin" / "python", "venv", gate=1)
    done, calls = _push(tmp_path, "refs/heads/x 1111 refs/heads/claude/x 2222\n")
    assert done.returncode == 0
    assert calls == []
