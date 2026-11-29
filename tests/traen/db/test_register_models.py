"""``register_models`` must import EVERY model module, so ``Base.metadata`` is the whole schema.

SQLAlchemy registers a table on the shared ``Base.metadata`` only when the module
declaring it is imported. ``register_models`` keeps an explicit import list for that
(Alembic's ``env.py`` and ``tests/traen/db/test_head_schema.py`` read the metadata it
fills), and the list drifted: gap 9 recorded ``capability_observations``,
``llm_cost_events`` and ``decisions`` as missing, and gap 11 then hit it, a bootstrap
dying on ``plan_revisions.athlete_id -> capability_target_assessments``
(``NoReferencedTableError``), because the ORM carries cross-module foreign keys and a
metadata missing one side of one cannot be sorted.

Why the suite would never notice: by the time a test reads the metadata, collection has
imported the missing modules transitively, so inside the pytest process the metadata
is complete for the wrong reason. These tests therefore run the registration in a
FRESH interpreter, and derive both sides programmatically — the registered set from
``Base.metadata`` after ``register_models()``, the declared set from the
``__tablename__`` assignments and the bare ``Table("<name>", ...)`` calls in every
``traen/db/*.py`` — so a future model module cannot be forgotten silently.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DB_PACKAGE = ROOT / "traen" / "db"

# Runs in a subprocess so nothing but ``register_models`` can have imported a model.
_FRESH_INTERPRETER_PROBE = r"""
import json
from traen.db.base import Base
from traen.db.session import register_models

before = sorted(Base.metadata.tables)
register_models()
after = sorted(Base.metadata.tables)
try:
    # What create_all runs first: the FK-dependency sort. A table referenced by a
    # foreign key but absent from the metadata raises NoReferencedTableError here,
    # with no database involved — gap 11's crash, reproduced exactly.
    list(Base.metadata.sorted_tables)
    fk_closure_error = None
except Exception as exc:  # noqa: BLE001 — reported verbatim to the assertion
    fk_closure_error = f"{type(exc).__name__}: {exc}"
print(json.dumps({"before": before, "after": after, "fk_closure_error": fk_closure_error}))
"""


def _declared_tablenames() -> dict[str, str]:
    """``{table name: declaring module path}`` for every ``__tablename__`` and every bare
    ``Table("<name>", ...)`` under traen/db."""
    declared: dict[str, str] = {}
    for path in sorted(DB_PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and (getattr(node.func, "id", None) == "Table" or getattr(node.func, "attr", None) == "Table")
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                declared[node.args[0].value] = path.relative_to(ROOT).as_posix()
                continue
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == "__tablename__"
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                ):
                    declared[stmt.value.value] = path.relative_to(ROOT).as_posix()
    return declared


def _register_in_a_fresh_interpreter() -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    completed = subprocess.run(
        [sys.executable, "-c", _FRESH_INTERPRETER_PROBE],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_declared_side_is_derived_not_hand_listed():
    """Guard the guard: the AST scan must actually see the models, or the equality
    below would be an empty-set tautology."""
    declared = _declared_tablenames()
    assert "plan_revisions" in declared and declared["plan_revisions"] == "traen/db/coach_models.py"
    assert "capability_observations" not in declared  # dropped by c07893e12031 (WP32)
    assert "llm_cost_events" in declared
    assert "athletes" in declared  # identity.py declares tables too, not only *_models.py


def test_register_models_registers_every_declared_table_in_a_fresh_interpreter():
    declared = _declared_tablenames()
    probe = _register_in_a_fresh_interpreter()

    # The probe must start from a metadata nothing else populated, or it proves
    # nothing — importing ``traen.db.session`` alone registers no table.
    assert probe["before"] == [], probe["before"]

    registered = set(probe["after"])
    missing = {name: declared[name] for name in declared if name not in registered}
    assert not missing, (
        "tables declared under traen/db/ but not registered by register_models(): "
        f"{missing} — add the declaring module to traen/db/session.py::register_models"
    )
    undeclared = registered - set(declared)
    assert not undeclared, f"tables registered from outside traen/db/: {undeclared}"


def test_the_registered_metadata_resolves_every_foreign_key():
    """The gap 11 failure itself: ``create_all`` sorts tables by FK dependency
    before it creates anything, and a referenced table the metadata never saw is
    ``NoReferencedTableError`` — in a fresh process, long before any SQL runs."""
    probe = _register_in_a_fresh_interpreter()
    assert probe["fk_closure_error"] is None, probe["fk_closure_error"]
