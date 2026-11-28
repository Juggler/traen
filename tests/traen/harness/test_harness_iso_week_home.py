"""The ``iso-week-home`` guard must catch what it claims, in both directions.

Red on each shape of a planted copy of the ISO-week or Monday math, green on the same lines inside
the home (``traen/plan/dates.py``) and on a call of its helpers, green on the served tree, and an
allowlist entry that no longer matches fails. The check takes ``root`` (a directory standing for
the repository) and ``allowlist`` for exactly this: the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture

# Runs the guard over the real tree: same worker as the tests that plant offenders in it.
pytestmark = pytest.mark.xdist_group("source-tree")


def _tree(tmp_path: Path, **modules: str) -> Path:
    """A scratch repository with ``modules`` (``analytics/week.py`` -> source) under ``traen/``."""
    for rel, source in modules.items():
        path = tmp_path / "traen" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("line", [
    "iso = day.isocalendar()",
    "year, week, _ = day.isocalendar()",
    "monday = dt.date.fromisocalendar(2026, 42, 1)",
    "monday = day - dt.timedelta(days=day.weekday())",
    "sunday = day + timedelta(days=6 - day.weekday())",
    "name = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[day.weekday()]",
    "code = WEEKDAY_CODES[day.weekday()]",
    "label = f'{year}-W{week:02d}'",
])
def test_a_copy_outside_the_home_fails(tmp_path, line):
    root = _tree(tmp_path, **{"analytics/views.py": f"def build(day):\n    {line}\n"})
    result = architecture.check_iso_week_home(root=root, allowlist={})
    assert not result.ok
    assert "traen/analytics/views.py:2 in build" in result.detail


def test_the_home_and_its_callers_pass(tmp_path):
    root = _tree(tmp_path, **{
        "plan/dates.py": "def monday_of(day):\n    return day - dt.timedelta(days=day.weekday())\n",
        "analytics/views.py": (
            "from traen.plan.dates import WEEKDAY_CODES, iso_week_of, monday_of\n\n"
            "def build(day, dow):\n"
            "    later = WEEKDAY_CODES[day.weekday() + 1:]\n"
            "    first = day.weekday() == 0\n"
            "    label = f'week {iso_week_of(day)}'\n"
            "    return monday_of(day), WEEKDAY_CODES[dow], later, first, label\n"
        ),
    })
    result = architecture.check_iso_week_home(root=root, allowlist={})
    assert result.ok, result.detail


def test_an_allowlisted_copy_passes_and_a_stale_entry_fails(tmp_path):
    root = _tree(tmp_path, **{"analytics/views.py": "def build(day):\n    return day.isocalendar()\n"})
    entry = ("traen/analytics/views.py", "build", "day.isocalendar()")
    assert architecture.check_iso_week_home(root=root, allowlist={entry: "a reason"}).ok
    stale = ("traen/analytics/views.py", "build", "other.isocalendar()")
    result = architecture.check_iso_week_home(root=root, allowlist={entry: "a reason", stale: "gone"})
    assert not result.ok and "no longer occurs" in result.detail


def test_the_served_tree_passes():
    result = architecture.check_iso_week_home()
    assert result.ok, result.detail
