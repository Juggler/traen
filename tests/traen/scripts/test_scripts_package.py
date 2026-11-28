"""Inside the suite, the top-level `scripts` package is the repository's, never this folder.

This folder is the package `tests.traen.scripts`; the tests here import `scripts.census_db`,
`scripts.infra.…` and `scripts.harness.…`. That resolves to the repository's `scripts/` only
while no test puts `tests/traen` itself on `sys.path` (pytest's default import mode puts the
repository root there, because `tests/` and `tests/traen/` are packages). Were `tests/traen` on
it, `import scripts` would find this folder first and every script test would test nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

import scripts
import tests.traen.scripts as this_package

ROOT = Path(__file__).resolve().parents[3]


def test_the_top_level_scripts_package_is_the_repositorys():
    assert Path(scripts.__file__).resolve() == (ROOT / "scripts" / "__init__.py").resolve()
    assert Path(this_package.__file__).resolve() == Path(__file__).resolve().with_name("__init__.py")
    assert sys.modules["scripts"] is scripts


def test_tests_traen_is_not_on_sys_path():
    tests_traen = (ROOT / "tests" / "traen").resolve()
    assert all(Path(entry or ".").resolve() != tests_traen for entry in sys.path)
