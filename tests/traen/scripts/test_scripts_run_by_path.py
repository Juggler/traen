"""Every script the wiki says to run by path (`python scripts/<dir>/<name>.py`) imports when run so.

A script run by path has its own folder on `sys.path`, not the repository root, so an absolute
`from scripts.… import …` fails unless the script puts the root there first. The request-budget
capture in operations.md crashed at its first step that way (`sanitize_capture.py`, found
2026-11-28). Each script that imports the `scripts` package is run with `--help` from outside
the repository, in isolated mode, as an operator would run it.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "scripts"


def _run_by_path() -> list[str]:
    """Scripts with a `__main__` block that import the `scripts` package (harness and hooks aside)."""
    found = []
    for path in sorted(SCRIPTS.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("scripts/harness/") or path.name in {"__init__.py", "__main__.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        if "__name__ == \"__main__\"" in text and ("\nfrom scripts." in text or "\nimport scripts." in text):
            found.append(rel)
    return found


def test_the_list_is_not_empty():
    assert "scripts/perf/sanitize_capture.py" in _run_by_path()


@pytest.mark.parametrize("script", _run_by_path())
def test_a_script_imports_when_run_by_path(script, tmp_path):
    done = subprocess.run(
        [sys.executable, "-I", str(ROOT / script), "--help"],
        cwd=tmp_path, capture_output=True, text=True, check=False, timeout=120,
    )
    assert done.returncode == 0, done.stderr[-2000:]
