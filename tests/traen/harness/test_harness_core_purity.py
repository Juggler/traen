"""``core-purity`` holds that the domain core takes its session, engine and settings from its caller.

One plant per way in, in a module of the core (its own settings, its own session, its own engine, the CLI
framework, named in a comment too), and the same text in an adapter, which may. The check takes ``root``, so the
plants go into a scratch tree under ``tmp_path``. The core's imports of the app host are
``layer-order``'s.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture


def _plant(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


@pytest.mark.parametrize("relative, source, pattern", [
    ("traen/analytics/probe.py", "def f():\n    return get_settings().x\n", "get_settings("),
    ("traen/plan/probe.py", "def f():\n    with open_session() as s:\n        return s\n", "open_session("),
    ("traen/coach/probe.py", "def f():\n    return session_scope(get_engine())\n", "get_engine("),
    ("traen/pages/dashboard/probe.py", "# import typer\n", "import typer"),
], ids=["own-settings", "own-session", "own-engine", "cli-framework-in-a-comment"])
def test_a_core_module_that_acquires_its_own_handles_fails_and_an_adapter_may(tmp_path, relative, source, pattern):
    _plant(tmp_path, "traen/commands/probe.py", source)
    assert architecture.check_core_purity(tmp_path).ok
    _plant(tmp_path, relative, source)
    result = architecture.check_core_purity(tmp_path)
    assert not result.ok and f"{relative} uses {pattern!r}" in result.detail
