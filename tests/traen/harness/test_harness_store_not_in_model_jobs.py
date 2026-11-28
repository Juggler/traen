"""``store-not-in-model-jobs`` catches a model job that reaches the plan store.

The model jobs (``traen/llm/**``, the swim-report job, the shoe-pick job) send athlete data to a model;
the plan store's items must never be part of it. The guard walks the jobs' import closure; these
plants show it fires on each way in (the store's package, an ORM class by name or as a module
attribute, the models module, raw SQL on a fenced table or a counts view, two hops down through a
relative import), that a docstring naming a table is prose, and that a missing entry and a broken
walk fail rather than pass.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture
from scripts.harness import paths as _paths

ROOT = Path(__file__).resolve().parents[3]


JOB = "traen/shoes/pick_job.py"


def _plant(scratch_tree: Path, relative: str, source: str) -> None:
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    (scratch_tree / relative).write_text(source, encoding="utf-8")


def test_the_real_model_jobs_reach_no_plan_store():
    result = architecture.check_store_not_in_model_jobs()
    assert result.ok, result.detail


@pytest.mark.parametrize("source, finding", [
    ("from traen.plan.items_read import StoredItems\n", "imports traen.plan.items_read"),
    ("import traen.coach.items\n", "imports traen.coach.items"),
    ("from traen.db.plan_item_models import PlanItem\n", "names PlanItem"),
    ("import traen.db.plan_item_models as m\n\ndef revs(s):\n    return s.query(m.PlanItemRevision).all()\n",
     "names PlanItemRevision"),
    ("import traen.db.plan_item_models\n", "imports traen.db.plan_item_models"),
    ("from sqlalchemy import text\n\nQ = text('SELECT content FROM plan_items')\n", "runs SQL on plan_items"),
    ("def n(s):\n    return s.execute(f\"select * from plan_item_counts\")\n", "runs SQL on plan_item_counts"),
], ids=["package", "package-root", "class", "module-attribute", "models-module", "raw-sql", "view-sql"])
def test_a_model_job_that_reaches_the_store_fails(scratch_tree, source, finding):
    _plant(scratch_tree, "traen/llm/_probe_items.py", source)
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok
    assert f"traen/llm/_probe_items.py {finding}" in result.detail


def test_a_reach_two_hops_down_through_a_relative_import_fails(scratch_tree):
    _plant(scratch_tree, "traen/shoes/_probe_notes.py", "from traen.coach.items import write\n")
    _plant(scratch_tree, "traen/shoes/_probe_hop.py", "from . import _probe_notes\n")
    path = scratch_tree / JOB
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.shoes import _probe_hop  # noqa: E402,F401\n",
                    encoding="utf-8")
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok
    assert "traen/shoes/_probe_notes.py imports traen.coach.items" in result.detail


def test_prose_naming_a_table_passes(scratch_tree):
    _plant(scratch_tree, "traen/llm/_probe_prose.py",
           '"""Reads nothing FROM plan_items: a job gets its own tables only."""\n\nX = 1\n')
    assert architecture.check_store_not_in_model_jobs().ok


def test_a_missing_entry_fails(scratch_tree):
    (scratch_tree / JOB).unlink()
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok and "teach the check" in result.detail


def test_a_walk_without_the_accounting_module_is_broken(scratch_tree, monkeypatch):
    monkeypatch.setattr(architecture, "MODEL_JOB_SANITY_MODULE", "traen/llm/_not_there.py")
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok and "a broken walk" in result.detail


def test_a_reach_through_a_package_init_fails(scratch_tree):
    """Importing a module of a package runs the package's ``__init__.py``: the walk visits it."""
    path = scratch_tree / "traen/interactions/__init__.py"
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.plan import items_read  # noqa: E402,F401\n",
                    encoding="utf-8")
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok
    assert "traen/interactions/__init__.py imports traen.plan.items_read" in result.detail


def test_a_bare_table_name_fails(scratch_tree):
    _plant(scratch_tree, "traen/llm/_probe_table.py",
           "from sqlalchemy import Table, MetaData\n\nT = Table('plan_item_revisions', MetaData())\n")
    result = architecture.check_store_not_in_model_jobs()
    assert not result.ok
    assert "traen/llm/_probe_table.py names the table plan_item_revisions" in result.detail
