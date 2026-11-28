"""The ``season-row-dormant`` harness check: nothing but its ORM, ``register_models`` and the
carry-over names the old season row (plan-store package 5).

Each case plants a module under ``tmp_path`` (the harness's ``ROOT`` pointed there) and checks the
offender is named by file and line; a docstring or comment that names the row passes. The shipped
tree is checked too.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import domain_rules
from scripts.harness import paths as harness_paths


@pytest.fixture
def tree(tmp_path, monkeypatch):
    monkeypatch.setattr(harness_paths, "ROOT", tmp_path)
    for rel in ("traen/db/coach_models.py", "traen/coach/items/carry_over.py", "traen/db/session.py"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("class PlanMacro:\n    __tablename__ = 'plan_macro'\n", encoding="utf-8")
    (tmp_path / "traen/plan").mkdir()
    (tmp_path / "traen/plan/items_read.py").write_text("def facts(s):\n    return []\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    return tmp_path


def _check(root: Path, rel: str | None = None, source: str = "") -> domain_rules.CheckResult:
    if rel is not None:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return domain_rules.check_season_row_dormant((root / "traen", root / "scripts"))


def test_the_shipped_tree_leaves_the_season_row_dormant():
    result = domain_rules.check_season_row_dormant()
    assert result.ok, result.detail


def test_the_allowed_modules_pass(tree):
    result = _check(tree)
    assert result.ok, result.detail


@pytest.mark.parametrize(("source", "said"), [
    ("from traen.db.coach_models import PlanMacro\n", "imports PlanMacro"),
    ("from traen.db.coach_models import PlanMacro as Row\n", "imports PlanMacro"),
    ("from traen.db import coach_models\n\ndef f(s):\n    return s.get(coach_models.PlanMacro, 1)\n",
     "reads .PlanMacro"),
    ("def f(s):\n    return s.execute(text('SELECT * FROM plan_macro'))\n", "names the table plan_macro"),
])
def test_a_read_of_the_row_fails_and_names_its_line(tree, source, said):
    result = _check(tree, "traen/pages/dashboard/wp5_planted.py", source)
    assert not result.ok and "traen/pages/dashboard/wp5_planted.py:" in result.detail and said in result.detail


def test_a_script_is_held_to_it_too(tree):
    result = _check(tree, "scripts/prod/wp5_planted.py", "from traen.db.coach_models import PlanMacro\n")
    assert not result.ok and "scripts/prod/wp5_planted.py:1" in result.detail


def test_prose_may_name_the_row(tree):
    source = '"""The season row (plan_macro, PlanMacro) is dormant."""\n# plan_macro stays as the record\n'
    result = _check(tree, "traen/plan/wp5_prose.py", source)
    assert result.ok, result.detail


def test_an_empty_walk_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(harness_paths, "ROOT", tmp_path)
    result = domain_rules.check_season_row_dormant((tmp_path / "traen",))
    assert not result.ok and "no module scanned" in result.detail
