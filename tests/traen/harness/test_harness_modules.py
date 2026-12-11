"""The harness as modules (WP28): one import path, a registry, and one paths module.

`scripts/harness/check_repo.py` is only the entry point; the checks live in the modules
beside it, each imported as `scripts.harness.<module>` by the entry and the tests alike.
These tests hold the four things the split could break without a check failing:

- each harness file is loaded as exactly ONE module object (a second copy under a bare name
  would hold its own `ROOT`, and a test patching one copy would not reach the other);
- every module imports only the standard library at module level, because the merge gate
  runs `--only alembic-single-head` with nothing but `alembic` installed;
- each registry id is the name its check's result carries, and `main` runs any id alone;
- `scratch_tree` redirects every check module: one planted offender per module fails a guard
  called with no argument, so the guard read the copy.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from scripts.harness import (
    architecture,
    ci_infra,
    common,
    data_kept,
    domain_rules,
    gate,
    served_text,
    suite_checks,
    web_ui,
    worklog,
)

ROOT = Path(__file__).resolve().parents[3]
HARNESS = ROOT / "scripts" / "harness"

MODULES = sorted(p.stem for p in HARNESS.glob("*.py") if p.stem not in ("__init__", "check_repo"))


def _harness_modules_loaded() -> dict[str, str]:
    """Every loaded module whose file is under `scripts/harness/`, by module name."""
    return {
        name: Path(module.__file__).resolve().as_posix()
        for name, module in list(sys.modules.items())
        if getattr(module, "__file__", None) and Path(module.__file__).resolve().parent == HARNESS.resolve()
    }


def test_the_modules_are_the_eleven_of_the_map_beside_the_entry():
    assert MODULES == [
        "architecture", "ci_infra", "common", "data_kept", "domain_rules", "gate", "paths",
        "served_text", "suite_checks", "web_ui", "worklog",
    ]


def test_each_harness_file_is_one_module_in_the_suite():
    loaded = _harness_modules_loaded()
    assert set(loaded) == {"scripts.harness"} | {f"scripts.harness.{m}" for m in MODULES}, sorted(loaded)


def test_each_harness_file_is_one_module_under_the_entry_script():
    """Run the entry as Python runs it (its folder first on sys.path) and list what loaded."""
    probe = textwrap.dedent(f"""
        import runpy, sys
        from pathlib import Path
        sys.argv = ["check_repo.py", "--list"]
        sys.path.insert(0, {str(HARNESS)!r})
        try:
            runpy.run_path({str(HARNESS / "check_repo.py")!r}, run_name="__main__")
        except SystemExit:
            pass
        here = Path({str(HARNESS)!r}).resolve()
        for name, module in sorted(sys.modules.items()):
            file = getattr(module, "__file__", None)
            if file and Path(file).resolve().parent == here:
                print("MODULE", name)
    """)
    out = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    names = sorted(line.split()[1] for line in out.splitlines() if line.startswith("MODULE "))
    assert names == sorted({"scripts.harness"} | {f"scripts.harness.{m}" for m in MODULES}), names


@pytest.mark.parametrize("module", ["check_repo", *MODULES])
def test_a_harness_module_imports_only_the_standard_library_at_module_level(module):
    tree = ast.parse((HARNESS / f"{module}.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Import):
            roots = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.module == "scripts.harness" or node.module.startswith("scripts.harness.")):
                continue
            roots = [(node.module or "").split(".")[0]]
        else:
            continue
        for root in roots:
            assert root in sys.stdlib_module_names or root == "__future__", f"{module}.py imports {root}"


def test_a_harness_module_reads_the_paths_by_attribute():
    """`from scripts.harness.paths import ROOT` would hold a binding `scratch_tree` cannot reach."""
    for module in ["check_repo", *MODULES]:
        for node in ast.walk(ast.parse((HARNESS / f"{module}.py").read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                assert node.module != "scripts.harness.paths", f"{module}.py binds a path by name"
                assert node.level == 0, f"{module}.py imports relatively"


def _emitted_names(fn) -> set[str]:
    """The first argument of every `CheckResult(...)` (and `_run`/`_run_streamed`, and the model jobs'
    shared `_model_job_fence`) in the function."""
    source = Path(sys.modules[fn.__module__].__file__).read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == fn.__name__)
    firsts = [
        call.args[0] for call in ast.walk(node)
        if isinstance(call, ast.Call) and call.args
        and getattr(call.func, "id", None) in ("CheckResult", "_run", "_run_streamed", "_model_job_fence")
    ]
    # A check that names itself once (`name = "mcp-tool-budget"`) passes the variable.
    variables = {arg.id for arg in firsts if isinstance(arg, ast.Name)}
    assigned = {
        a.value.value for a in ast.walk(node)
        if isinstance(a, ast.Assign) and len(a.targets) == 1 and isinstance(a.targets[0], ast.Name)
        and a.targets[0].id in variables and isinstance(a.value, ast.Constant)
    }
    return {arg.value for arg in firsts if isinstance(arg, ast.Constant)} | assigned


def test_each_registry_id_is_the_name_its_check_emits():
    assert len(gate.REGISTRY) == len(gate.CHECKS), "two checks share an id"
    for check in gate.REGISTRY:
        assert _emitted_names(check.run) == {check.id}, check.id
        assert check.module == check.run.__module__.rsplit(".", 1)[-1]
        assert check.tier in ("both", "full")
    assert [c.id for c in gate.REGISTRY if c.tier == "full"] == ["pytest", "web-tests", "terraform-valid"]


#: Checks that land before what they read, registered once it exists (`typed-field-readers` was one,
#: from package 2's formats to its brief, P2-FORMATS-SPEC §8.2). Empty while none waits.
STAGED_CHECKS: set[str] = set()


def test_every_check_function_is_registered():
    defined = {
        f"{module}.{node.name}" for module in MODULES
        for node in ast.parse((HARNESS / f"{module}.py").read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("check_")
    }
    registered = {f"{c.module}.{c.run.__name__}" for c in gate.REGISTRY if c.run.__name__.startswith("check_")}
    assert STAGED_CHECKS <= defined and not STAGED_CHECKS & registered
    assert registered == defined - STAGED_CHECKS


def _main(monkeypatch, capsys, *args: str) -> tuple[int, str]:
    monkeypatch.setattr(sys, "argv", ["check_repo.py", *args])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("HARNESS_REPORT", raising=False)
    code = gate.main()
    return code, capsys.readouterr().out


def test_list_prints_every_check_in_order_with_its_tier_and_module(monkeypatch, capsys):
    code, out = _main(monkeypatch, capsys, "--list")
    assert code == 0
    assert out.splitlines() == [f"{c.id}\t{c.tier}\t{c.module}" for c in gate.REGISTRY]


def test_only_runs_one_known_check(monkeypatch, capsys):
    code, out = _main(monkeypatch, capsys, "--only", "alembic-single-head")
    assert code == 0
    assert "[PASS] alembic-single-head" in out and out.count("[PASS]") == 1


def test_only_refuses_an_unknown_check(monkeypatch, capsys):
    code, out = _main(monkeypatch, capsys, "--only", "no-such-check")
    assert code == 2 and "unknown check 'no-such-check'" in out and "[PASS]" not in out


def test_only_refuses_a_missing_name_and_runs_nothing(monkeypatch, capsys):
    code, out = _main(monkeypatch, capsys, "--only")
    assert code == 2 and "--only: expected one argument" in out and "[PASS]" not in out


def test_a_repeated_only_runs_each_check_named(monkeypatch, capsys):
    """The second `--only` was dropped without a word (round 2's survey, K-15)."""
    ran: list[str] = []
    _registry(monkeypatch, _fake(ran, "a"), _fake(ran, "b"), _fake(ran, "c"))
    code, out = _main(monkeypatch, capsys, "--only", "c", "--only", "a")
    assert code == 0 and ran == ["c", "a"] and "traen repo harness — only c, a" in out


@pytest.mark.parametrize("args", [("--fats",), ("--on", "a"), ("a",)], ids=["typo", "abbreviation", "positional"])
def test_an_unknown_argument_runs_nothing(monkeypatch, capsys, args):
    """A misspelled flag was ignored and the full tier ran, pytest and all (K-15)."""
    ran: list[str] = []
    _registry(monkeypatch, _fake(ran, "a"), _fake(ran, "suite", "full"))
    code, out = _main(monkeypatch, capsys, *args)
    assert code == 2 and f"unknown argument {args[0]!r}" in out and ran == []


# ── the run: cheap checks first, each verdict as it lands, `--skip` ──────────────


def test_the_cheap_checks_run_before_the_full_tier():
    """A guard's verdict must not wait for the twenty-minute suite: every tier-`both` check is
    registered (so runs) ahead of every tier-`full` one, and the head check ahead of pytest."""
    tiers = [check.tier for check in gate.REGISTRY]
    assert tiers == sorted(tiers, key=lambda tier: tier == "full")
    ids = [check.id for check in gate.REGISTRY]
    assert ids.index("alembic-single-head") < ids.index("pytest")


def _registry(monkeypatch, *checks: gate.Check) -> None:
    """Stand ``checks`` in for the registry."""
    monkeypatch.setattr(gate, "REGISTRY", checks)
    monkeypatch.setattr(gate, "CHECKS", {check.id: check for check in checks})


def _fake(ran: list[str], check_id: str, tier: str = "both", ok: bool = True, then=None) -> gate.Check:
    """A check that appends its id to ``ran``, calls ``then`` and passes (or fails) with a detail."""
    def run():
        ran.append(check_id)
        if then is not None:
            then()
        return common.CheckResult(check_id, ok, f"{check_id} detail")
    return gate.Check(check_id, run, tier, "test")


def test_each_verdict_prints_the_moment_its_check_finishes(monkeypatch, capsys):
    ran: list[str] = []
    seen: list[str] = []  # what the console held when the second check started
    _registry(monkeypatch, _fake(ran, "first", ok=False),
              _fake(ran, "second", then=lambda: seen.append(capsys.readouterr().out)))
    code, out = _main(monkeypatch, capsys)
    assert code == 1 and ran == ["first", "second"]
    printed_before_second = seen[0]
    assert re.search(r"^\[FAIL\] first \(\d+\.\ds\)$", printed_before_second, re.M)
    assert "    first detail" in printed_before_second  # a failure's detail, indented under it
    assert re.search(r"^\[PASS\] second \(\d+\.\ds\)$", out, re.M) and "second detail" not in out
    # The closing summary names the failure again and the timings, on the last lines.
    assert "2 check(s) in" in out and "the slowest:" in out
    assert out.rstrip().splitlines()[-1] == "FAIL - 1 check(s) failed: first"


def test_a_check_that_raises_is_a_failed_check_and_the_run_goes_on(monkeypatch, capsys):
    ran: list[str] = []

    def boom():
        raise KeyError("no such table")

    _registry(monkeypatch, gate.Check("raises", boom, "both", "test"), _fake(ran, "after"))
    code, out = _main(monkeypatch, capsys)
    assert code == 1 and ran == ["after"]
    assert "[FAIL] raises" in out and "the check raised KeyError" in out and "in boom" in out
    assert "[PASS] after" in out


def test_skip_runs_every_selected_check_but_the_skipped(monkeypatch, capsys):
    ran: list[str] = []
    _registry(monkeypatch, _fake(ran, "a"), _fake(ran, "b"), _fake(ran, "c"), _fake(ran, "suite", "full"))
    code, out = _main(monkeypatch, capsys, "--skip", "suite", "--skip", "b")
    assert code == 0 and ran == ["a", "c"]
    assert "traen repo harness — skipping suite, b" in out
    ran.clear()
    code, out = _main(monkeypatch, capsys, "--fast", "--skip", "a")
    assert code == 0 and ran == ["b", "c"]
    assert "— fast (ruff + guards, no pytest), skipping a" in out


@pytest.mark.parametrize(("args", "says"), [
    (("--skip", "no-such-check"), "--skip: unknown check 'no-such-check'"),
    (("--skip", "a", "--skip"), "--skip: expected one argument"),
    (("--skip", "--fast"), "--skip: expected one argument"),
    (("--only", "a", "--skip", "b"), "--only and --skip do not combine"),
])
def test_skip_refuses_what_it_cannot_mean_and_runs_nothing(monkeypatch, capsys, args, says):
    ran: list[str] = []
    _registry(monkeypatch, _fake(ran, "a"), _fake(ran, "b"))
    code, out = _main(monkeypatch, capsys, *args)
    assert code == 2 and says in out and ran == [] and "[PASS]" not in out


# ── scratch_tree reaches every check module: one planted offender each ───────────
#
# Each guard below is called with NO argument, so it reads `paths.ROOT`; the plant is only
# in the scratch copy, so a failure naming it proves the guard read the copy.

PLANTS = [
    ("architecture", "traen/_wp28_offender.py",
     "from traen.db.models import ThresholdAnchorCandidate\n\nROW = ThresholdAnchorCandidate\n",
     architecture.check_threshold_pipeline),
    ("domain_rules", "traen/analytics/audit/_wp28_offender.py", "acwr = 1.3\n",
     domain_rules.check_audit_has_no_acwr),
    ("served_text", "traen/app/tools/_wp28_offender.py", "def f(write):\n    return write(author=\"mcp\")\n",
     served_text.check_write_authors),
    ("ci_infra", "alembic/versions/_wp28_offender.py", "import numpy\n", ci_infra.check_migration_module_imports),
    ("suite_checks", "tests/traen/test_wp28_offender.py",
     "from sqlalchemy import select\n\n\ndef test_x(s, T):\n    rows = s.execute(select(T)).all()\n"
     "    assert rows[0]\n", suite_checks.check_unordered_positional_reads),
    ("web_ui", "traen/pages/dashboard/_wp28_offender.py", "def f(n):\n    return f\"{n} session(s)\"\n",
     web_ui.check_ui_copy_plurals),
    ("worklog", "WORKLOG.md", "x" * (worklog.WORKLOG_CAP_BYTES + 1), worklog.check_worklog_size),
]


@pytest.mark.parametrize(("module", "rel", "source", "check"), PLANTS, ids=[p[0] for p in PLANTS])
def test_a_plant_in_the_scratch_tree_fails_a_guard_of_each_module(scratch_tree, module, rel, source, check):
    assert check.__module__ == f"scripts.harness.{module}"
    assert check().ok, f"{check.__name__} must pass on the scratch copy before the plant"
    (scratch_tree / rel).write_text(source, encoding="utf-8")
    result = check()
    assert not result.ok and Path(rel).name in result.detail, result.detail
    # The real tree is untouched: a new file is absent there, an existing one (WORKLOG.md) differs.
    assert not (ROOT / rel).exists() or (ROOT / rel).read_text(encoding="utf-8") != source


def test_a_change_in_the_scratch_tree_fails_the_data_kept_guard(scratch_tree):
    """`data_kept`'s guards walk `traen/` for deletes; the completion claim reads one module."""
    manual = scratch_tree / "traen" / "sync" / "manual.py"
    text = manual.read_text(encoding="utf-8")
    assert data_kept.check_completion_claim().ok
    assert "on_conflict_do_nothing" in text
    manual.write_text(text.replace("on_conflict_do_nothing", "on_conflict_do_update"), encoding="utf-8")
    assert not data_kept.check_completion_claim().ok
