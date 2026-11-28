"""``core-purity`` holds that the domain core takes its session, engine and settings from its caller.

These plants show the guard catches each way in, in a module of the core: its own settings, its own
session, the CLI framework, the app host named in its text. Every module's import of the app host
is ``layer-order``'s (``test_harness_layer_order.py``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture
from scripts.harness import paths as _paths

ROOT = Path(__file__).resolve().parents[3]


def _plant(scratch_tree: Path, relative: str, source: str) -> None:
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    (scratch_tree / relative).write_text(source, encoding="utf-8")


def test_the_real_core_takes_its_handles_from_its_caller():
    result = architecture.check_core_purity()
    assert result.ok, result.detail


@pytest.mark.parametrize("relative, source, pattern", [
    ("traen/analytics/_probe_core.py", "def f():\n    return get_settings().x\n", "get_settings("),
    ("traen/plan/_probe_core.py", "def f():\n    with open_session() as s:\n        return s\n", "open_session("),
    ("traen/coach/_probe_core.py", "import typer\n", "import typer"),
    ("traen/pages/dashboard/_probe_core.py", "# from traen.app import tools\n", "from traen.app"),
], ids=["own-settings", "own-session", "cli-framework", "app-host-in-a-comment"])
def test_a_core_module_that_acquires_its_own_handles_fails(scratch_tree, relative, source, pattern):
    _plant(scratch_tree, relative, source)
    result = architecture.check_core_purity()
    assert not result.ok
    assert f"{relative} uses {pattern!r}" in result.detail


def test_an_adapter_may_open_its_session(scratch_tree):
    _plant(scratch_tree, "traen/commands/_probe_ok.py", "def f():\n    with open_session() as s:\n        return s\n")
    assert architecture.check_core_purity().ok
