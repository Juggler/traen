"""``model-jobs-fenced`` catches a model job that reaches the plan store or a stored page.

The model jobs (``traen/llm/**``, the swim-report job, the shoe-pick job) send athlete data to a model;
the plan store's items, and the stored pages that copy their text, must never be part of it. The guard
walks the jobs' import closure, so these plants go into the ``scratch_tree`` copy: one per way in, a
docstring that names a table, the session's import of the models, and a walk that cannot be trusted.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture, common
from scripts.harness import paths as _paths

JOB = "traen/shoes/pick_job.py"


def _plant(root: Path, relative: str, source: str) -> None:
    (root / relative).write_text(source, encoding="utf-8")


@pytest.mark.parametrize("source, finding", [
    ("from traen.plan.items_read import StoredItems\n", "imports traen.plan.items_read"),
    ("from traen.pages.cache import serve_page\n", "imports traen.pages.cache"),
    ("from traen.db.plan_item_models import PlanItem\n", "names PlanItem"),
    ("import traen.db.page_cache_models as m\n\ndef page(s):\n    return s.query(m.PageCacheEntry).all()\n",
     "names PageCacheEntry"),
    ("import traen.db.plan_item_models\n", "imports traen.db.plan_item_models"),
    ("from sqlalchemy import text\n\nQ = text('SELECT content FROM plan_items')\n", "runs SQL on plan_items"),
    ("def n(s):\n    return s.execute(f\"select * from plan_item_counts\")\n", "runs SQL on plan_item_counts"),
    ("from sqlalchemy import Table, MetaData\n\nT = Table('page_cache', MetaData())\n", "names the table page_cache"),
], ids=["store-package", "pages-package", "class", "module-attribute", "models-module", "sql", "counts-view-sql",
        "table-name"])
def test_a_model_job_that_reaches_a_fence_fails(scratch_tree, source, finding):
    _plant(scratch_tree, "traen/llm/_probe.py", source)
    result = architecture.check_model_jobs_fenced()
    assert not result.ok and f"traen/llm/_probe.py {finding}" in result.detail, result.detail


def test_a_reach_two_hops_down_through_a_relative_import_fails(scratch_tree):
    _plant(scratch_tree, "traen/shoes/_probe_notes.py", "from traen.coach.items import write\n")
    _plant(scratch_tree, "traen/shoes/_probe_hop.py", "from . import _probe_notes\n")
    path = scratch_tree / JOB
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.shoes import _probe_hop  # noqa: E402,F401\n",
                    encoding="utf-8")
    result = architecture.check_model_jobs_fenced()
    assert not result.ok and "traen/shoes/_probe_notes.py imports traen.coach.items" in result.detail


def test_a_reach_through_a_package_init_fails(scratch_tree):
    """Importing a module of a package runs the package's ``__init__.py``: the walk visits it."""
    path = scratch_tree / "traen/interactions/__init__.py"
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.plan import items_read  # noqa: E402,F401\n",
                    encoding="utf-8")
    result = architecture.check_model_jobs_fenced()
    assert not result.ok and "traen/interactions/__init__.py imports traen.plan.items_read" in result.detail


def test_prose_naming_a_table_and_the_sessions_import_of_the_models_pass(scratch_tree):
    """The walk reaches the cache's models module, through ``register_models``, which the guard allows."""
    seen = common._import_edges(
        [p for entry in architecture.MODEL_JOB_ENTRIES for p in sorted(_paths.ROOT.glob(entry))])[1]
    assert "traen/db/page_cache_models.py" in seen and architecture.MODEL_JOB_MODELS_IMPORTER in seen
    _plant(scratch_tree, "traen/llm/_probe_prose.py",
           '"""Reads nothing FROM plan_items or page_cache: a job gets its own tables only."""\n\nX = 1\n')
    assert architecture.check_model_jobs_fenced().ok


def test_a_missing_entry_and_a_broken_walk_fail(scratch_tree, monkeypatch):
    monkeypatch.setattr(architecture, "MODEL_JOB_SANITY_MODULE", "traen/llm/_not_there.py")
    result = architecture.check_model_jobs_fenced()
    assert not result.ok and "a broken walk" in result.detail
    (scratch_tree / JOB).unlink()
    result = architecture.check_model_jobs_fenced()
    assert not result.ok and "teach the check" in result.detail
