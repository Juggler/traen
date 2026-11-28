"""The ``rpe-resolution`` guard must catch what it claims (bug hunt WP3, BH-09).

Green on the served tree, red on a planted direct read — a scratch ``traen/`` tree holding
a published read that takes the rating off a column. The check takes ``root`` for exactly
this: the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_tree_reads_the_rating_only_through_the_resolver():
    result = architecture.check_rpe_resolution()
    assert result.ok, result.detail


def _scratch(tmp_path: Path) -> Path:
    """The legitimate shapes, each in the place the served tree holds it."""
    root = tmp_path / "traen"
    for package in (
        "analytics/threshold_state", "pages/dashboard", "analytics/overview", "app/tools", "commands", "sync",
        "coach",
    ):
        (root / package).mkdir(parents=True, exist_ok=True)
    files = {
        # the resolver itself
        "analytics/efficiency.py": (
            "def resolve_effort(a, report=None):\n"
            "    return a.rpe if a.data_tier == 'manual' else a.workout_rpe / 10\n"
        ),
        # the dashboard headline, allowlisted; the threshold review evidence, through the resolver
        "pages/dashboard/activity_detail.py": "def head(a):\n    return {'workout_rpe': a.workout_rpe}\n",
        "analytics/threshold_state/lthr_review.py": (
            "def f(activity, evidence, stored):\n"
            "    effort = resolve_effort(activity, stored)\n"
            "    evidence.resolved_rpe, evidence.feel = effort.rpe, effort.feel\n"
        ),
        # a list row's own resolved figure, a plan step's target, a model reading itself
        "app/tools/reads.py": "def cell(row):\n    return row.rpe\n",
        "analytics/plan_view.py": (
            "class Step:\n    def view(self):\n        return self.rpe\n"
            "def target(ws, expectation):\n    return ws.rpe, expectation.rpe\n"
        ),
        # columns loaded for the resolver; a write; the sync writing the column
        "analytics/overview/collect.py": (
            "COLUMNS = (ActivityResult.rpe, ActivityResult.workout_rpe)\n"
            "def load(q):\n    return q.options(load_only(ActivityResult.rpe, ActivityResult.workout_rpe))\n"
        ),
        "analytics/evidence.py": "def put(evidence):\n    evidence.workout_rpe = 70\n",
        "sync/service.py": "def carry(activity, payload):\n    activity.rpe = payload.get('rpe') or activity.rpe\n",
        # a query that selects rows, not a rating; the detail's copy of the rich columns by
        # a computed name, which leaves the raw encodings out; the CLI printing the resolver's
        "analytics/activity_view.py": (
            "def page(session, limit):\n"
            "    return session.execute(select(ActivityResult, RawActivity.provider_activity_id).limit(limit))\n"
            "def rich(a):\n    return {name: getattr(a, name) for name in RICH_FIELDS if name not in RAW}\n"
        ),
        "commands/activity.py": (
            "def show(a, report):\n    effort = resolve_effort(a, report)\n    return f'{effort.rpe:g}/10'\n"
        ),
    }
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_the_resolver_its_allowlist_and_every_lookalike_pass(tmp_path):
    result = architecture.check_rpe_resolution(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, text, read", [
    # the owner's bug, BH-09: the list row read the column no device row fills
    ("analytics/activity_view.py", "def _row_dict(a):\n    return {'rpe': a.rpe}\n", "a.rpe"),
    # the watch's x10 copy read and rescaled by hand, on any receiver
    ("app/tools/reads.py", "def detail(row):\n    return row.workout_rpe / 10\n", "row.workout_rpe"),
    # a row named otherwise but typed by its annotation
    ("analytics/week.py",
     "def view(session_row: 'ActivityResult | None'):\n    return session_row.rpe\n", "session_row.rpe"),
    # a row reached through another object
    ("analytics/execution.py", "def words(entry):\n    return entry.activity.rpe\n", "entry.activity.rpe"),
    # the same reads spelled by string
    ("analytics/dose.py", "def rated(activity):\n    return getattr(activity, 'rpe', None)\n",
     "getattr(activity, 'rpe', None)"),
    ("app/tools/reads.py", "def detail(row):\n    return getattr(row, 'workout_rpe') / 10\n",
     "getattr(row, 'workout_rpe')"),
    # the watch's column selected in a query, aggregated or not
    ("app/tools/stats.py",
     "def top(session):\n    return session.execute(select(func.max(ActivityResult.workout_rpe)))\n",
     "ActivityResult.workout_rpe"),
    ("analytics/rated.py", "def rows(session):\n    return session.execute(select(ActivityResult.rpe).where(x))\n",
     "ActivityResult.rpe"),
    # the CLI printing the watch's raw encodings (the `traen activity` text detail, until the WP3 review)
    ("commands/activity.py", "def show(a):\n    return f'{a.feel}/{a.workout_rpe}'\n", "a.workout_rpe"),
    # test_review's evidence publishing the watch's x10 copy and a row's own rating (BH-42, until WP7)
    ("analytics/threshold_state/lthr_review.py",
     "def f(activity, evidence):\n    evidence.workout_rpe = activity.workout_rpe\n", "activity.workout_rpe"),
    ("analytics/threshold_state/output_review.py",
     "def f(activity, evidence):\n    evidence.rpe = activity.rpe\n", "activity.rpe"),
    ("analytics/threshold_state/css_review.py",
     "def f(activity):\n    return dict(workout_rpe=activity.workout_rpe)\n", "activity.workout_rpe"),
    # the plan_audit and training_forecast entries, above the analytics since code-quality piece 13
    ("coach/forecast_read.py",
     "def build_forecast(activities):\n    return [a.workout_rpe for a in activities]\n", "a.workout_rpe"),
    ("coach/audit_read.py",
     "def build_dated_audit(activity):\n    return getattr(activity, 'rpe', None)\n",
     "getattr(activity, 'rpe', None)"),
])
def test_a_published_read_taking_the_rating_off_a_column_fails_the_build(tmp_path, rel, text, read):
    root = _scratch(tmp_path)
    (root / rel).write_text(text, encoding="utf-8")
    result = architecture.check_rpe_resolution(root=root)
    assert not result.ok
    assert f"traen/{rel}:2: reads {read}" in result.detail
    assert "resolve_effort" in result.detail


def test_an_allowlisted_module_is_exempt_only_by_its_exact_path(tmp_path):
    root = _scratch(tmp_path)
    (root / "pages" / "dashboard" / "activity_detail_extra.py").write_text(
        "def f(activity):\n    return activity.workout_rpe\n", encoding="utf-8"
    )
    result = architecture.check_rpe_resolution(root=root)
    assert not result.ok and "activity_detail_extra.py:2: reads activity.workout_rpe" in result.detail


@pytest.mark.parametrize("package", architecture.RPE_RESOLUTION_PACKAGES)
def test_a_scanned_package_that_is_gone_fails(tmp_path, package):
    """A package renamed or moved would leave the guard silently: its absence is a finding."""
    root = _scratch(tmp_path)
    for path in sorted((root / package).rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    (root / package).rmdir()
    result = architecture.check_rpe_resolution(root=root)
    assert not result.ok and f"traen/{package} is gone" in result.detail, result.detail
