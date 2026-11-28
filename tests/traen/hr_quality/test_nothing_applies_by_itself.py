"""Nothing in traen applies or withdraws a correction except the operator command (WP47 PR 1).

The model job is PR 2 and switching it on is PR 4: until then the only callers of ``apply_correction`` and
``withdraw_correction`` under ``traen/`` are the command module that wires them to the operator (and the
service that defines them). Read by the AST over the served tree. The registry has exactly one entry.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CALLERS_ALLOWED = {"traen/commands/corrections.py", "traen/hr_quality/service.py", "traen/hr_quality/registry.py"}


def test_only_the_operator_command_calls_apply_and_withdraw():
    offenders = []
    for path in sorted((ROOT / "traen").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Call):
                func = node.func
                names.append(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None))
            if isinstance(node, ast.ImportFrom):
                names += [alias.name for alias in node.names]
            if {"apply_correction", "withdraw_correction"} & set(names) and rel not in CALLERS_ALLOWED:
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == []
    assert (ROOT / "traen/commands/corrections.py").exists()


def test_the_registry_holds_one_finding_type():
    from traen.hr_quality.layer import CorrectionMethod
    from traen.hr_quality.registry import FINDING_TYPES, FindingType

    assert list(FINDING_TYPES) == [FindingType.HR_STRETCH]
    entry = FINDING_TYPES[FindingType.HR_STRETCH]
    # the drift-aware estimate is not a plan yet: the choice between the estimates follows the holdout
    assert entry.plans == (CorrectionMethod.ESTIMATE_SAME_OUTPUT, CorrectionMethod.NO_READING)
    assert callable(entry.detect) and callable(entry.apply) and callable(entry.undo)


def test_nothing_reaches_apply_through_the_registry():
    """A call through ``FINDING_TYPES[...].apply`` would not name ``apply_correction``: no module but the
    registry itself names the registry."""
    offenders = []
    for path in sorted((ROOT / "traen").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel != "traen/hr_quality/registry.py" and "FINDING_TYPES" in path.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert offenders == []
