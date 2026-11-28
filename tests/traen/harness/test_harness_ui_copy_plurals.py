"""The ``ui-copy-plurals`` harness check: a count in UI copy agrees with its noun.

The copy builders an athlete reads on a screen may not hedge a count with a bracketed
plural ("record(s)") inside an f-string; ``plan_view.fmt_count`` writes "1 record" and
"2 records" instead.
"""

from __future__ import annotations

from pathlib import Path

from scripts.harness import web_ui

ROOT = Path(__file__).resolve().parents[3]

#: A builder list with every shape the check reads: a package, a whole module, and a shared
#: module read only inside its screen-row functions. The shipped list is the dashboard
#: package alone since the owner's System card went; the other shapes stay tested here.
BUILDERS = {
    "traen/pages/dashboard/": None,
    "traen/app/screen_copy.py": None,
    "traen/analytics/shared.py": ("screen_rows", "summary_rows"),
}

CLEAN = {
    "traen/pages/dashboard/views.py": "def takeaway(n):\n    return f'{n} on file.'\n",
    "traen/app/screen_copy.py": "def line(n):\n    return f'{n} deferred'\n",
    "traen/analytics/shared.py": (
        "def screen_rows(n):\n    return f'{n} unanswered'\n\n\ndef summary_rows(n):\n    return f'{n} unread'\n"
    ),
}


def _tree(tmp_path: Path, **planted: str) -> Path:
    """A copy-builder tree under ``tmp_path``: the clean modules, with ``planted``
    (path with ``__`` for ``/``) written over them."""
    sources = CLEAN | {path.replace("__", "/") + ".py": text for path, text in planted.items()}
    for rel, text in sources.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


def test_the_shipped_copy_builders_pass():
    result = web_ui.check_ui_copy_plurals()
    assert result.ok, result.detail


def test_a_clean_tree_passes(tmp_path):
    root = _tree(tmp_path)
    for builders in (None, BUILDERS):  # the shipped list, and every shape
        result = web_ui.check_ui_copy_plurals(root, builders)
        assert result.ok, result.detail


def test_a_bracketed_plural_in_a_dashboard_f_string_fails(tmp_path):
    root = _tree(tmp_path, traen__pages__dashboard__tables="def t(rows):\n"
                                                          "    return f'{len(rows)} record(s) on file.'\n")
    result = web_ui.check_ui_copy_plurals(root)  # the shipped list reads the dashboard package
    assert not result.ok
    assert "traen/pages/dashboard/tables.py:2" in result.detail and "record(s)" in result.detail
    assert "fmt_count" in result.detail


def test_every_bracketed_ending_fails(tmp_path):
    root = _tree(tmp_path, traen__app__screen_copy="def line(a, b, c):\n"
                                                   "    return f'{a} match(es), {b} activity(ies), {c} athlete(s)'\n")
    result = web_ui.check_ui_copy_plurals(root, BUILDERS)
    assert not result.ok and "traen/app/screen_copy.py:2" in result.detail


def test_only_the_screen_functions_of_a_shared_module_are_read(tmp_path):
    """A shared module also writes an eval CLI's notes, which are not on a screen."""
    eval_note = "\n\ndef check(n):\n    return f'{n} consumed signal(s)'\n"
    root = _tree(tmp_path, traen__analytics__shared=CLEAN["traen/analytics/shared.py"] + eval_note)
    assert web_ui.check_ui_copy_plurals(root, BUILDERS).ok

    screen_row = (
        "def screen_rows(n):\n    return f'{n} card(s) unanswered'\n\n\ndef summary_rows(n):\n    return ''\n"
    )
    root = _tree(tmp_path, traen__analytics__shared=screen_row)
    result = web_ui.check_ui_copy_plurals(root, BUILDERS)
    assert not result.ok and "traen/analytics/shared.py:2" in result.detail


def test_docstrings_comments_and_plain_strings_may_name_the_defect(tmp_path):
    source = (
        'def takeaway(n):\n'
        '    """Never "record(s)": the count agrees with its noun."""\n'
        '    # not "session(s)" either\n'
        '    label = "record(s)"\n'
        "    return f'{n} records'\n"
    )
    result = web_ui.check_ui_copy_plurals(_tree(tmp_path, traen__pages__dashboard__views=source), BUILDERS)
    assert result.ok, result.detail


def test_a_screen_function_that_moved_fails(tmp_path):
    """A renamed row builder must not leave the check reading nothing."""
    root = _tree(tmp_path, traen__analytics__shared="def screen_rows(n):\n    return f'{n} unread'\n")
    result = web_ui.check_ui_copy_plurals(root, BUILDERS)
    assert not result.ok and "summary_rows" in result.detail


def test_a_copy_builder_that_moved_fails(tmp_path):
    root = _tree(tmp_path)
    (root / "traen" / "app" / "screen_copy.py").unlink()
    result = web_ui.check_ui_copy_plurals(root, BUILDERS)
    assert not result.ok and "traen/app/screen_copy.py" in result.detail


def test_the_shipped_package_that_moved_fails(tmp_path):
    """The shipped list is one package: an empty or moved one must not pass as clean."""
    root = _tree(tmp_path)
    (root / "traen" / "pages" / "dashboard" / "views.py").unlink()
    result = web_ui.check_ui_copy_plurals(root)
    assert not result.ok and "traen/pages/dashboard/" in result.detail
