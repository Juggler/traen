"""``page-cache-reads`` catches a page that reads a table the page cache treats as unread.

A stored page is served until a write to a table a page reads moves the athlete's data
version; a write to an unread table moves nothing. So a page that reads one (a comment on the
Session page, say) would be served stale. The guard walks the pages' import closure; these plants
show it fires on each way in: the ORM class, an attribute on its module, raw SQL, and two hops down
through a relative import, and that a docstring naming a table is prose.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture
from scripts.harness import paths as _paths

ROOT = Path(__file__).resolve().parents[3]


BUILD = "traen/pages/build.py"


def _plant(scratch_tree: Path, relative: str, source: str) -> None:
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    (scratch_tree / relative).write_text(source, encoding="utf-8")


def _import_into_build(scratch_tree: Path, line: str) -> None:
    path = scratch_tree / BUILD
    path.write_text(path.read_text(encoding="utf-8") + f"\n{line}\n", encoding="utf-8")


def test_the_real_pages_read_no_unread_table():
    result = architecture.check_page_cache_reads()
    assert result.ok, result.detail


@pytest.mark.parametrize("source, finding", [
    ("from traen.db.interactions_models import SessionComment\n", "names SessionComment (session_comments)"),
    ("import traen.db.interactions_models as m\n\ndef timers(s):\n    return s.query(m.SessionTimer).all()\n",
     "names SessionTimer (session_timers)"),
    ("from sqlalchemy import text\n\nQ = text('SELECT body FROM session_comments')\n",
     "runs SQL on session_comments"),
    ("def seen(s):\n    return s.execute(f\"select last_seen_at from users\")\n", "runs SQL on users"),
], ids=["class", "module-attribute", "raw-sql", "f-string-sql"])
def test_a_page_module_that_reads_an_unread_table_fails(scratch_tree, source, finding):
    _plant(scratch_tree, "traen/pages/_probe_comments.py", source)
    result = architecture.check_page_cache_reads()
    assert not result.ok
    assert f"traen/pages/_probe_comments.py {finding}" in result.detail


def test_a_read_two_hops_down_through_a_relative_import_fails(scratch_tree):
    _plant(scratch_tree, "traen/pages/dashboard/_probe_overlay.py",
           "from traen.db.notification_models import PushSubscription\n")
    _plant(scratch_tree, "traen/pages/dashboard/_probe_card.py", "from . import _probe_overlay\n")
    _import_into_build(scratch_tree, "from traen.pages.dashboard import _probe_card  # noqa: E402,F401")
    result = architecture.check_page_cache_reads()
    assert not result.ok
    assert "traen/pages/dashboard/_probe_overlay.py names PushSubscription (push_subscriptions)" in result.detail


def test_a_read_in_the_init_of_a_package_the_pages_import_from_fails(scratch_tree):
    """Importing ``traen.sync.x`` runs ``traen/sync/__init__.py``; the walk left the package inits out,
    11 of them for the pages' closure (round 2's survey, K-12)."""
    path = scratch_tree / "traen/sync/__init__.py"
    path.write_text(path.read_text(encoding="utf-8") + "\nfrom traen.db.interactions_models import SessionComment\n",
                    encoding="utf-8")
    result = architecture.check_page_cache_reads()
    assert not result.ok
    assert "traen/sync/__init__.py names SessionComment (session_comments)" in result.detail


def test_prose_and_the_caches_own_tables_pass(scratch_tree):
    _plant(scratch_tree, "traen/pages/_probe_prose.py",
           '"""Reads nothing FROM session_comments: the comments live in /api/state."""\n\nX = 1\n')
    assert architecture.check_page_cache_reads().ok
    _plant(scratch_tree, "traen/pages/_probe_prose.py",
           "from sqlalchemy import text\n\nQ = text('SELECT 1 FROM page_cache')\n")
    result = architecture.check_page_cache_reads()
    assert not result.ok and "traen/pages/_probe_prose.py runs SQL on page_cache" in result.detail
