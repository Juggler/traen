"""The scratch tree a planting test writes in, instead of the real one.

`tests/traen/tree_copy.py` builds the copy and puts it back after each test; the
`scratch_tree` fixture (tests/traen/conftest.py) points the harness at it. These
tests hold the three properties the race fix rests on: the copy is the repository's
sources, a plant in it never reaches the real tree, and nothing a test does to it
survives the test.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.harness import common
from scripts.harness import paths as _paths
from tests.traen import tree_copy

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    """A small git repository: two sources, a media file, and one untracked file."""
    source = tmp_path / "source"
    (source / "pkg").mkdir(parents=True)
    (source / "a.py").write_text("from __future__ import annotations\nA = 1\n", encoding="utf-8")
    (source / "pkg" / "b.md").write_text("# B\n", encoding="utf-8", newline="\n")
    (source / "pkg" / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _git(source, "init", "-q")
    _git(source, "add", "a.py", "pkg/b.md", "pkg/photo.png")
    (source / "untracked.py").write_text("U = 1\n", encoding="utf-8")
    return source


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def test_the_copy_is_every_tracked_source_and_nothing_else(tmp_path):
    source = _repo(tmp_path)
    copy = tmp_path / "copy"
    tree_copy.build(source, copy)

    assert _files(copy) == {"a.py": _files(source)["a.py"], "pkg/b.md": b"# B\n"}


def test_an_untouched_copy_needs_no_reset(tmp_path):
    source = _repo(tmp_path)
    copy = tmp_path / "copy"
    state = tree_copy.build(source, copy)

    assert tree_copy.reset(copy, source, state) == []


def test_the_copy_keeps_each_sources_mtime_through_a_reset(tmp_path):
    """A subprocess that imported a plant cached its bytecode, and the interpreter
    trusts a cache whose source still has the size and mtime it recorded. Restored
    with a fresh mtime, a same-size plant undone within the same second would leave
    the planted bytecode valid for the restored text; the source's own mtime cannot
    collide with a plant written now."""
    source = _repo(tmp_path)
    copy = tmp_path / "copy"
    state = tree_copy.build(source, copy)
    original = (source / "a.py").stat().st_mtime_ns
    assert (copy / "a.py").stat().st_mtime_ns == original

    (copy / "a.py").write_text("from __future__ import annotations\nA = 2\n", encoding="utf-8")
    tree_copy.reset(copy, source, state)

    assert (copy / "a.py").stat().st_mtime_ns == original


def test_reset_undoes_a_change_a_creation_and_a_deletion(tmp_path):
    source = _repo(tmp_path)
    copy = tmp_path / "copy"
    state = tree_copy.build(source, copy)
    before = _files(copy)

    a = copy / "a.py"
    a.write_text("import os\n" + a.read_text(encoding="utf-8"), encoding="utf-8")
    (copy / "pkg" / "_offender.py").write_text("import os\n", encoding="utf-8")
    (copy / "planted" / "deep").mkdir(parents=True)
    (copy / "planted" / "deep" / "x.py").write_text("X = 1\n", encoding="utf-8")
    (copy / "pkg" / "b.md").unlink()

    touched = tree_copy.reset(copy, source, state)

    assert _files(copy) == before
    assert not (copy / "planted").exists()
    assert set(touched) == {"a.py", "pkg/_offender.py", "planted/deep/x.py", "pkg/b.md", "planted/deep/", "planted/"}
    assert tree_copy.reset(copy, source, state) == []


def test_the_scratch_tree_is_the_repository_without_its_media(scratch_tree):
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    expected = {
        rel for rel in listed.decode("utf-8").split("\0")
        if rel and Path(rel).suffix.lower() not in tree_copy.MEDIA_SUFFIXES and (ROOT / rel).is_file()
    }
    copied = {path.relative_to(scratch_tree).as_posix() for path in scratch_tree.rglob("*") if path.is_file()}
    copied = {rel for rel in copied if "__pycache__" not in rel}

    assert copied == expected
    resolve = "traen/analytics/environment/resolve.py"
    assert (scratch_tree / resolve).read_bytes() == (ROOT / resolve).read_bytes()


def test_every_harness_path_points_into_the_scratch_tree(scratch_tree):
    """A module-level path left on the real tree is a guard that would read the real
    tree while the test planted in the copy: the plant would go unseen, or a test that
    expects a clean result would pass on the wrong tree."""
    assert _paths.ROOT == scratch_tree
    assert _paths.TRAEN == scratch_tree / "traen"
    import scripts.harness.gate  # noqa: F401 (loads every harness module)

    modules = {n: m for n, m in sys.modules.items() if n.startswith("scripts.harness.")}
    assert len(modules) >= 10, sorted(modules)
    for name, value in ((f"{m}.{k}", v) for m, mod in modules.items() for k, v in vars(mod).items()):
        values = value if isinstance(value, (tuple, list, set, frozenset)) else (value,)
        for item in values:
            if isinstance(item, Path) and item.is_absolute():
                assert not item.is_relative_to(ROOT), f"{name} still reads the real tree: {item}"


def test_a_plant_in_the_scratch_tree_is_where_the_guards_look_and_nowhere_else(scratch_tree):
    planted = scratch_tree / "traen" / "_scratch_tree_probe.py"
    planted.write_text("PROBE = 1\n", encoding="utf-8")

    assert common._module_file("traen._scratch_tree_probe") == planted
    assert not (ROOT / "traen" / "_scratch_tree_probe.py").exists()


@pytest.mark.parametrize("name", ["ROOT", "TRAEN", "JOBS_TF", "FRESHENER_WRANGLER"])
def test_the_real_tree_is_back_after_the_fixture(name):
    """No `scratch_tree` here: the redirect ends with the test that asked for it."""
    assert getattr(_paths, name).is_relative_to(ROOT)
