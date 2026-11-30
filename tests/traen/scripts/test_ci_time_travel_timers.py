"""The time-travel canary deselects every test that waits for a Postgres-side timer.

time-travel.yml starts Postgres under libfaketime, which intercepts ``timer_settime``:
the server's timers never fire there, so a ``lock_timeout`` or ``statement_timeout`` a
test expects to trip waits until pytest-timeout kills it at 300 s (verified 2026-09-24;
the canary went red on 2026-10-17 for the second such test, from the MCP pivot's WP4
review, because nothing kept the workflow's ``--deselect`` list in step with the suite).

A test waits for a Postgres timer when, inside a ``with pytest.raises(...)`` block, it
sets ``lock_timeout`` or ``statement_timeout`` in SQL, or passes ``lock_timeout_s`` /
``statement_timeout_s`` to a lock helper; or when it shortens a bound the server enforces, the
plan writes' ``LOCK_WAIT`` or the call recorder's ``RECORD_TIMEOUT`` (``setattr(..., "LOCK_WAIT",
...)``, or by its dotted name, ``setattr("traen.db.scoped.LOCK_WAIT", ...)``), which only a test
of a wait running out does. The canary missed ``RECORD_TIMEOUT`` from 2026-11-29: the recorder's
held-lock test waited out its 6 s holder there on every run. Each such test must be on the canary's
``--deselect`` list, and every entry on that list must still name a test.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "time-travel.yml"
TIMER_WORDS = ("lock_timeout", "statement_timeout")
TIMER_KEYWORDS = {"lock_timeout_s", "statement_timeout_s"}
#: Bounds Postgres enforces as lock_timeout / statement_timeout, which a test shortens to see
#: them run out: the plan writes' lock wait (``db.scoped.LOCK_WAIT``) and the call recorder's
#: (``app.mcp.calls.RECORD_TIMEOUT``).
BOUNDS = {"LOCK_WAIT", "RECORD_TIMEOUT"}


def _is_pytest_raises(item: ast.withitem) -> bool:
    call = item.context_expr
    return (
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "raises"
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "pytest"
    )


def _sets_a_timer(node: ast.AST) -> bool:
    for inner in ast.walk(node):
        if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
            if any(word in inner.value for word in TIMER_WORDS):
                return True
        if isinstance(inner, ast.keyword) and inner.arg in TIMER_KEYWORDS:
            return True
    return False


def _names_the_bound(arg: ast.expr) -> bool:
    return isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.split(".")[-1] in BOUNDS


def _shortens_the_bound(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "setattr"
        and any(_names_the_bound(arg) for arg in node.args)
    )


def _waits_for_a_timer(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(func):
        if _shortens_the_bound(node):
            return True
        if isinstance(node, ast.With | ast.AsyncWith) and any(_is_pytest_raises(i) for i in node.items):
            if _sets_a_timer(node):
                return True
    return False


def timer_tests(root: Path) -> set[str]:
    """Node ids (``path::[Class::]test``) of the tests under ``root`` that wait for a
    Postgres-side timer, relative to the repository root."""
    found: set[str] = set()
    for path in sorted(root.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        rel = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        for top in tree.body:
            if isinstance(top, ast.FunctionDef | ast.AsyncFunctionDef) and top.name.startswith("test"):
                if _waits_for_a_timer(top):
                    found.add(f"{rel}::{top.name}")
            elif isinstance(top, ast.ClassDef) and top.name.startswith("Test"):
                for member in top.body:
                    if isinstance(member, ast.FunctionDef | ast.AsyncFunctionDef) and member.name.startswith("test"):
                        if _waits_for_a_timer(member):
                            found.add(f"{rel}::{top.name}::{member.name}")
    return found


def deselected() -> set[str]:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = doc["jobs"]["canary"]["steps"]
    suite = next(step for step in steps if step.get("id") == "suite")
    return set(re.findall(r"--deselect\s+(\S+)", suite["run"]))


def test_every_test_that_waits_for_a_postgres_timer_is_deselected_on_the_canary():
    missing = timer_tests(ROOT / "tests" / "traen") - deselected()
    assert not missing, (
        "these tests wait for a Postgres-side timer, which never fires under the canary's "
        f"libfaketime; add them to time-travel.yml's --deselect list: {sorted(missing)}"
    )


def test_every_deselected_test_still_exists():
    found = timer_tests(ROOT / "tests" / "traen")
    stale = deselected() - found
    assert not stale, f"time-travel.yml deselects tests that no longer wait for a timer: {sorted(stale)}"


def test_the_scan_sees_both_shapes_and_ignores_a_lock_held_without_contention(tmp_path):
    (tmp_path / "test_planted.py").write_text(
        "import pytest\n"
        "def test_sql_timer(session):\n"
        "    with pytest.raises(Exception), session_scope() as s:\n"
        "        s.execute(text(\"SET LOCAL lock_timeout = '300ms'\"))\n"
        "def test_helper_timer():\n"
        "    with pytest.raises(LockWaitTimeout):\n"
        "        with hold_advisory_lock(KEY, lock_timeout_s=1, what='x'):\n"
        "            pass\n"
        "class TestGroup:\n"
        "    def test_statement_timer(self):\n"
        "        with pytest.raises(OperationalError):\n"
        "            run(\"SET statement_timeout = 100\")\n"
        "def test_no_contention():\n"
        "    with hold_advisory_lock(KEY, lock_timeout_s=5, what='x'):\n"
        "        assert True\n"
        "def test_raises_without_a_timer():\n"
        "    with pytest.raises(ValueError):\n"
        "        int('x')\n"
        "def test_bound_shortened(monkeypatch):\n"
        "    monkeypatch.setattr(scoped, 'LOCK_WAIT', '300ms')\n"
        "def test_bound_shortened_by_its_dotted_name(monkeypatch):\n"
        "    monkeypatch.setattr('traen.db.scoped.LOCK_WAIT', '300ms')\n"
        "def test_record_bound_shortened(monkeypatch):\n"
        "    monkeypatch.setattr(calls, 'RECORD_TIMEOUT', '300ms')\n",
        encoding="utf-8",
    )
    assert timer_tests(tmp_path) == {
        "test_planted.py::test_sql_timer",
        "test_planted.py::test_helper_timer",
        "test_planted.py::TestGroup::test_statement_timer",
        "test_planted.py::test_bound_shortened",
        "test_planted.py::test_bound_shortened_by_its_dotted_name",
        "test_planted.py::test_record_bound_shortened",
    }
