"""The guards' shared reader (`common.parsed`, `common.walked`): one parse per path and text.

The cache is keyed on a file's path and text because the `scratch_tree` fixture restores a planted
file with its original mtime, and two plants of one size can share one: a key on the mtime would
hand a guard the tree of text that is no longer there. These tests plant exactly that, keep two
files of equal text apart, and hold the bound and the walk to what `ast` itself gives.
"""

from __future__ import annotations

import ast
import os

import pytest

from scripts.harness import common, domain_rules, paths


@pytest.fixture(autouse=True)
def _own_cache(monkeypatch):
    """A cache of this test's own, so the module's shared one is neither read nor filled."""
    monkeypatch.setattr(common, "_TREES", {})
    monkeypatch.setattr(common, "_NODES", {})
    monkeypatch.setattr(common, "_tree_chars", 0)


def test_a_file_is_parsed_once_and_two_files_of_equal_text_twice(tmp_path):
    """A guard may tell files apart by their nodes (`life-stage-boundary` sanctions node ids of
    named files), so a copy of a module must not share the original's tree."""
    real, copy = tmp_path / "real.py", tmp_path / "copy.py"
    for path in (real, copy):
        path.write_text("ROW = 1\n", encoding="utf-8")
    assert common.parsed(real) is common.parsed(real)
    assert common.parsed(real, "ROW = 1\n") is common.parsed(real)
    assert common.parsed(copy) is not common.parsed(real)


def test_a_scratch_copy_shares_the_tree_of_the_file_it_copies(monkeypatch, tmp_path):
    """Under `paths.ROOT` a file is named by its relative path, so the copy `scratch_tree` points the
    harness at parses nothing the real tree already did; outside it, by its absolute path."""
    real, copy = tmp_path / "real", tmp_path / "copy"
    for root in (real, copy):
        (root / "traen").mkdir(parents=True)
        (root / "traen" / "x.py").write_text("ROW = 1\n", encoding="utf-8")
    monkeypatch.setattr(paths, "ROOT", real)
    first = common.parsed(real / "traen" / "x.py")
    monkeypatch.setattr(paths, "ROOT", copy)
    assert common.parsed(copy / "traen" / "x.py") is first
    assert common.parsed(real / "traen" / "x.py") is not first  # outside this root: its own file


def test_a_plant_of_the_same_size_under_the_old_mtime_is_parsed_again(tmp_path):
    path = tmp_path / "module.py"
    path.write_text("ROW = 1\n", encoding="utf-8")
    stamp = path.stat().st_mtime_ns
    before = common.parsed(path)

    path.write_text("COL = 2\n", encoding="utf-8")  # same size, then the old mtime back
    os.utime(path, ns=(stamp, stamp))
    planted = common.parsed(path)
    assert [node.targets[0].id for node in planted.body] == ["COL"]

    path.write_text("ROW = 1\n", encoding="utf-8")  # put back, as `scratch_tree` does
    os.utime(path, ns=(stamp, stamp))
    assert common.parsed(path) is before


def test_the_cache_keeps_no_more_text_than_its_bound(monkeypatch, tmp_path):
    monkeypatch.setattr(common, "PARSE_CACHE_CHARS", 20)
    small, large = tmp_path / "small.py", tmp_path / "large.py"
    small.write_text("A = 1\n", encoding="utf-8")
    large.write_text("BEYOND_THE_BOUND = 1\n", encoding="utf-8")

    assert common.parsed(small) is common.parsed(small)
    first = common.parsed(large)
    assert first is not common.parsed(large)  # parsed, never kept
    assert ast.dump(first) == ast.dump(ast.parse(large.read_text(encoding="utf-8")))
    assert common._tree_chars == len("A = 1\n") <= common.PARSE_CACHE_CHARS
    assert list(common._TREES) == [(str(small), "A = 1\n")]


def test_a_syntax_error_raises_naming_the_file(tmp_path):
    path = tmp_path / "broken.py"
    path.write_text("def (:\n", encoding="utf-8")
    with pytest.raises(SyntaxError) as raised:
        common.parsed(path)
    assert raised.value.filename == str(path)
    assert common._TREES == {}


def test_walked_is_ast_walk_listed_once_for_a_kept_tree(tmp_path):
    path = tmp_path / "module.py"
    path.write_text("def f(a):\n    return a.b + g(1)\n", encoding="utf-8")
    tree = common.parsed(path)

    nodes = common.walked(tree)
    assert nodes is common.walked(tree)
    assert [type(n) for n in nodes] == [type(n) for n in ast.walk(tree)]
    assert all(a is b for a, b in zip(nodes, ast.walk(tree), strict=True))

    function = tree.body[0]  # a subtree is walked afresh, with the same answer
    assert common.walked(function) is not common.walked(function)
    assert all(a is b for a, b in zip(common.walked(function), ast.walk(function), strict=True))


def test_walked_walks_afresh_a_tree_the_cache_does_not_keep():
    tree = ast.parse("X = 1\n")
    assert common.walked(tree) is not common.walked(tree)
    assert all(a is b for a, b in zip(common.walked(tree), ast.walk(tree), strict=True))


def test_a_copy_of_a_sanctioned_module_is_judged_as_its_own_file(scratch_tree):
    """`life-stage-boundary` sanctions the touches of the load-weighting chain by node, in named
    files. A byte-for-byte copy of a chain module elsewhere is no link of any chain: had the copy
    shared the original's tree, its touches would have passed as sanctioned."""
    original = scratch_tree / "traen" / "transformers" / "garmin.py"
    assert domain_rules.check_life_stage_boundary().ok
    (original.parent / "_copy_of_garmin.py").write_text(original.read_text(encoding="utf-8"), encoding="utf-8")
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok and "traen/transformers/_copy_of_garmin.py:" in result.detail, result.detail
