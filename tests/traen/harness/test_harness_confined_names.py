"""The ``confined-names`` guard: each name a row of ``CONFINED`` confines fails when a planted module
outside the row's files reads it, and passes the same read in a file the row allows. The check takes
``root``, so every plant goes into a scratch tree under ``tmp_path`` and the served package is never
edited by a test."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness.architecture import CONFINED, Confined, check_confined_names

#: Every (row, name) pair: each name is a rule of its own row.
NAMED = [(rule, name) for rule in CONFINED for name in rule.names]


def _plant(root: Path, rel: str, source: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _read(rule: Confined, name: str) -> str:
    """An attribute read of ``name``, which every match counts, under the import a row may need."""
    head = f"from traen.db.interactions_models import {rule.only_with}\n" if rule.only_with else ""
    return head + f"def read(row):\n    return row.{name}\n"


def _home(rule: Confined) -> str:
    allowed = rule.allowed[0]
    return f"{allowed}planted.py" if allowed.endswith("/") else allowed


@pytest.mark.parametrize(("rule", "name"), NAMED, ids=[name for _, name in NAMED])
def test_a_read_outside_the_rows_files_fails_and_one_at_home_passes(tmp_path, rule, name):
    _plant(tmp_path, _home(rule), _read(rule, name))
    assert check_confined_names(tmp_path, (rule,)).ok
    stray = f"{rule.roots[0]}/zz/planted.py"
    _plant(tmp_path, stray, _read(rule, name))
    result = check_confined_names(tmp_path, (rule,))
    line = len(_read(rule, name).splitlines())
    assert not result.ok and f"{stray}:{line} names {name}" in result.detail, result.detail
    assert rule.fix in result.detail


TABLED = [rule for rule in CONFINED if rule.tables]


@pytest.mark.parametrize("rule", TABLED, ids=[rule.tables[0] for rule in TABLED])
def test_sql_naming_a_rows_table_fails_and_prose_passes(tmp_path, rule):
    table = rule.tables[0]
    _plant(tmp_path, "traen/zz/prose.py", f'"""The {table} rows stay."""\n# {table}\n')
    assert check_confined_names(tmp_path, (rule,)).ok
    _plant(tmp_path, "traen/zz/sql.py", f"def read(s, text):\n    return s.execute(text('SELECT * FROM {table}'))\n")
    result = check_confined_names(tmp_path, (rule,))
    assert not result.ok and f"traen/zz/sql.py:2 names the table {table}" in result.detail, result.detail


@pytest.mark.parametrize(("match", "fails", "passes"), [
    # A name, an attribute off a module, an import under an alias (K-1: the alias alone is left in the code).
    ("code", "def go(s):\n    return thing(s)\n", "def thing(s):\n    return 'thing'\n"),
    ("code", "import m\n\n\ndef go(s):\n    return m.thing(s)\n", '"""thing, in prose."""\n'),
    ("code", "from m import thing as t\n", "from m import other as thing_like\n"),
    # An attribute read alone: a local of the same name is not the row's field.
    ("attribute", "def go(q):\n    return q.thing\n", "def go(thing):\n    return thing\n"),
    # An attribute, a subscript key or a `get` key: the episode's dates in a stored item's content.
    ("key", "def go(c):\n    return c['thing']\n", "def go(thing):\n    return thing\n"),
    ("key", "def go(c):\n    return c.get('thing')\n", "def go(c):\n    return c.get('other', 'thing')\n"),
], ids=["name", "attribute-off-a-module", "alias", "attribute", "subscript-key", "get-key"])
def test_each_match_counts_what_it_says(tmp_path, match, fails, passes):
    rule = Confined("a thing read", ("thing",), match, ("traen/home.py",), "call home")
    _plant(tmp_path, "traen/zz/near_miss.py", passes)
    assert check_confined_names(tmp_path, (rule,)).ok
    _plant(tmp_path, "traen/zz/planted.py", fails)
    result = check_confined_names(tmp_path, (rule,))
    assert not result.ok and "traen/zz/planted.py:" in result.detail, result.detail


def test_a_row_bound_by_an_import_skips_a_module_without_it(tmp_path):
    """A FIT record's step cadence is no check-in's cadence: the row binds only where `Question` is."""
    rule = next(rule for rule in CONFINED if rule.only_with)
    _plant(tmp_path, "traen/transformers/fit.py", "def spm(rec):\n    return rec.cadence * 2\n")
    assert check_confined_names(tmp_path, (rule,)).ok


def test_a_row_scanning_scripts_holds_a_script_and_never_the_harness(tmp_path):
    rule = next(rule for rule in CONFINED if "scripts" in rule.roots)
    _plant(tmp_path, "scripts/harness/rows.py", f"ROW = '{rule.tables[0]}'\nX = m.{rule.names[0]}\n")
    assert check_confined_names(tmp_path, (rule,)).ok
    _plant(tmp_path, "scripts/prod/planted.py", f"from traen.db.coach_models import {rule.names[0]}\n")
    result = check_confined_names(tmp_path, (rule,))
    assert not result.ok and f"scripts/prod/planted.py:1 names {rule.names[0]}" in result.detail


def test_a_tool_entering_through_the_entry_passes_and_one_opening_its_own_session_fails(tmp_path):
    """The tools row binds ``traen/app/tools`` alone: a tool that names the primitives in prose and enters
    through the entry passes, as does a core module that opens its own session; a tool that opens one fails."""
    rule = next(rule for rule in CONFINED if "open_session" in rule.names)
    _plant(tmp_path, "traen/app/tools/reads.py", (
        '"""Each runs inside ``athlete_context``, in the session ``open_session`` opens."""\n'
        "from traen.app.tools.entry import tool_entry\n\n\n"
        "def read():\n    with tool_entry(memo='bounded') as session:\n        return session\n"))
    _plant(tmp_path, "traen/coach/read.py", (
        "from traen.db.session import open_session\n\n\n"
        "def read():\n    with open_session() as session:\n        return session\n"))
    assert check_confined_names(tmp_path, (rule,)).ok
    _plant(tmp_path, "traen/app/tools/reads.py", (
        "from traen.app.tools.entry import athlete_scope\nfrom traen.db.session import open_session\n\n\n"
        "def read():\n    with athlete_scope(), open_session() as session:\n        return session\n"))
    result = check_confined_names(tmp_path, (rule,))
    assert not result.ok and "traen/app/tools/reads.py:6 names open_session" in result.detail, result.detail
