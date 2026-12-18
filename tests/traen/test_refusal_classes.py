"""Every deliberate refusal is a ``traen.refusal.Refused`` that carries a code.

The call recorder (``traen.app.mcp.calls.outcome_of``) and the REST answers (``traen.app.refusals``) read
the class and the code alone: a refusal raised as a bare ``ValueError`` or ``RuntimeError`` would count
as an error and carry no code. Two guards hold it:

- every exception the tool modules and the plan writers raise (:data:`SCOPE`) is a ``Refused``: the class
  a ``raise`` names, or the class its call's function returns (``refused``, ``refuse``). Elsewhere in the
  core a bare ``raise ValueError`` marks a bug, and is an error;
- every ``Refused`` class in traen has a code the call record can hold (``REFUSAL_CODE_PATTERN``); a code
  a raise names is held to it by the harness check ``refusal-codes``.
"""

from __future__ import annotations

import ast
import builtins
import importlib
import pkgutil
import re
from pathlib import Path

import traen
from traen.db.tool_call_models import REFUSAL_CODE_PATTERN
from traen.refusal import Refused

ROOT = Path(traen.__file__).resolve().parent.parent
#: The tool modules and the session and item writers.
SCOPE = ("traen/app/tools", "traen/coach/write", "traen/coach/items")


def _imported(tree: ast.AST) -> dict[str, tuple[str, str | None]]:
    """Every name an import binds anywhere in the module (a tool imports lazily, in its body)."""
    names: dict[str, tuple[str, str | None]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names |= {(a.asname or a.name): (node.module, a.name) for a in node.names}
        elif isinstance(node, ast.Import):
            names |= {
                (a.asname or a.name.split(".")[0]): (a.name if a.asname else a.name.split(".")[0], None)
                for a in node.names
            }
    return names


def _resolved(dotted: str, namespace: dict, imported: dict[str, tuple[str, str | None]]) -> object:
    head, *rest = dotted.split(".")
    if head in namespace:
        found = namespace[head]
    elif head in imported:
        module, attr = imported[head]
        found = importlib.import_module(module)
        found = getattr(found, attr) if attr else found
    else:
        found = getattr(builtins, head)
    for part in rest:
        found = getattr(found, part)
    return found


def _a_refusal(raised: object) -> bool:
    """A ``Refused`` class, or a function annotated to return one."""
    if isinstance(raised, type):
        return issubclass(raised, Refused)
    returned = getattr(raised, "__annotations__", {}).get("return")
    if isinstance(returned, str):
        returned = eval(returned, raised.__globals__)  # noqa: S307 — the module's own annotation
    return isinstance(returned, type) and issubclass(returned, Refused)


def unrefused_raises(source: str, namespace: dict, where: str) -> list[str]:
    """Each ``raise X(...)`` in ``source`` whose ``X`` is not a refusal, resolved in ``namespace`` (the
    module's), then through the module's imports, then the builtins. A re-raise or a raise of a
    caught name is the exception it was, and is not judged here."""
    tree = ast.parse(source)
    imported = _imported(tree)
    return [
        f"{where}:{node.lineno} raises {ast.unparse(node.exc.func)}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Raise)
        and isinstance(node.exc, ast.Call)
        and not _a_refusal(_resolved(ast.unparse(node.exc.func), namespace, imported))
    ]


def test_the_tools_and_the_plan_writers_raise_only_refusals():
    offences, judged = [], 0
    for scope in SCOPE:
        for path in sorted((ROOT / scope).glob("*.py")):
            module = importlib.import_module(path.relative_to(ROOT).with_suffix("").as_posix().replace("/", "."))
            source = path.read_text(encoding="utf-8")
            judged += source.count("raise ")
            offences += unrefused_raises(source, vars(module), path.relative_to(ROOT).as_posix())
    assert judged > 100, "the modules were not found: the guard reads nothing"
    assert offences == [], "raise a traen.refusal.Refused (or a subclass) for a refusal:\n" + "\n".join(offences)


def test_a_bare_value_error_in_scope_fails_and_a_refusal_passes():
    plant = "def tool(sport):\n    raise ValueError(f'unknown sport {sport!r}')\n"
    near_miss = "from traen.refusal import Refused\n\ndef tool(sport):\n    raise Refused(f'unknown sport {sport!r}')\n"
    assert unrefused_raises(plant, {}, "plant.py") == ["plant.py:2 raises ValueError"]
    assert unrefused_raises(near_miss, {}, "near_miss.py") == []


def _refusal_classes() -> set[type[Refused]]:
    for found in pkgutil.walk_packages(traen.__path__, "traen."):
        importlib.import_module(found.name)
    pending, seen = [Refused], set()
    while pending:
        for sub in pending.pop().__subclasses__():
            if sub.__module__.startswith("traen.") and sub not in seen:
                seen.add(sub)
                pending.append(sub)
    return seen


def unfit_codes(classes) -> list[str]:
    return sorted(
        f"{c.__module__}.{c.__name__}: {c.code!r}" for c in classes if not re.fullmatch(REFUSAL_CODE_PATTERN, c.code)
    )


def test_every_refusal_class_carries_a_code_the_record_holds():
    classes = _refusal_classes()
    assert len(classes) > 20, "the refusal classes were not found"
    assert unfit_codes(classes | {Refused}) == []


def test_a_code_the_record_cannot_hold_fails_and_one_it_can_passes():
    class Planted(Refused):
        code = "no such code"

    class NearMiss(Refused):
        code = "NO_SUCH_CODE"

    assert unfit_codes({Planted, NearMiss}) == [f"{__name__}.Planted: 'no such code'"]
