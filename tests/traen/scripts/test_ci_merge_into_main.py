"""scripts/ci/merge_into_main.sh merges the gated commit into the current `main`, for the checks after it.

auto-merge.yml's head check and lint read the tree this script leaves, so it must leave exactly the
merge GitHub is about to make, say so (`ok=true`), and otherwise say why not: a head that moved on
after its gate is no failure (`ok=false`, the new head's run decides), a commit that does not merge
cleanly is a conflict (`conflict=true`, the step fails). The checkout is shallow, so the merge base
is fetched as deep as it lies.

Run as CI runs it, in a shallow clone of a real (local) origin that carries `refs/pull/N/head`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "ci" / "merge_into_main.sh"
PR = "7"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("git") is None,
    reason="a bash step CI runs on Linux, over git",
)

_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@invalid", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@invalid", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, env={**os.environ, **_GIT_ENV}, capture_output=True,
                          text=True, check=True)
    return done.stdout.strip()


def _commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(repo, "add", *files)
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


class Origin:
    """A bare origin with `main` and a PR branch, and the author's working copy that builds both."""

    def __init__(self, tmp_path: Path) -> None:
        self.bare = tmp_path / "origin.git"
        self.work = tmp_path / "work"
        _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(self.bare))
        _git(tmp_path, "init", "-q", "-b", "main", str(self.work))
        _git(self.work, "remote", "add", "origin", self.bare.as_uri())
        self.tmp = tmp_path

    def main(self, files: dict[str, str], message: str = "main") -> str:
        if _git(self.work, "branch", "--list", "main"):  # a fresh repository is on its unborn main
            _git(self.work, "checkout", "-q", "main")
        sha = _commit(self.work, files, message)
        _git(self.work, "push", "-q", "origin", "main")
        return sha

    def pr(self, files: dict[str, str], *, base: str, message: str = "pr") -> str:
        _git(self.work, "checkout", "-q", "-B", "pr", base)
        sha = _commit(self.work, files, message)
        _git(self.work, "push", "-q", "-f", "origin", f"pr:refs/pull/{PR}/head")
        _git(self.work, "checkout", "-q", "main")
        return sha

    def checkout(self) -> Path:
        """`main` as auto-merge's checkout leaves it: one commit deep, no token."""
        path = self.tmp / "checkout"
        _git(self.tmp, "clone", "-q", "--depth", "1", "--branch", "main", self.bare.as_uri(), str(path))
        return path


def _run(checkout: Path, head_sha: str) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
    env = {**os.environ, **_GIT_ENV, "PR": PR, "HEAD_SHA": head_sha, "GH_TOKEN": "fake-token"}
    done = subprocess.run(["bash", "-e", str(SCRIPT)], cwd=checkout, env=env, capture_output=True, text=True,
                          check=False)
    outputs = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    assert set(done.stdout.splitlines()) <= {f"{k}={v}" for k, v in outputs.items()}, done.stdout
    return done, outputs


def test_a_clean_merge_leaves_the_merge_github_will_make(tmp_path):
    origin = Origin(tmp_path)
    base = origin.main({"traen/a.py": "A = 1\n"})
    gated = origin.pr({"traen/b.py": "B = 2\n"}, base=base)
    moved = origin.main({"traen/c.py": "C = 3\n"})  # main moved after the PR's gate ran
    checkout = origin.checkout()
    done, outputs = _run(checkout, gated)
    assert done.returncode == 0, done.stderr
    assert outputs == {"ok": "true"}
    assert _git(checkout, "rev-parse", "HEAD^1", "HEAD^2").split() == [moved, gated]
    assert {p.name for p in (checkout / "traen").iterdir()} == {"a.py", "b.py", "c.py"}


def test_the_merged_tree_shows_a_name_main_removed_since_the_gate(tmp_path):
    """#927 after #928: #928 dropped a helper's import from a test module and changed its users;
    #927, green on the old main, added one more user to the same module. Git merges the two
    cleanly, and the tree it leaves calls an undefined name, which lint names: what the lint step
    refuses."""
    middle = "".join(f"\n\ndef keep_{n}():\n    return {n}\n" for n in range(6))
    origin = Origin(tmp_path)
    base = origin.main({"traen/mod.py": "from traen.helpers import init_db\n\n\ndef old():\n    return init_db()\n"
                        + middle})
    gated = origin.pr({"traen/mod.py": "from traen.helpers import init_db\n\n\ndef old():\n    return init_db()\n"
                       + middle + "\n\ndef new():\n    return init_db()\n"}, base=base)
    origin.main({"traen/mod.py": "def old():\n    return 1\n" + middle})  # the import and its use go
    checkout = origin.checkout()
    done, outputs = _run(checkout, gated)
    assert done.returncode == 0 and outputs == {"ok": "true"}, done.stderr
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", "--isolated", "--no-cache", "--select", "F821",
                           "traen"], cwd=checkout, capture_output=True, text=True, check=False)
    assert lint.returncode != 0 and "init_db" in lint.stdout, lint.stdout


def test_a_conflict_fails_the_step_says_so_and_leaves_main_as_it_was(tmp_path):
    origin = Origin(tmp_path)
    base = origin.main({"traen/a.py": "A = 1\n"})
    gated = origin.pr({"traen/a.py": "A = 2\n"}, base=base)
    moved = origin.main({"traen/a.py": "A = 3\n"})
    checkout = origin.checkout()
    done, outputs = _run(checkout, gated)
    assert done.returncode != 0
    assert outputs == {"conflict": "true"}
    assert _git(checkout, "rev-parse", "HEAD") == moved
    assert _git(checkout, "status", "--porcelain") == ""


def test_a_head_moved_since_the_gate_merges_nothing_and_fails_nothing(tmp_path):
    origin = Origin(tmp_path)
    base = origin.main({"traen/a.py": "A = 1\n"})
    gated = origin.pr({"traen/b.py": "B = 2\n"}, base=base)
    origin.pr({"traen/b.py": "B = 3\n"}, base=gated, message="pushed after the gate")
    checkout = origin.checkout()
    before = _git(checkout, "rev-parse", "HEAD")
    done, outputs = _run(checkout, gated)
    assert done.returncode == 0, done.stderr
    assert outputs == {"ok": "false"}
    assert "moved on" in done.stderr
    assert _git(checkout, "rev-parse", "HEAD") == before


def test_a_merge_base_deeper_than_the_first_fetch_is_found(tmp_path):
    origin = Origin(tmp_path)
    base = origin.main({"traen/a.py": "A = 0\n"})
    gated = origin.pr({"traen/b.py": "B = 2\n"}, base=base)
    for n in range(1, 61):  # past the first fetch's 50
        last = origin.main({"traen/a.py": f"A = {n}\n"}, message=f"main {n}")
    checkout = origin.checkout()
    done, outputs = _run(checkout, gated)
    assert done.returncode == 0 and outputs == {"ok": "true"}, done.stderr
    assert _git(checkout, "rev-parse", "HEAD^1", "HEAD^2").split() == [last, gated]
