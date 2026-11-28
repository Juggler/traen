"""``page-cache-not-in-model-jobs`` catches a model job that reads a stored page.

A stored page (the Plan page, Today, the Calendar, the Profile) holds a copy of the plan store's text
in ``page_cache.payload``: a route around ``store-not-in-model-jobs``. These plants show the guard
fires on each way in (the pages' package, the cache's ORM classes by name or as a module attribute,
their models module, raw SQL on the cache's tables, a bare table name, two hops down), that a
docstring naming a table is prose, that ``traen/db/session.py``'s import of the models (its
``register_models``) is allowed, and that a missing entry and a broken walk fail rather than pass.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture, common
from scripts.harness import paths as _paths

ROOT = Path(__file__).resolve().parents[3]


JOB = "traen/shoes/pick_job.py"


def _plant(scratch_tree: Path, relative: str, source: str) -> None:
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    (scratch_tree / relative).write_text(source, encoding="utf-8")


def test_the_real_model_jobs_read_no_stored_page():
    result = architecture.check_page_cache_not_in_model_jobs()
    assert result.ok, result.detail


def test_the_real_closure_holds_the_models_module_through_the_session_only():
    """The walk is not vacuous: the jobs' closure reaches the cache's models module, through
    ``register_models``, which the guard allows."""
    seen = common._import_edges(
        [p for entry in architecture.MODEL_JOB_ENTRIES for p in sorted(_paths.ROOT.glob(entry))])[1]
    assert architecture.PAGE_CACHE_MODELS in seen and "traen/db/session.py" in seen


@pytest.mark.parametrize("source, finding", [
    ("from traen.pages.cache import serve_page\n", "imports traen.pages.cache"),
    ("import traen.pages\n", "imports traen.pages"),
    ("from traen.db.page_cache_models import PageCacheEntry\n", "names PageCacheEntry"),
    ("import traen.db.page_cache_models as m\n\ndef page(s):\n    return s.query(m.PageCacheEntry).all()\n",
     "names PageCacheEntry"),
    ("import traen.db.page_cache_models\n", "imports traen.db.page_cache_models"),
    ("from sqlalchemy import text\n\nQ = text('SELECT payload FROM page_cache')\n", "runs SQL on page_cache"),
    ("def n(s):\n    return s.execute(f\"select * from athlete_data_versions\")\n",
     "runs SQL on athlete_data_versions"),
    ("from sqlalchemy import Table, MetaData\n\nT = Table('page_cache', MetaData())\n", "names the table page_cache"),
], ids=["package", "package-root", "class", "module-attribute", "models-module", "raw-sql", "version-sql",
        "table-name"])
def test_a_model_job_that_reads_a_stored_page_fails(scratch_tree, source, finding):
    _plant(scratch_tree, "traen/llm/_probe_pages.py", source)
    result = architecture.check_page_cache_not_in_model_jobs()
    assert not result.ok
    assert f"traen/llm/_probe_pages.py {finding}" in result.detail


def test_a_reach_two_hops_down_through_a_relative_import_fails(scratch_tree):
    _plant(scratch_tree, "traen/shoes/_probe_page.py", "from traen.pages import build\n")
    _plant(scratch_tree, "traen/shoes/_probe_hop.py", "from . import _probe_page\n")
    path = scratch_tree / JOB
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.shoes import _probe_hop  # noqa: E402,F401\n",
                    encoding="utf-8")
    result = architecture.check_page_cache_not_in_model_jobs()
    assert not result.ok
    assert "traen/shoes/_probe_page.py imports traen.pages.build" in result.detail


def test_prose_naming_a_table_passes(scratch_tree):
    _plant(scratch_tree, "traen/llm/_probe_prose.py",
           '"""Reads nothing FROM page_cache: a job gets its own tables only."""\n\nX = 1\n')
    assert architecture.check_page_cache_not_in_model_jobs().ok


def test_a_missing_entry_fails(scratch_tree):
    (scratch_tree / JOB).unlink()
    result = architecture.check_page_cache_not_in_model_jobs()
    assert not result.ok and "teach the check" in result.detail


def test_a_walk_without_the_accounting_module_is_broken(scratch_tree, monkeypatch):
    monkeypatch.setattr(architecture, "MODEL_JOB_SANITY_MODULE", "traen/llm/_not_there.py")
    result = architecture.check_page_cache_not_in_model_jobs()
    assert not result.ok and "a broken walk" in result.detail
