"""``layer-order`` holds that a module under ``traen/`` imports only its own layer or one below it.

These plants show the guard catches each way up (a top-level import, a function-local one, a
package-from alias, a relative one; a schema reaching a store, a read reaching a write, a page
builder, the app host; a module placed apart from its package reaching back up; a package above a
module in it that runs imports), that it fails a package in no layer and a placement that has gone
stale, and that the downward directions pass.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture
from scripts.harness import paths as _paths

ROOT = Path(__file__).resolve().parents[3]


def _plant(scratch_tree: Path, relative: str, source: str) -> None:
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    path = scratch_tree / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


@pytest.mark.parametrize("relative, source, finding", [
    # a read reaching the plan's write path, a page builder, the sync
    ("traen/analytics/_probe_up.py", "from traen.coach.write import put_sessions\n",
     "traen/analytics/_probe_up.py (analytics) imports traen.coach.write (services)"),
    ("traen/analytics/_probe_up.py",
     "def f():\n    from traen.pages.dashboard import plan_page\n    return plan_page\n",
     "traen/analytics/_probe_up.py (analytics) imports traen.pages.dashboard.plan_page (pages)"),
    ("traen/analytics/_probe_up.py", "from ..sync import activity_flags\n",
     "traen/analytics/_probe_up.py (analytics) imports traen.sync.activity_flags (services)"),
    # a schema reaching the stores, through a deferred relative import (#386)
    ("traen/schemas/_probe_up.py", "def f():\n    from ..db import models\n    return models\n",
     "traen/schemas/_probe_up.py (schemas) imports traen.db.models (base)"),
    # the bottom reaching the analytics, a write, the app host
    ("traen/plan/_probe_up.py", "from traen import analytics\n",
     "traen/plan/_probe_up.py (base) imports traen.analytics (analytics)"),
    ("traen/_probe_leaf.py", "from traen.sync.service import SyncService\n",
     "traen/_probe_leaf.py (base) imports traen.sync.service (services)"),
    ("traen/db/_probe_up.py", "from traen.app.surface import write_author\n",
     "traen/db/_probe_up.py (base) imports traen.app.surface (host)"),
    ("traen/interactions/_probe_up.py", "from traen import app\n",
     "traen/interactions/_probe_up.py (base) imports traen.app (host)"),
    # a service reaching a page, the host
    ("traen/sync/_probe_up.py", "import traen.app.web_auth\n",
     "traen/sync/_probe_up.py (services) imports traen.app.web_auth (host)"),
    ("traen/llm/_probe_up.py", "def f():\n    from traen.app.mcp import toolspec\n    return toolspec\n",
     "traen/llm/_probe_up.py (services) imports traen.app.mcp.toolspec (host)"),
    ("traen/coach/_probe_up.py", "from traen.pages.build import build_page\n",
     "traen/coach/_probe_up.py (services) imports traen.pages.build (pages)"),
    # a page reaching the host, the host reaching the CLI
    ("traen/pages/_probe_up.py", "from traen.app import tools\n",
     "traen/pages/_probe_up.py (pages) imports traen.app.tools (host)"),
    ("traen/app/_probe_up.py", "from traen.commands import tool\n",
     "traen/app/_probe_up.py (host) imports traen.commands.tool (entry)"),
], ids=["analytics-write", "analytics-page-local", "analytics-sync-relative", "schema-store-local-relative",
        "base-analytics-alias",
        "leaf-service", "base-host", "base-host-alias", "service-host", "service-host-local", "service-page",
        "page-host", "host-entry"])
def test_an_upward_import_fails(scratch_tree, relative, source, finding):
    _plant(scratch_tree, relative, source)
    result = architecture.check_layer_order()
    assert not result.ok
    assert finding in result.detail, result.detail


@pytest.mark.parametrize("relative, source, finding", [
    # The plan's item read sits below the analytics, apart from the item write in ``traen.coach``.
    ("traen/plan/items_read.py", "from traen.coach.items import write",
     "traen/plan/items_read.py (base) imports traen.coach.items.write (services)"),
    # A leaf the schemas read sits below its neighbours under ``traen/``, so it imports none of them.
    ("traen/timezone.py", "from traen.db import context",
     "traen/timezone.py (schemas) imports traen.db.context (base)"),
], ids=["item-read", "schemas-leaf"])
def test_a_module_placed_apart_from_its_package_may_not_reach_back_up(scratch_tree, relative, source, finding):
    path = scratch_tree / relative
    path.write_text(path.read_text(encoding="utf-8") + f"\n{source}  # noqa: E402,F401\n", encoding="utf-8")
    result = architecture.check_layer_order()
    assert not result.ok
    assert finding in result.detail, result.detail


@pytest.mark.parametrize("package, init, relative, source, finding", [
    ("traen/llm/__init__.py", "from traen.llm import accounting  # noqa: F401\n",
     "traen/db/_probe_parent.py", "from traen.llm.models import resolve_structured\n",
     "traen/db/_probe_parent.py (base) imports traen.llm.models, which runs traen/llm/__init__.py (services)"),
    ("traen/sync/__init__.py", "from traen.sync.service import SyncService  # noqa: F401\n",
     "traen/transformers/_probe_parent.py", "def f():\n    from traen.sync.supersession import supersedes\n",
     "traen/transformers/_probe_parent.py (base) imports traen.sync.supersession, "
     "which runs traen/sync/__init__.py (services)"),
], ids=["llm-models", "sync-supersession-local"])
def test_a_package_above_its_module_may_not_run_imports(scratch_tree, package, init, relative, source, finding):
    """Importing ``a.b.c`` runs ``a/__init__.py`` and ``a/b/__init__.py`` first: a module placed below
    its package reaches whatever that ``__init__.py`` imports."""
    _plant(scratch_tree, relative, source)
    assert architecture.check_layer_order().ok, "an import-free package runs nothing, so it passes"
    (scratch_tree / package).write_text('"""A package."""\n\n' + init, encoding="utf-8")
    result = architecture.check_layer_order()
    assert not result.ok
    assert finding in result.detail, result.detail


def test_the_downward_directions_pass(scratch_tree):
    _plant(scratch_tree, "traen/commands/_probe_ok.py", "from traen.app.surface import write_author\n")
    _plant(scratch_tree, "traen/app/_probe_ok.py",
           "from traen.coach.write import put_sessions\nfrom traen.pages.build import build_page\n")
    _plant(scratch_tree, "traen/pages/_probe_ok.py", "from traen.coach.forecast_read import build_forecast\n")
    _plant(scratch_tree, "traen/coach/_probe_ok.py", "from traen.analytics import week\n")
    _plant(scratch_tree, "traen/analytics/_probe_ok.py",
           "from traen.plan.items_read import set_weeks\nfrom traen.interactions.session_report import report_view\n"
           "from traen.hr_quality import series\n")
    _plant(scratch_tree, "traen/_probe_leaf.py", "from traen.db.context import use_athlete\n")
    _plant(scratch_tree, "traen/schemas/_probe_ok.py",
           "from traen.plan.dates import iso_week_of\nfrom traen import enums\n")
    # a module placed below its package, whose __init__.py imports nothing
    _plant(scratch_tree, "traen/db/_probe_ok.py",
           "from traen.sync.supersession import supersedes\nfrom traen.llm.models import resolve_structured\n")
    result = architecture.check_layer_order()
    assert result.ok, result.detail


def test_a_package_in_no_layer_fails(scratch_tree):
    _plant(scratch_tree, "traen/_probe_pkg/__init__.py", "")
    result = architecture.check_layer_order()
    assert not result.ok
    assert "traen/_probe_pkg/__init__.py is in no layer: place its package in LAYERS (teach the check)" in result.detail


def test_a_stale_placement_fails(monkeypatch):
    bottom, *above = architecture.LAYERS
    monkeypatch.setattr(architecture, "LAYERS", ((bottom[0], (*bottom[1], "traen.interactions.gone")), *above))
    result = architecture.check_layer_order()
    assert not result.ok
    assert "LAYERS places traen.interactions.gone, which names no module: remove it" in result.detail


def test_a_prefix_in_two_layers_fails(monkeypatch):
    bottom, *above = architecture.LAYERS
    monkeypatch.setattr(architecture, "LAYERS", ((bottom[0], (*bottom[1], "traen.analytics")), *above))
    result = architecture.check_layer_order()
    assert not result.ok
    assert "LAYERS places traen.analytics twice" in result.detail
