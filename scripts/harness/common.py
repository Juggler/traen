"""What more than one harness module uses: the result type, the source walk, the shared parse
(`parsed`, `walked`), the source-model primitives (an import resolved, a module's file, the names
imports bind, a dotted name, the docstrings) and the import graph."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.harness import paths as _paths

EXCLUDED_DIRS = {".git", ".pytest_cache", ".ruff_cache", ".venv", "__pycache__", "node_modules"}


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    # Markdown for the CI run page, shown whether the check passed or failed
    # (pytest's tally and its slowest tests). `detail` is what a FAILED check prints.
    report: str = ""
    # How long the check ran: stamped by the gate (`gate._run_one`), never by the check.
    seconds: float = 0.0


#: The parse cache's bound, in characters of source. A `--fast` run reads 11.7 M of them on
#: 2026-11-27: `traen/`, `scripts/` and `alembic/` (6.3 M) nearly every guard reads, `tests/` (5.4 M)
#: a few. Keeping all of it made the run no faster than keeping 8 M and cost 90 MB more (peak 293 MB
#: without the cache, 441 MB at 8 M, 532 MB at 16 M), so the bound is 8 M: what most guards share.
PARSE_CACHE_CHARS = 8_000_000
_TREES: dict[tuple[str, str], ast.Module] = {}
_tree_chars = 0
#: ``id`` of each tree the cache keeps -> the tree, and its nodes once ``walked`` has listed them.
_NODES: dict[int, tuple[ast.Module, tuple[ast.AST, ...] | None]] = {}


def parsed(path: Path, text: str | None = None) -> ast.Module:
    """``path``'s syntax tree, read from disk at every call and parsed once per distinct content.

    The guards walk the same files: one `--fast` run asked for 13,314 parses of 896 distinct files,
    40% of its time. The cache is keyed on the file AND its text, never on an mtime: the
    `scratch_tree` fixture restores a planted file with its original mtime, and two plants of one
    size written in one clock tick share one, so only the text says whether a tree still holds. Nor
    on the text alone: a guard may tell files apart by their nodes (`life-stage-boundary` sanctions
    node ids of named files), and two files of equal text would share them. The file is named
    relative to `paths.ROOT` when it lies under it, so a scratch copy's file shares the tree of the
    real one it copies (one root is read at a time), and by its absolute path otherwise.

    The tree is shared, so a guard reads it and never changes it. ``text`` is the file's content
    when the caller has read it already. A syntax error raises, naming the file. Once the cache holds
    ``PARSE_CACHE_CHARS``, a new text is parsed and not kept, rather than evicting another: the
    guards scan the same files in the same order, so an eviction would drop each tree just before
    its next reader.
    """
    global _tree_chars
    if text is None:
        text = path.read_text(encoding="utf-8")
    absolute = path.absolute()
    key = absolute.relative_to(_paths.ROOT).as_posix() if absolute.is_relative_to(_paths.ROOT) else str(absolute)
    tree = _TREES.get((key, text))
    if tree is None:
        tree = ast.parse(text, filename=str(path))
        if _tree_chars + len(text) <= PARSE_CACHE_CHARS:
            _TREES[key, text] = tree
            _NODES[id(tree)] = (tree, None)
            _tree_chars += len(text)
    return tree


def walked(tree: ast.AST) -> tuple[ast.AST, ...]:
    """Every node of ``tree``, in ``ast.walk``'s order, listed once for a tree ``parsed`` keeps.

    After the parse, the guards' second cost was walking the same trees again: 48 M nodes visited
    per `--fast` run through ``ast.walk``'s generators, more than half of what was left. A kept
    tree's nodes are listed at its first walk and handed out after; any other tree (a subtree, a
    tree past the cache's bound) is walked afresh, so a result is always ``tuple(ast.walk(tree))``.
    """
    kept, nodes = _NODES.get(id(tree), (None, None))
    if kept is not tree:
        return tuple(ast.walk(tree))
    if nodes is None:
        nodes = tuple(ast.walk(tree))
        _NODES[id(tree)] = (tree, nodes)
    return nodes


def _iter_py(root: Path):
    for path in sorted(root.rglob("*.py")):
        if any(part in EXCLUDED_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def _rel(path: Path) -> str:
    return path.relative_to(_paths.ROOT).as_posix()


def _exception_text(exc: BaseException) -> str:
    """``traen.db.errors.safe_text(exc)`` for a database error (``no-db-exception-text``), else
    ``message_text(exc)``: a check validates the repository's own text, so a validation error
    keeps the words that name the field (``safe_text`` withholds them, for the athlete's text).
    The type alone when ``traen`` itself does not import."""
    try:
        from traen.db.errors import database_error, message_text, safe_text
    except ImportError:
        return type(exc).__name__
    return safe_text(exc) if database_error(exc) is not None else message_text(exc)


def _package_of(path: Path, root: Path | None = None) -> list[str]:
    """The dotted package a file's relative imports resolve against: its folder under ``root``
    (``paths.ROOT`` by default). A package's ``__init__.py`` IS the package; any other module lives in it."""
    return list(path.relative_to(root or _paths.ROOT).parts[:-1])


def resolve_from(node: ast.ImportFrom, package: Sequence[str]) -> str | None:
    """The absolute module a ``from ... import`` names, a relative level resolved against ``package``
    (``_package_of``): ``from ..x import y`` in ``a/b/c.py`` names ``a.x``. None when it climbs above
    the root or names nothing. A guard that read ``from ..forecast import estimator`` as the module
    ``forecast`` never fired (gap 3's finding)."""
    if not node.level:
        return node.module
    if len(package) < node.level - 1:
        return None
    base = list(package[: len(package) - (node.level - 1)])
    return ".".join([*base, node.module] if node.module else base) or None


def import_targets(node: ast.Import | ast.ImportFrom, package: Sequence[str]) -> list[str]:
    """The dotted names one import statement names: ``import a.b`` names ``a.b``; ``from a import b``
    names ``a`` and ``a.b`` (``b`` a module of ``a`` or a name in it), a relative ``from`` resolved
    (``resolve_from``)."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    module = resolve_from(node, package)
    return [module, *(f"{module}.{alias.name}" for alias in node.names)] if module else []


def bindings(tree: ast.AST, package: Sequence[str] | None) -> dict[str, str]:
    """What each name an import binds in ``tree`` stands for: ``import a.b`` binds ``a``, ``import a.b
    as x`` binds ``x`` to ``a.b``, ``from a import b as y`` binds ``y`` to ``a.b``. A relative ``from``
    is resolved against ``package`` (``resolve_from``), and skipped when ``package`` is None."""
    bound: dict[str, str] = {}
    for node in walked(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                bound[alias.asname or root] = alias.name if alias.asname else root
        elif isinstance(node, ast.ImportFrom):
            module = node.module if not node.level else resolve_from(node, package) if package is not None else None
            for alias in node.names if module else ():
                bound[alias.asname or alias.name] = f"{module}.{alias.name}"
    return bound


def dotted(node: ast.AST, bound: Mapping[str, str] | None = None) -> str | None:
    """``a.b.c`` for a chain of names and attributes, None for anything else; with ``bound``
    (``bindings``), the chain's root name stands for what an import bound it to."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return ".".join([(bound or {}).get(node.id, node.id), *reversed(parts)])


def docstring_nodes(tree: ast.AST) -> set[int]:
    """The ``id`` of every docstring constant in ``tree`` (the module's, a class's, a function's):
    prose, not code. By node identity, never by value: ``ast.get_docstring`` cleans the text, so a
    literal compared with it exempts nothing a multi-line docstring says."""
    return {
        id(node.body[0].value) for node in walked(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body
        and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }


def imports_in_scope(tree: ast.AST) -> list[tuple[ast.Import | ast.ImportFrom, str | None]]:
    """Every import node, with the name of the innermost function it sits in (None at module level):
    ``ast.walk`` forgets where a node lives, and a driver imported inside a factory is the lazy
    pattern where the same line at module level republishes the name."""
    found: list[tuple[ast.Import | ast.ImportFrom, str | None]] = []

    def visit(node: ast.AST, function: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                found.append((child, function))
            else:
                visit(child, child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function)

    visit(tree, None)
    return found


#: ``id`` of each tree ``parsed`` keeps -> the tree, the package it was read in, and its imports: each
#: module an import names, with the ``module.name`` candidates its ``from`` names could be.
_IMPORTS: dict[int, tuple[ast.Module, tuple[str, ...], list[tuple[str, tuple[str, ...]]]]] = {}


def _imported_modules(path: Path) -> list[str]:
    """Every module this file imports, with RELATIVE imports resolved absolute.

    Two resolutions here, and each closed a real bypass in every closure guard:

    1. **The relative LEVEL** (found by gap 3). A guard that reads
       `from ..forecast import estimator` as the module `forecast` cannot find a
       file for it, never traverses it, and never matches a forbidden root.

    2. **The package-from ALIAS** (found by gap 4's review). `from traen.db
       import session` names the module `traen.db`, not `traen.db.session` — so
       a check banning `traen.db.session` did not fire on a direct import OF
       `traen.db.session`, and `from . import service` reached a session two
       hops down while the walk only ever visited the package `__init__`.
       When an alias resolves to a real module file, it IS an edge to that
       module and is emitted as one.

    A name that is not a module (`from traen.db.models import ActivityResult`)
    resolves to no file and adds no edge, so this does not inflate the closure
    with class names. The tree's imports are read once per kept tree; which
    candidate is a module is asked of the disk at every call, since a test plants one.
    """
    tree = parsed(path)
    package = tuple(_package_of(path))
    kept = _IMPORTS.get(id(tree))
    if kept is not None and kept[0] is tree and kept[1] == package:
        imports = kept[2]
    else:
        imports = []
        for node in walked(tree):
            if isinstance(node, ast.ImportFrom) and (resolved := resolve_from(node, package)):
                imports.append((resolved, tuple(f"{resolved}.{alias.name}" for alias in node.names)))
            elif isinstance(node, ast.Import):
                imports += [(alias.name, ()) for alias in node.names]
        if id(tree) in _NODES:
            _IMPORTS[id(tree)] = (tree, package, imports)
    modules: list[str] = []
    for module, candidates in imports:
        modules.append(module)
        modules += [candidate for candidate in candidates if _module_file(candidate) is not None]
    return modules


#: The pytest targets the gate actually runs. `run_checks` passes THESE to pytest
#: and `check_test_discovery` reconciles the tracked tree against them, so the two
#: cannot drift apart: narrowing one without the other is precisely how a subtree
#: stops being run while every file in it still looks like a test.
PYTEST_TARGETS = ("tests/traen",)


def _tracked_files() -> tuple[list[str], str | None]:
    """The repository's INDEX, as posix paths — never a filesystem walk.

    This distinction is the whole reason the check is trustworthy on a developer
    box. `testing.md` records that stray `tests/*` directories in a working copy
    are untracked leftovers run by nothing, and a run killed before 2026-10-05,
    when `tests/traen/harness/test_harness_closure_guards.py` still planted its offender
    modules in the real `traen/` (they go into a scratch copy now), could leave
    those behind. A walk would report both as stranded tests — a permanent,
    self-inflicted failure on exactly the machine where somebody is trying to
    work. The index has neither.

    The pipe is decoded as UTF-8, not as the locale's codec, for the reason
    ``_run`` spells out: git emits path bytes as they are stored, and one
    accented filename would otherwise hand cp1252 a byte it cannot map and leave
    ``completed.stdout`` ``None``.
    """
    git = shutil.which("git")
    if git is None:
        return [], "git is not on PATH"
    completed = subprocess.run(
        [git, "ls-files", "-z"],
        cwd=_paths.ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        return [], (completed.stderr.strip() or f"git ls-files exited {completed.returncode}")
    return [p.replace("\\", "/") for p in completed.stdout.split("\0") if p], None


def _module_file(module: str, root: Path | None = None) -> Path | None:
    """The file of a dotted module under ``root`` (``paths.ROOT``): ``a/b.py`` or ``a/b/__init__.py``,
    asked of the disk at every call; None when neither is a file."""
    base = os.path.join(root or _paths.ROOT, *module.split("."))
    for candidate in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.isfile(candidate):
            return Path(candidate)
    return None


def _import_edges(roots: list[Path]) -> tuple[list[tuple[str, str, str]], set[str]]:
    """Every import edge in the first-party closure reachable from `roots`.

    Returns ``([(file_rel, chain_to_file, imported_module)], visited_files)``.

    **Breadth-first, so the first chain recorded for any target is the shortest
    one.** A transitive check that dumps fifty routes for one bad import is a
    check people learn to skim. The ``__init__.py`` of every package a visited module
    lives in is walked too: importing ``a.b.c`` runs ``a/__init__.py`` and
    ``a/b/__init__.py``, and a forbidden import there was missed by the closures that
    left them out (round 2's survey, K-12).

    The closure guards share this walk (the environment package, the commitment
    writer, the page cache, the model jobs) because they enforce the same KIND of
    property — "this module cannot reach that one, at any depth" — and gap 2's
    review established why the depth matters: a direct-import blacklist proves
    nothing, since `from traen.plan.session_read import ...` names nothing
    forbidden and opens a session two hops down.
    """
    edges: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    queue = deque((p, _rel(p)) for p in roots)
    while queue:
        path, chain = queue.popleft()
        rel = _rel(path)
        if rel in seen:
            continue
        seen.add(rel)
        for module in _imported_modules(path):
            edges.append((rel, chain, module))
            target = _module_file(module)
            if target is not None:
                queue.append((target, f"{chain} -> {module}"))
        folder = path.parent
        while folder != _paths.ROOT and (init := folder / "__init__.py").is_file():
            queue.append((init, f"{chain} (in {_rel(folder)})"))
            folder = folder.parent
    return edges, seen


def _numbered(text: str, matches) -> list[tuple[int, re.Match[str]]]:
    """Each match with its 1-based line, counted once through ``text`` (matches in order)."""
    out: list[tuple[int, re.Match[str]]] = []
    line, last = 1, 0
    for match in matches:
        line += text.count("\n", last, match.start())
        last = match.start()
        out.append((line, match))
    return out
