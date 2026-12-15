"""Checks on the test suite itself: discovery, dated fixtures and the fail-closed tenancy mode."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import (
    PYTEST_TARGETS,
    CheckResult,
    _module_file,
    _tracked_files,
    bindings,
    dotted,
    parsed,
    walked,
)

#: pytest's own default `python_files`. This repo does not override it, and the
#: check refuses to run if it ever starts to — the reconciliation below is only
#: honest while it knows the collector's actual name patterns.
PYTEST_FILE_SUFFIXES = ("_test.py",)
PYTEST_FILE_PREFIX = "test_"

#: Modules pytest imports for its own reasons rather than collecting as tests.
PYTEST_SUPPORT_NAMES = ("conftest.py", "__init__.py")

#: Files whose NAME says "test" and whose CONTENT is not one. Enumerated one by
#: one and individually justified, the way THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS
#: is — and each is re-verified by AST at check time, so an exemption cannot
#: quietly start hiding a real test module.
NON_TEST_TEST_NAMES = {
    "traen/plan/test_protocols.py": (
        "the canonical registry of physiological TEST-PROTOCOL ids (ftp_20min, "
        "cp_multi_trial_3min, …) that the plan schema validates against — domain "
        "vocabulary, not a test module; guarded by check_test_protocol_registry"
    ),
}

#: vitest's configured discovery, mirrored here so the tracked tree can be
#: reconciled against it WITHOUT re-implementing a glob engine (which would be a
#: second, subtly-different matcher and therefore a source of false offences).
#: The pair below is what that one glob means, expressed as a rule a path can be
#: tested against; changing the config means changing all three together.
VITEST_CONFIG = "web/vitest.config.js"
VITEST_INCLUDE = ("src/**/*.test.js",)
WEB_TEST_ROOT = "web/src/"
WEB_TEST_SUFFIX = ".test.js"

#: Name shapes that ANNOUNCE a web test. A tracked file matching one of these but
#: failing the WEB_TEST_ROOT/WEB_TEST_SUFFIX rule is discovered by nobody — the
#: `.test.ts` and the spec-outside-src are the two shapes that would slip past a
#: check written only against today's file list.
WEB_TEST_MARKERS = (".test.", ".spec.")
WEB_TEST_EXTENSIONS = (".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".svelte")


def _defines_a_test(path: Path) -> list[str]:
    """Module-level `test_*` functions and `Test*` classes defined in a file."""
    try:
        tree = parsed(path)
    except (OSError, SyntaxError):
        return []
    found: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
            found.append(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            found.append(node.name)
    return found


def check_test_discovery(root: Path | None = None, tracked: list[str] | None = None) -> CheckResult:
    """Every tracked test-shaped file is reachable by a runner the gate invokes.

    Reads the git index (`_tracked_files`), never a walk, and fails when: a `test_*.py` / `*_test.py`
    lies outside `PYTEST_TARGETS`, unless `NON_TEST_TEST_NAMES` exempts it and AST finds no test in it;
    a module under the targets that pytest will not collect defines a `test*` function or `Test*` class;
    `pyproject.toml`'s `testpaths` differs from `PYTEST_TARGETS`, or it sets `python_files`;
    `web/vitest.config.js` is gone or its `include` differs from `VITEST_INCLUDE`; or a `web/` file
    whose name holds `.test.`/`.spec.` and ends in a `WEB_TEST_EXTENSIONS` suffix is not a
    `web/src/**/*.test.js`.
    Why: a stranded test does not fail and does not print; it silently stops guarding anything.
    Fix: move or rename the file into a collected place, or exempt a non-test name with its reason.
    `root` and `tracked` let the check's own test drive a scratch tree.
    """
    base = root if root is not None else _paths.ROOT
    if tracked is None:
        tracked, failure = _tracked_files()
        if failure is not None:
            return CheckResult(
                "test-discovery",
                False,
                f"cannot read the repository index ({failure}) — this check reconciles TRACKED "
                "files against the runners the gate invokes, and a filesystem walk would report "
                "every untracked leftover as a stranded test. Run it inside the git checkout.",
            )

    offences: list[str] = []
    python_tests = 0
    web_tests = 0

    # 1 + 2 — the Python side.
    for rel in tracked:
        if not rel.endswith(".py"):
            continue
        name = Path(rel).name
        looks_like_a_test = name.startswith(PYTEST_FILE_PREFIX) or name.endswith(PYTEST_FILE_SUFFIXES)
        under_target = any(rel == t or rel.startswith(f"{t}/") for t in PYTEST_TARGETS)
        if looks_like_a_test and under_target:
            python_tests += 1
            continue
        if looks_like_a_test:
            reason = NON_TEST_TEST_NAMES.get(rel)
            if reason is None:
                offences.append(
                    f"  - {rel} is named like a test and lives outside {list(PYTEST_TARGETS)}, so "
                    "pytest never collects it. Move it under the target, or — if the name is domain "
                    "vocabulary rather than a test — add it to NON_TEST_TEST_NAMES with its reason."
                )
            elif defined := _defines_a_test(base / rel):
                offences.append(
                    f"  - {rel} is exempted by NON_TEST_TEST_NAMES ({reason}) but now defines "
                    f"{', '.join(defined)} — the exemption is hiding real tests. Move them under "
                    f"{PYTEST_TARGETS[0]}."
                )
            continue
        if under_target and name not in PYTEST_SUPPORT_NAMES and (defined := _defines_a_test(base / rel)):
            offences.append(
                f"  - {rel} defines {', '.join(defined)} but pytest collects only "
                f"{PYTEST_FILE_PREFIX}*.py / *{PYTEST_FILE_SUFFIXES[0]}, so they run nowhere. "
                "Rename the module, or move the tests into one that is collected."
            )

    # 3 — the gate's targets and a bare `pytest` must mean the same suite.
    pyproject = base / "pyproject.toml"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        found = re.search(r"^testpaths\s*=\s*\[([^\]]*)\]", text, re.M)
        declared = tuple(re.findall(r'"([^"]+)"', found.group(1))) if found else ()
        if declared != PYTEST_TARGETS:
            offences.append(
                f"  - pyproject.toml testpaths={list(declared)} but the gate runs "
                f"{list(PYTEST_TARGETS)} — a bare `pytest` would then run a different suite from "
                "the one CI gates on. Move both together."
            )
        if re.search(r"^python_files\s*=", text, re.M):
            offences.append(
                "  - pyproject.toml now sets python_files — this check reconciles against pytest's "
                "DEFAULT name patterns. Teach PYTEST_FILE_PREFIX/PYTEST_FILE_SUFFIXES first."
            )

    # 4 — the web side.
    config = base / VITEST_CONFIG
    if not config.exists():
        offences.append(
            f"  - {VITEST_CONFIG} is gone; this check reconciles the tracked web tests against "
            "its `include`. Point it at the new config, or vitest's default include silently "
            "becomes the contract."
        )
    else:
        found = re.search(r"include:\s*\[([^\]]*)\]", config.read_text(encoding="utf-8"))
        declared_include = tuple(re.findall(r'"([^"]+)"', found.group(1))) if found else ()
        if declared_include != VITEST_INCLUDE:
            offences.append(
                f"  - {VITEST_CONFIG} include={list(declared_include)}, but this check knows "
                f"{list(VITEST_INCLUDE)}. Update VITEST_INCLUDE and the WEB_TEST_ROOT/"
                "WEB_TEST_SUFFIX rule it stands for, together."
            )
    for rel in tracked:
        if not rel.startswith("web/"):
            continue
        name = Path(rel).name
        if not (any(m in name for m in WEB_TEST_MARKERS) and name.endswith(WEB_TEST_EXTENSIONS)):
            continue
        if rel.startswith(WEB_TEST_ROOT) and rel.endswith(WEB_TEST_SUFFIX):
            web_tests += 1
            continue
        offences.append(
            f"  - {rel} is named like a web test but vitest's include is "
            f"{list(VITEST_INCLUDE)}, so `npm --prefix web run test` never sees it. Put it under "
            f"{WEB_TEST_ROOT} as *{WEB_TEST_SUFFIX}, or widen the include and this check with it."
        )

    if offences:
        return CheckResult(
            "test-discovery",
            False,
            "These tracked files look like tests and no runner the gate invokes would find them "
            "(a stranded test does not fail — it is silent, which is why this is a build error "
            "and not a review comment):\n" + "\n".join(dict.fromkeys(offences)),
        )
    return CheckResult(
        "test-discovery",
        True,
        f"{python_tests} tracked test module(s) under {list(PYTEST_TARGETS)} and {web_tests} under "
        f"{WEB_TEST_ROOT}; nothing test-shaped sits outside a runner the gate invokes.",
    )


#: The threshold read a test reaches that counts every candidate's age from TODAY:
#: the MCP tool ``thresholds``, bound on the tool surface as ``thresholds_state``.
#: It takes no ``as_of`` — the wall clock is the only one it has.
THRESHOLD_CLOCK_READ = "thresholds_state"
#: The declaration verb and the keyword that dates it. That date becomes the
#: candidate's ``source_date``, which is what every staleness band counts from.
THRESHOLD_DECLARE_CALL = "declare_threshold"
THRESHOLD_DATE_KEYWORD = "declared_date"
#: A HARDCODED declaration date: an ISO date at the start of a string literal. A
#: computed one (``day.isoformat()``, an f-string placeholder) leaves no such literal.
DECLARED_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _pins_the_clock(node: ast.AST) -> bool:
    """Does this expression call ``time_machine.travel``(…)?"""
    return any(
        isinstance(sub, ast.Call)
        and (sub.func.attr if isinstance(sub.func, ast.Attribute) else getattr(sub.func, "id", ""))
        == "travel"
        for sub in ast.walk(node)
    )


def _module_pins_the_clock(tree: ast.Module) -> bool:
    """An autouse fixture that travels pins every test in the module.

    The recorded pattern for a whole date-sensitive test file (one autouse
    boundary fixture), so the check must recognise it rather than push authors
    into repeating a ``with`` in twenty tests.
    """
    for node in walked(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        autouse = any(
            isinstance(dec, ast.Call)
            and any(kw.arg == "autouse" and kw.value.value is True for kw in dec.keywords
                    if isinstance(kw.value, ast.Constant))
            for dec in node.decorator_list
        )
        if autouse and _pins_the_clock(node):
            return True
    return False


def _module_string_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level ``NAME = "…"`` bindings, as {name: text}.

    A declared date is often a module constant the test names, so the date
    literal and the read that trips over it are in different scopes.
    """
    out: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        text = _joined_text(node.value)
        if text is None:
            continue
        for target in node.targets:
            if isinstance(target, ast.Name):
                out[target.id] = text
    return out


def _joined_text(node: ast.AST) -> str | None:
    """The literal text of a string constant, or of an f-string's literal parts."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(p.value for p in node.values if isinstance(p, ast.Constant) and isinstance(p.value, str))
    return None


def _module_fixtures(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    """Module-level ``@pytest.fixture`` functions, by name — one hop of resolution
    for a test that receives its fixture as an argument."""
    out: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            if name == "fixture":
                out[node.name] = node
    return out


def _declares_a_hardcoded_threshold_date(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    constants: dict[str, str],
    fixtures: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
) -> bool:
    """Does this test declare a threshold dated by a HARDCODED ``declared_date``?

    One hop: the test's own body and a module-level ``@pytest.fixture`` it
    receives, with the keyword's value either a literal or a module constant it
    names.
    """
    bodies: list[ast.AST] = [func]
    named = {a.arg for a in func.args.args}
    bodies += [fixtures[name] for name in sorted(named & set(fixtures))]
    for body in bodies:
        for node in ast.walk(body):
            if not isinstance(node, ast.Call):
                continue
            called = node.func
            name = called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")
            if name != THRESHOLD_DECLARE_CALL:
                continue
            for kw in node.keywords:
                if kw.arg != THRESHOLD_DATE_KEYWORD:
                    continue
                text = _joined_text(kw.value)
                if text is None and isinstance(kw.value, ast.Name):
                    text = constants.get(kw.value.id)
                if text is not None and DECLARED_DATE_RE.match(text):
                    return True
    return False


def _is_threshold_read(node: ast.AST) -> bool:
    """Is this a call to the wall-clock threshold read (``tools.thresholds_state(…)``)?"""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")) == THRESHOLD_CLOCK_READ


def _unpinned(root: ast.AST, is_boundary: Callable[[ast.AST], bool]) -> list[int]:
    """Line numbers of boundary nodes under ``root`` NOT lexically inside a travelling ``with``."""
    found: list[int] = []

    def visit(node: ast.AST, pinned: bool) -> None:
        if isinstance(node, ast.With | ast.AsyncWith) and any(
            _pins_the_clock(item.context_expr) for item in node.items
        ):
            pinned = True
        if not pinned and is_boundary(node):
            found.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, pinned)

    visit(root, False)
    return found


def _threshold_arm_lost_its_surface() -> str | None:
    """Why the threshold arm no longer matches the tool surface, or None.

    The arm matches NAMES, so a rename would switch it off without a sound: the
    tests would follow the new name and the guard would match nothing. Checked
    against ``traen/app/tools/`` rather than trusted.
    """
    tools_dir = _paths.ROOT / "traen" / "app" / "tools"
    exported = {
        target.id
        for node in parsed(tools_dir / "__init__.py").body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    if THRESHOLD_CLOCK_READ not in exported:
        return f"traen/app/tools/__init__.py no longer binds {THRESHOLD_CLOCK_READ}"
    declare = next(
        (
            node
            for node in parsed(tools_dir / "thresholds.py").body
            if isinstance(node, ast.FunctionDef) and node.name == THRESHOLD_DECLARE_CALL
        ),
        None,
    )
    if declare is None:
        return f"traen/app/tools/thresholds.py no longer defines {THRESHOLD_DECLARE_CALL}"
    if THRESHOLD_DATE_KEYWORD not in {a.arg for a in declare.args.args + declare.args.kwonlyargs}:
        return f"{THRESHOLD_DECLARE_CALL} no longer takes {THRESHOLD_DATE_KEYWORD}"
    return None


def check_dated_fixture_clocks(tests_dir: Path | None = None) -> CheckResult:
    """A test that declares a threshold on a hardcoded date must not read it back on the wall clock.

    Under `tests/`, skipping a module that pins the clock: a `test_*` function that passes a hardcoded
    `declared_date` to `declare_threshold` (a literal, or one hop to a module constant or module-level
    fixture) and calls `thresholds_state` outside a clock-travelling `with`. The arm matches those tool
    names, so it first checks they still exist in `traen/app/tools/`; `tests_dir` is for its own tests.
    Why: `thresholds_state` ages every candidate from today (against `STALENESS_BANDS`: an
    output anchor is AGING after 42 days and leaves the default selection after 98), so such a test
    turns red on a date nobody chose, on an unrelated PR.
    Fix: compute the date from today, or pin the clock around the read. A test date compared with a
    column Postgres stamps (`server_default=func.now()`) is not caught here; `time-travel.yml` is its net.
    Incident: 2026-09 — `test_battery_review_tool.py` declared 2026-09-07, due to fail `main` on 2026-10-06.
    """
    if tests_dir is None:  # the guard's own test drives a scratch dir, not the real surface
        lost = _threshold_arm_lost_its_surface()
        if lost is not None:
            return CheckResult(
                "dated-fixture-clocks",
                False,
                f"The threshold arm matches names on the tool surface, and one has moved: {lost}. "
                "Point THRESHOLD_CLOCK_READ / THRESHOLD_DECLARE_CALL / THRESHOLD_DATE_KEYWORD at "
                "the new names — otherwise it guards a surface that has moved.",
            )

    directory = tests_dir if tests_dir is not None else _paths.ROOT / "tests"
    threshold_offences: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        source = path.read_text(encoding="utf-8")
        if f"{THRESHOLD_DATE_KEYWORD}=" not in source:
            continue
        tree = parsed(path, source)
        if _module_pins_the_clock(tree):
            continue
        rel = path.relative_to(_paths.ROOT if tests_dir is None else directory).as_posix()
        constants = _module_string_constants(tree)
        fixtures = _module_fixtures(tree)
        for node in walked(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if not node.name.startswith("test_"):
                continue
            if _declares_a_hardcoded_threshold_date(node, constants, fixtures):
                threshold_offences += [f"  - {rel}:{line}" for line in _unpinned(node, _is_threshold_read)]
    if threshold_offences:
        # The band edges from the bands themselves: written out, they said 29 and 57 days long after
        # the bands moved to 42 and 98 (round 2's survey, K-13).
        from traen.analytics.threshold_state.config import STALENESS_BANDS
        from traen.analytics.threshold_state.models import AnchorId

        fresh, aging, _ = STALENESS_BANDS[AnchorId.FTP]
        return CheckResult(
            "dated-fixture-clocks",
            False,
            "These tests declare a threshold with a HARDCODED declared_date and read it back "
            "through thresholds_state on the REAL clock, which counts its age from today — so, "
            f"for an output anchor, they turn CI red once that date is {fresh + 1} days old (FRESH -> "
            f"AGING: confidence drops to moderate) and again at {aging + 1} (STALE: the anchor leaves "
            "the read), on an unrelated PR. Compute the date from today (nothing in such a "
            "test depends on which day the evidence happened), or pin the clock around the "
            "read:\n"
            + "\n".join(threshold_offences),
        )
    return CheckResult(
        "dated-fixture-clocks",
        True,
        "No fixture is judged against the wall clock: every test reading a declared threshold "
        "back computes its declared_date or pins the clock.",
    )


#: The host. Every module of it is the server's (its app under any name, its routes and sign-in, the
#: ``/mcp`` transport, the jobs it starts), each run fail-closed in production, but the HOST_EXCEPT.
SERVER_HOST = "traen.app"
#: What a test calls inside a scope it enters itself, as the handler would have: the tool functions,
#: the caller's channel, a path helper, the definitions' sizes and the brief's signing, and the
#: definition readers of ``toolspec`` (all of it but SERVER_HANDLERS).
HOST_EXCEPT = (
    "traen.app.tools",
    "traen.app.surface",
    "traen.app.paths",
    "traen.app.mcp.budget",
    "traen.app.mcp.brief_token",
    "traen.app.mcp.toolspec",
)
#: ``/mcp``'s tool handler: what runs a tool call as the server runs it.
SERVER_HANDLERS = (
    "traen.app.mcp.toolspec.build_specs",
    "traen.app.mcp.toolspec.spec_for",
    "traen.app.mcp.toolspec._make_handler",
)
#: The jobs the server starts that live outside the host: the shoe pick's sweep, the swim-parse queue.
SERVER_JOBS = ("traen.shoes.pick_job", "traen.interactions.swim_jobs")
#: The mark that runs a test in production's tenancy mode (``tests/traen/conftest.py``).
FAIL_CLOSED_MARK = "fail_closed"
#: The package the suite's own modules import each other by.
SUITE_PACKAGE = "tests.traen"


def _fail_closed_dirs(conftest: Path) -> tuple[str, ...] | None:
    """The ``FAIL_CLOSED_DIRS`` tuple the suite's conftest assigns, or None when it assigns none."""
    for node in parsed(conftest).body:
        if (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FAIL_CLOSED_DIRS"
                                                  for t in node.targets)
                and isinstance(node.value, ast.Tuple)):
            return tuple(e.value for e in node.value.elts if isinstance(e, ast.Constant))
    return None


def _is_fail_closed_mark(node: ast.AST) -> bool:
    """``pytest.mark.fail_closed`` itself, called or not."""
    node = node.func if isinstance(node, ast.Call) else node
    return isinstance(node, ast.Attribute) and node.attr == FAIL_CLOSED_MARK


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(f"{prefix}.")


def _is_server(name: str) -> bool:
    """Whether a dotted name (a module, or a name in one) is the server's."""
    if any(_under(name, entry) for entry in (*SERVER_HANDLERS, *SERVER_JOBS)):
        return True
    return _under(name, SERVER_HOST) and not any(_under(name, kept) for kept in HOST_EXCEPT)


def _import_module_arg(node: ast.AST) -> str | None:
    """The module ``importlib.import_module("a.b")`` names, when ``node`` is that call."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name)
            and getattr(node.func, "attr", getattr(node.func, "id", None)) == "import_module"
            and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
        return node.args[0].value
    return None


def _imported(node: ast.AST) -> list[str]:
    """The dotted names one node imports: ``import a.b`` as ``a.b``, ``from a import b`` as ``a.b``
    (``b`` a module or a name in ``a``), ``importlib.import_module("a.b")`` as ``a.b``."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        return [f"{node.module}.{alias.name}" for alias in node.names]
    module = _import_module_arg(node)
    return [module] if module else []


def _bindings(tree: ast.AST) -> dict[str, str]:
    """What each name an absolute import binds in ``tree`` stands for (``common.bindings``), and ``x =
    importlib.import_module("a.b")`` binding ``x`` to ``a.b``."""
    bound = bindings(tree, None)
    for node in walked(tree):
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and (module := _import_module_arg(node.value))):
            bound[node.targets[0].id] = module
    return bound


def _suite_module_path(directory: Path, name: str) -> Path | None:
    """The file under ``directory`` (the suite, ``tests/traen``) a ``tests.traen.…`` name is, or is in."""
    if not name.startswith(f"{SUITE_PACKAGE}."):
        return None
    parts = name.split(".")[2:]
    found = _module_file(".".join(parts), directory)
    return found or (_module_file(".".join(parts[:-1]), directory) if parts else None)


def _reach(directory: Path, node: ast.AST, path: Path, bound: dict[str, str],
           seen: dict[Path, str | None]) -> str | None:
    """How ``node`` (a statement of the module at ``path``) reaches the server, at its first line that
    does: an import of the server's, a name of the server's through a module bound whole, or an import
    of a suite module that reaches it. None when it does not."""
    found: list[tuple[int, str]] = []
    for n in walked(node):
        for name in _imported(n):
            if _is_server(name):
                found.append((n.lineno, f"line {n.lineno} imports {name}"))
                continue
            helper = _suite_module_path(directory, name)
            if helper is not None and helper != path and (via := _server_route(directory, helper, seen)):
                found.append((n.lineno, f"line {n.lineno} imports {helper.relative_to(directory).as_posix()}, "
                                        f"where {via}"))
        if isinstance(n, ast.Attribute) and (name := dotted(n, bound)) and _is_server(name):
            found.append((n.lineno, f"line {n.lineno} names {name}"))
    return min(found)[1] if found else None


def _runs_in(statement: ast.stmt, inherited: list[ast.expr]) -> list[tuple[ast.stmt, list[ast.expr]]]:
    """A module's statement as what runs it: a ``Test*`` class as its own statements, each with the
    class's decorators, and anything else as itself."""
    if isinstance(statement, ast.ClassDef) and statement.name.startswith("Test"):
        return [(child, [*inherited, *statement.decorator_list]) for child in statement.body]
    return [(statement, inherited)]


def _is_test(statement: ast.stmt) -> bool:
    return isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef) and statement.name.startswith("test")


def _server_route(directory: Path, path: Path, seen: dict[Path, str | None]) -> str | None:
    """How the suite module at ``path`` (a helper, a conftest, another test module) reaches the server
    for a module that imports it: through its imports and names anywhere but inside its own test
    functions, which only its own module runs. None when it does not."""
    if path in seen:
        return seen[path]
    seen[path] = None  # a cycle reaches nothing new
    tree = parsed(path)
    bound = _bindings(tree)
    route = None
    for top in tree.body:
        for statement, _marks in _runs_in(top, []):
            if not _is_test(statement) and (via := _reach(directory, statement, path, bound, seen)):
                route = via
                break
        if route:
            break
    seen[path] = route
    return route


def check_fail_closed_tests(tests_dir: Path | None = None) -> CheckResult:
    """A test that can reach the server runs in the server's tenancy mode, fail-closed.

    Under `tests/traen`, outside the folders its conftest's `FAIL_CLOSED_DIRS` names (whose every test
    runs fail-closed), a test module reaches the server when it, or a suite module it imports (a
    helper, another test module, through any chain), or a conftest above it, imports a module of the
    host (`traen.app`, the app under any name, its routes, `/mcp`), but the `HOST_EXCEPT`, or one of
    the jobs the server starts outside it (`SERVER_JOBS`), or names `/mcp`'s handler
    (`SERVER_HANDLERS`: `build_specs`, `spec_for`, `_make_handler`), imported by name or as an
    attribute of its module. Such a module carries `pytestmark = pytest.mark.fail_closed`; when the
    import or the name sits inside one test function, that test's mark (or its `Test*` class's) does.
    An imported module's own test functions do not count: only its own module runs them.
    Why: production runs the server fail-closed (`traen serve` sets `TRAEN_REQUIRE_EXPLICIT_ATHLETE`), so
    a request, an `/mcp` call or a job that reaches an athlete's table outside `use_athlete()` errors
    there. In the suite's default mode the same path falls back to the default athlete and passes.
    Fix: mark the module (or the test), and name the athlete (`use_athlete`) in its own seeding and reads.
    Not held here: a tool function called directly (`traen.app.tools`, in the scope the test enters),
    a module reached only by a string (a uvicorn factory path), and the server reached through
    `traen/`'s own imports, which are not followed: the commands that reach it set the mode themselves
    (`serve`; `tool`, which runs `/mcp`'s handler; `sync`, `doctor`, the db replays).
    """
    directory = tests_dir if tests_dir is not None else _paths.ROOT / "tests" / "traen"
    conftest = directory / "conftest.py"
    folders = _fail_closed_dirs(conftest) if conftest.is_file() else None
    if not folders:
        return CheckResult(
            "fail-closed-tests",
            False,
            f"{conftest} assigns no FAIL_CLOSED_DIRS tuple, the folders whose tests run fail-closed: "
            "point this check at where the suite now decides its tenancy mode.",
        )
    seen: dict[Path, str | None] = {}
    offences: list[str] = []
    for path in sorted(directory.rglob("test_*.py")):
        rel = path.relative_to(directory)
        if "__pycache__" in rel.parts or rel.parts[0] in folders:
            continue
        tree = parsed(path)
        if any(isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark"
                                                    for t in node.targets)
               and any(_is_fail_closed_mark(n) for n in walked(node.value)) for node in tree.body):
            continue
        name = rel.as_posix()
        above = [directory.joinpath(*rel.parts[:depth], "conftest.py") for depth in range(len(rel.parts))]
        reached = next(((c, via) for c in above if c.is_file() and (via := _server_route(directory, c, seen))),
                       None)
        if reached is not None:
            offences.append(f"  - {name}: under {reached[0].relative_to(directory).as_posix()}, where "
                            f"{reached[1]} (mark the module)")
            continue
        bound = _bindings(tree)
        module_wide: list[str] = []
        unmarked: list[str] = []
        for top in tree.body:
            for statement, marks in _runs_in(top, []):
                via = _reach(directory, statement, path, bound, seen)
                if via is None:
                    continue
                if not _is_test(statement):
                    module_wide.append(f"  - {name}: {via}, outside a test (mark the module)")
                elif not any(_is_fail_closed_mark(d) for d in [*marks, *statement.decorator_list]):
                    unmarked.append(f"  - {name}:{statement.lineno}: {statement.name} ({via})")
        offences += module_wide[:1] or unmarked  # the module's mark covers its every test
    if offences:
        return CheckResult(
            "fail-closed-tests",
            False,
            "These tests can reach the server (its app, routes, /mcp handler or jobs) in the suite's "
            "default tenancy mode, where an unscoped read or write falls back to the default athlete. "
            "Production runs the server fail-closed, so such a path errors there and passes here. Mark "
            "the module (pytestmark = pytest.mark.fail_closed) or the test (@pytest.mark.fail_closed), or "
            f"move it under one of {', '.join(folders)}, and name the athlete in its own seeding:\n"
            + "\n".join(offences),
        )
    return CheckResult(
        "fail-closed-tests",
        True,
        f"Every test that can reach the server runs fail-closed: under {', '.join(folders)}, or marked.",
    )
