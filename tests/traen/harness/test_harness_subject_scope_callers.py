"""The ``subject-scope-callers`` guard must catch what it claims (package 1, PR E).

Green on the served tree, red on a scratch ``traen/`` tree holding a second caller of
``scope_transaction_to_subject``, by name, as an attribute or under an alias, or a call of it inside the
tenancy module itself. The check takes ``root`` so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture

_DEFINITION = "def scope_transaction_to_subject(session, subject):\n    return None\n"


def test_the_served_tree_scopes_by_subject_only_in_the_recorder():
    result = architecture.check_subject_scope_callers()
    assert result.ok, result.detail


def _scratch(tmp_path: Path) -> Path:
    root = tmp_path / "traen"
    (root / "db").mkdir(parents=True)
    (root / "app" / "mcp").mkdir(parents=True)
    (root / "db" / "tenancy.py").write_text(_DEFINITION, encoding="utf-8")
    (root / "app" / "mcp" / "calls.py").write_text(
        "from traen.db.tenancy import scope_transaction_to_subject\n"
        "def record(s, subject):\n    scope_transaction_to_subject(s, subject)\n",
        encoding="utf-8",
    )
    return root


def test_the_definition_and_the_recorder_are_allowed(tmp_path):
    assert architecture.check_subject_scope_callers(root=_scratch(tmp_path)).ok


@pytest.mark.parametrize("source", [
    "from traen.db.tenancy import scope_transaction_to_subject\n"
    "def write(s):\n    scope_transaction_to_subject(s, 'x')\n",
    "import traen.db.tenancy as t\ndef write(s):\n    t.scope_transaction_to_subject(s, 'x')\n",
    # under an alias, which leaves only the alias in the code (K-1)
    "from traen.db.tenancy import scope_transaction_to_subject as scope\ndef write(s):\n    scope(s, 'x')\n",
])
def test_a_second_caller_fails_the_build(tmp_path, source):
    root = _scratch(tmp_path)
    (root / "coach").mkdir()
    (root / "coach" / "notes.py").write_text(source, encoding="utf-8")
    result = architecture.check_subject_scope_callers(root=root)
    assert not result.ok
    assert "traen/coach/notes.py names scope_transaction_to_subject" in result.detail
    assert "athlete_context" in result.detail


def test_a_call_inside_the_tenancy_module_fails_too(tmp_path):
    root = _scratch(tmp_path)
    (root / "db" / "tenancy.py").write_text(
        _DEFINITION + "def provision(s):\n    scope_transaction_to_subject(s, 'x')\n", encoding="utf-8")
    result = architecture.check_subject_scope_callers(root=root)
    assert not result.ok and "traen/db/tenancy.py calls scope_transaction_to_subject" in result.detail
