"""A private copy of the repository for a test that plants code.

The closure guards are proved by planting an offending module or line and asserting
that the guard catches it. Planted in the REAL tree, that code exists for a few
seconds where every xdist worker, and every process a test starts, can read it. The
browser smoke's app server, on the other worker, imported
`traen/analytics/environment/resolve.py` with an import planted above its
`from __future__` line and died with a SyntaxError, or answered HTTP 500 instead of
the dashboard: 19 of 36 red CI attempts between 2026-09-22 and 2026-10-05. A copy is
private to its worker, so nothing else can read a plant in it.

The copy holds every file git tracks, with the working tree's content, minus binary
media (no guard parses an image): about 2,200 files and 33 MB, built once per worker.
After each test, `reset` puts back whatever the test changed, created or deleted, so
a test that dies mid-plant leaves nothing for the next one.

`tests/traen/conftest.py`'s `scratch_tree` fixture uses this, and points the harness
at the copy while the test runs.
"""

import os
import shutil
import subprocess
from pathlib import Path

#: Not sources: no guard reads them, and the wiki's images alone are ~130 MB.
MEDIA_SUFFIXES = frozenset({
    ".avif", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".webp",
    ".otf", ".ttf", ".woff", ".woff2", ".mov", ".mp4", ".pdf", ".zip", ".gz",
})

#: rel path -> (size, mtime_ns) of every file in the copy as built, and every directory.
State = tuple[dict[str, tuple[int, int]], set[str]]


def tracked_sources(source: Path) -> list[str]:
    """Every path git tracks under `source`, minus media and files deleted from the working tree."""
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=source, check=True, capture_output=True).stdout
    return [
        rel for rel in listed.decode("utf-8").split("\0")
        if rel and Path(rel).suffix.lower() not in MEDIA_SUFFIXES and (source / rel).is_file()
    ]


def build(source: Path, copy: Path) -> State:
    """Copy `source`'s tracked sources into `copy`, keeping their mtimes; return the copy's state."""
    for rel in tracked_sources(source):
        target = copy / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        _copy(source / rel, target)
    return _scan(copy)


def reset(copy: Path, source: Path, state: State) -> list[str]:
    """Put `copy` back to `state`: delete what was added, re-copy what was changed or removed.

    Returns what it touched, directories with a trailing slash. A file counts as changed
    when its size or mtime differs: writing it back with its original text still moves
    its mtime, so a plant that tidied up after itself is restored anyway, which costs one
    copy and proves nothing was missed.
    """
    files, dirs = state
    present, present_dirs = _scan(copy)
    touched: list[str] = []
    for rel in sorted(present.keys() - files.keys()):
        (copy / rel).unlink()
        touched.append(rel)
    for rel, stamp in files.items():
        if present.get(rel) != stamp:
            target = copy / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy(source / rel, target)
            files[rel] = _stamp(target)
            touched.append(rel)
    for rel in sorted(present_dirs - dirs, reverse=True):  # a child sorts after its parent
        shutil.rmtree(copy / rel, ignore_errors=True)
        touched.append(rel + "/")
    return touched


def rebased(namespace: dict[str, object], real: Path, copy: Path) -> dict[str, Path]:
    """Every module-level path in `namespace` under `real`, moved under `copy`."""
    return {
        name: copy / value.relative_to(real)
        for name, value in namespace.items()
        if isinstance(value, Path) and value.is_absolute() and value.is_relative_to(real)
    }


def _copy(source: Path, target: Path) -> None:
    """The bytes and the mtime, never the mode: a read-only source must not make a
    read-only copy, or the test that plants in it fails on the copy instead."""
    shutil.copyfile(source, target)
    stat = source.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def _stamp(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


def _scan(root: Path) -> State:
    """The files and directories under `root`, skipping bytecode caches.

    A test that imports the copy in a subprocess leaves `__pycache__` behind; the
    interpreter validates a cached module against its source's size and mtime, both
    of which `reset` restores, so a stale cache can never stand in for a restored
    source."""
    files: dict[str, tuple[int, int]] = {}
    dirs: set[str] = set()
    for current, subdirs, names in os.walk(root):
        subdirs[:] = [name for name in subdirs if name != "__pycache__"]
        base = Path(current)
        rel_base = base.relative_to(root).as_posix()
        if rel_base != ".":
            dirs.add(rel_base)
        for name in names:
            path = base / name
            files[path.relative_to(root).as_posix()] = _stamp(path)
    return files, dirs
