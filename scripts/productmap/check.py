"""`check`: the whole product wiki read, every rule of `schema.py` applied, verification computed.

`load_map(root, tree, check_ids)` walks `tree` (the wiki's root folder) from the filesystem, so a page
is checked before it is staged. `root` is the repository root links and `verified:` refs resolve
against; `check_ids` are the harness check IDs a ref may name (`gate.CHECKS`). Every argument is
explicit so the harness's `scratch_tree` copy is checked like the real tree.
"""

from __future__ import annotations

import ast
import os
import re
from collections.abc import Collection
from pathlib import Path

from scripts.productmap import schema
from scripts.productmap.parse import parse_page, suggest
from scripts.productmap.schema import MapReport, Page, Problem, Severity, Verification

#: A pytest node ID: `path.py::test`, `path.py::Class::test`, either with a `[param]` suffix.
NODE_ID = re.compile(r"^(?P<file>[^:\s]+\.py)::(?P<names>[A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)(?:\[[^\]]*\])?$")


#: What each test file's text defines, for every `_Refs` in the process: the product map's own tests
#: run the whole check about 75 times, and parsing the 156 files `verified:` names was most of each run
#: (round 2's survey, N-9). Keyed by the text, so a changed file is parsed again.
_DEFINED: dict[str, dict[str, set[str]] | None] = {}


def _defined(text: str) -> dict[str, set[str]] | None:
    """``_Refs.definitions`` of one file's text; None when it does not parse. Shared: never changed."""
    if text not in _DEFINED:
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            _DEFINED[text] = None
            return None
        functions = (ast.FunctionDef, ast.AsyncFunctionDef)
        found = {"": {n.name for n in tree.body if isinstance(n, functions)}}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                found[node.name] = {n.name for n in node.body if isinstance(n, functions)}
        _DEFINED[text] = found
    return _DEFINED[text]


class _Refs:
    """Resolves `verified:` refs: a harness check ID, or a pytest node ID whose file defines the test."""

    def __init__(self, root: Path, check_ids: Collection[str]) -> None:
        self.root = root
        self.check_ids = set(check_ids)
        self._definitions: dict[str, dict[str, set[str]] | None] = {}

    def definitions(self, file: str) -> dict[str, set[str]] | None:
        """{"": module-level functions, class name: its methods}, or None when the file is unreadable."""
        if file not in self._definitions:
            path = Path(os.path.normpath(self.root / file))
            found: dict[str, set[str]] | None = None
            if path.is_relative_to(self.root) and path.is_file():
                try:
                    found = _defined(path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    found = None
            self._definitions[file] = found
        return self._definitions[file]

    def resolves(self, ref: str) -> bool:
        if ref in self.check_ids:
            return True
        match = NODE_ID.match(ref)
        if match is None:
            return False
        found = self.definitions(match["file"])
        if found is None:
            return False
        names = match["names"].split("::")
        scope, name = ("", names[0]) if len(names) == 1 else (names[0], names[1])
        return name in found.get(scope, set())

    def explain(self, ref: str) -> str:
        match = NODE_ID.match(ref)
        if match is None:
            hint = suggest(ref, self.check_ids)
            return hint or ("name a pytest node ID (path.py::test_name) or a harness check ID "
                            "(python scripts/harness/check_repo.py --list)")
        found = self.definitions(match["file"])
        if found is None:
            return f"{match['file']} is not a readable Python file: fix the path, relative to the repository root"
        known = sorted({f"{scope}::{name}" if scope else name for scope, names in found.items() for name in names})
        hint = suggest(match["names"], known)
        return f"the file defines no {match['names']}" + (f"; {hint}" if hint else "")


class _Walk:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.pages: dict[str, Page] = {}
        self.order: list[Page] = []
        self.child_pages: dict[int, list[Page]] = {}
        self.ids: dict[str, str] = {}
        self.problems: list[Problem] = []

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def error(self, path: Path, field: str, message: str, fix: str) -> None:
        self.problems.append(Problem(severity=Severity.ERROR, file=self.rel(path), field=field, message=message,
                                     fix=fix))

    def parse(self, readme: Path, page_id: str) -> Page:
        page, problems = parse_page(readme, self.root, page_id)
        self.problems += problems
        return page

    def page_folder(self, folder: Path, parent: str | None) -> Page | None:
        is_root = parent is None
        page_id = folder.name
        if not is_root and not schema.PAGE_ID_PATTERN.fullmatch(page_id):
            self.error(folder, "ID", f"page ID {page_id!r} (the folder name) is not lowercase words joined by "
                       "single hyphens", "rename the folder, e.g. 'swim-load'")
        elif len(page_id) > schema.PAGE_ID_CAP_CHARS:
            self.error(folder, "ID", f"page ID {page_id!r} is {len(page_id)} of {schema.PAGE_ID_CAP_CHARS} "
                       "characters", "rename the folder to a shorter name")
        readme = folder / schema.PAGE_FILE
        if not readme.is_file():
            self.error(folder, "folder", f"{self.rel(folder)} has no README.md",
                       "add the page's README.md, or remove the folder")
            return None
        page = self.parse(readme, page_id)
        page.parent = parent
        if page_id in self.ids:
            self.error(readme, "ID", f"page ID {page_id!r} is also {self.ids[page_id]}",
                       "rename one folder: IDs are unique across the wiki and never change once merged")
        else:
            self.ids[page_id] = self.rel(folder)
            self.pages[page_id] = page
        children: list[Page] = []
        for entry in sorted(folder.iterdir(), key=lambda p: p.name):
            if entry.name == schema.PAGE_FILE:
                continue
            if is_root and entry.name in schema.ROOT_EXTRAS and (
                    entry.is_file() if entry.name == schema.GUIDE_FILE else entry.is_dir()):
                continue
            if entry.is_dir() and not entry.name.startswith("_"):
                child = self.page_folder(entry, page_id)
                if child is not None:
                    children.append(child)
            elif is_root:
                self.error(entry, "root", f"{entry.name} is not part of the wiki",
                           "the wiki's root holds only README.md, GUIDE.md, _build and page folders")
            elif entry.is_dir():
                self.error(entry, "folder", f"{entry.name} is an underscore folder",
                           "underscore folders live only at the wiki's root: make it a page folder, or move it")
            else:
                self.error(entry, "file", f"{entry.name} is not a page",
                           "a page folder holds only README.md and child page folders: move the text into "
                           "README.md or a child page")
        children.sort(key=lambda p: (p.title.casefold(), p.id))
        page.children = [child.id for child in children]
        self.child_pages[id(page)] = children
        return page

    def preorder(self, page: Page) -> None:
        """By object, not by ID: a duplicated ID must not send the walk back up the tree."""
        self.order.append(page)
        for child in self.child_pages[id(page)]:
            self.preorder(child)


def _references(pages: list[Page]) -> list[Problem]:
    known = {p.id for p in pages}
    problems: list[Problem] = []
    for page in pages:
        if not page.valid_front_matter:
            continue
        for target in page.depends_on:
            if target == page.id:
                message, fix = "depends_on names the page itself", f"remove {target!r}"
            elif target not in known:
                message = f"{target!r} is no page in the wiki"
                fix = suggest(target, known) or "name an existing page ID"
            else:
                continue
            problems.append(Problem(severity=Severity.ERROR, file=page.file, field="depends_on", message=message,
                                    fix=fix))
    return problems


def _dropped(pages: dict[str, Page]) -> list[Problem]:
    problems: list[Problem] = []
    for page in pages.values():
        parent = pages.get(page.parent) if page.parent else None
        if (parent is not None and parent.intent is schema.Intent.DROPPED
                and page.intent is not None and page.intent is not schema.Intent.DROPPED):
            problems.append(Problem(
                severity=Severity.ERROR, file=page.file, field="intent",
                message=f"its parent {parent.id!r} is dropped, but it is {page.intent.value}",
                fix="set intent: dropped, or move the page out from under the dropped one"))
    return problems


def _verification(pages: list[Page], refs: _Refs) -> tuple[dict[str, bool], dict[str, Verification], list[Problem]]:
    """Each ref resolved once; a criterion is proved when it names refs and all of them resolve."""
    states: dict[str, bool] = {}
    verification: dict[str, Verification] = {}
    problems: list[Problem] = []
    for page in pages:
        proved = 0
        for criterion in page.criteria:
            for ref in criterion.refs:
                if ref not in states:
                    states[ref] = refs.resolves(ref)
                if not states[ref]:
                    problems.append(Problem(severity=Severity.WARNING, file=page.file, field=criterion.id,
                                            message=f"verified: {ref!r} does not resolve", fix=refs.explain(ref)))
            proved += bool(criterion.refs) and all(states[ref] for ref in criterion.refs)
        if not page.criteria:
            verification[page.id] = Verification.NO_CRITERIA
        elif proved == len(page.criteria):
            verification[page.id] = Verification.VERIFIED
        elif proved:
            verification[page.id] = Verification.PARTLY
        else:
            verification[page.id] = Verification.UNVERIFIED
    return states, verification, problems


def load_map(root: Path, tree: Path, check_ids: Collection[str]) -> MapReport:
    """Read the product wiki at `tree` and apply every rule; nothing is written."""
    root = Path(os.path.abspath(root))
    tree = Path(os.path.abspath(tree))
    walk = _Walk(root)
    if not (tree / schema.PAGE_FILE).is_file():
        walk.error(tree, "root", "the product wiki has no root page", "add README.md to the wiki's root folder")
        return MapReport(pages=[], problems=walk.problems)
    top = walk.page_folder(tree, None)
    if top is not None:
        walk.preorder(top)

    problems = walk.problems + _references(walk.order) + _dropped(walk.pages)
    states, verification, warnings = _verification(walk.order, _Refs(root, check_ids))
    ordered = [p for p in problems + warnings if p.severity is Severity.ERROR]
    ordered += [p for p in problems + warnings if p.severity is Severity.WARNING]
    return MapReport(pages=walk.order, problems=ordered, refs=states, verification=verification)
