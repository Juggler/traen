"""Plan YAML parsing: text → Pydantic models with agent-readable errors.

YAML is the plan's *interchange* format — authoring artifacts, `plan put-*`
input, test fixtures — while the Postgres plan tables are the only store.
This module owns the YAML→model boundary; `traen.plan.loader` owns the
store→model boundary. Both raise `PlanLoadError` with field-path messages.

The boundary is also where a **duplicate mapping key** is refused. PyYAML's
loaders build a plain dict, so a repeated key keeps the last value and drops
the earlier one before any schema ever runs — Pydantic cannot recover a value
that no longer exists (issue #224). YAML 1.2.2 requires mapping keys to be
unique, so the answer is a refusal, not a pick.
"""

from __future__ import annotations

import math

import yaml
from pydantic import ValidationError
from yaml.constructor import ConstructorError
from yaml.nodes import Node

from traen.schemas.yaml_keys import InputLoader


class PlanYamlLoader(InputLoader):
    """`yaml.SafeLoader` for a session's YAML as a tool takes it.

    A **subclass**, deliberately: the rules belong to the plan interchange
    boundary, not to every YAML reader in the process. Patching
    `yaml.SafeLoader` (or `yaml.constructor.SafeConstructor`) would silently
    re-aim standing-commitment declarations and the harness's own workflow reads at a stricter rule they never asked
    for. Nothing here registers a constructor or a resolver, so
    `yaml.SafeLoader` keeps the exact behaviour it has today — including
    `yaml.safe_load`, which still collapses duplicates for every other caller.

    The rules are :class:`traen.schemas.yaml_keys.InputLoader`'s, shared with the
    plan store's item loader: no repeated key, no anchor, alias or merge key, no
    string that cannot be stored, no value that cannot be read as its type. It
    adds one: no number that is not finite, which jsonb refuses by quoting the
    session's text into the database's log.

    Everything else the safe loader refuses, it still refuses: arbitrary Python
    tags have no constructor here either.
    """

    def construct_object(self, node: Node, deep: bool = False) -> object:  # type: ignore[override]
        value = super().construct_object(node, deep=deep)
        if isinstance(value, float) and not math.isfinite(value):
            raise ConstructorError(None, None, "a number must be finite", node.start_mark)
        return value


class PlanLoadError(Exception):
    """A plan/week source cannot be parsed or validated.

    The message is always concise and agent-readable:
      - the source (file path, or the stored week or season plan)
      - for YAML syntax errors: line and column from the parser
      - for Pydantic validation errors: field path and reason per error
    """


def pydantic_error_message(source: str, exc: ValidationError) -> str:
    """Format a ValidationError as `source: field.path: reason` lines."""
    lines = [f"plan load error [{source}]:"]
    for error in exc.errors():
        loc_parts: list[str] = []
        for part in error["loc"]:
            if isinstance(part, int):
                loc_parts.append(f"[{part}]")
            else:
                loc_parts.append(f".{part}" if loc_parts else str(part))
        lines.append(f"  {''.join(loc_parts)}: {error['msg']}")
    return "\n".join(lines)


def yaml_load_text(text: str, *, source: str) -> object:
    """Parse YAML text; raise PlanLoadError with line/col on a malformed source.

    ``PlanYamlLoader`` rather than ``yaml.safe_load``: same safe constructor,
    plus the input rules (``traen.schemas.yaml_keys``). A duplicate key is reported the
    way a syntax error is — source, line and column, naming the key — because to
    the author it is the same kind of mistake: the file does not say what it
    looks like it says.
    """
    try:
        return yaml.load(text, Loader=PlanYamlLoader)
    except RecursionError:
        raise PlanLoadError(f"plan load error [{source}]:\n  the YAML is nested too deeply") from None
    except (ValueError, OverflowError):  # PyYAML's scanner, on an escape or a version past its range
        raise PlanLoadError(f"plan load error [{source}]:\n  an escape or a directive is out of range") from None
    except yaml.YAMLError as exc:
        if hasattr(exc, "problem_mark") and exc.problem_mark is not None:  # type: ignore[union-attr]
            mark = exc.problem_mark  # type: ignore[union-attr]
            problem = getattr(exc, "problem", str(exc))
            raise PlanLoadError(
                f"plan load error [{source} line {mark.line + 1}, col {mark.column + 1}]:\n  {problem}"
            ) from exc
        raise PlanLoadError(f"plan load error [{source}]:\n  {exc}") from exc


