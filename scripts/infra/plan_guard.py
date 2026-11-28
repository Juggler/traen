"""Fail a Terraform plan that would delete or replace a stateful resource (m002, SEC-009).

    terraform show -json tfplan > plan.json
    python scripts/infra/plan_guard.py plan.json

It exits 0 with a one-line summary when no protected resource is deleted or replaced.
It exits 1 when one would be, printing each offender's address and actions and nothing
else. It also exits 1 when the file is not a plan it can read.

**What is protected, and why.** The six types in `PROTECTED_TYPES` hold what an apply
cannot recreate: the database instance and its database (athlete data), the bucket
(state or backups), the registry namespace (the images a rollback needs) and the Secret
Manager secrets and their versions (production credentials, copied once from Fly).
`prevent_destroy` on those resources stops Terraform itself, and this guard stops CI
before an apply runs. A deleted container or Job definition is recreated by the next
apply, so those pass.

**Replace counts as delete.** Terraform plans a replacement as `["delete", "create"]`,
or `["create", "delete"]` under `create_before_destroy`. Either way the old object is
destroyed, so `delete` among the actions is the one test for both. A deposed object
being cleaned up is a delete too. A `forget` is not: a `removed` block with
`destroy = false` takes the object out of the state and leaves it running.

**Only addresses and actions are printed.** A plan carries every attribute before and
after, including the container's secret environment, and a CI log has more readers
than the state bucket.

**A file it cannot read fails.** A guard that passes what it could not read vouches for
a plan nobody checked. `resource_changes` is absent from a plan with nothing in it, so
that passes. A document without `planned_values` (a state file, an error message, an
empty file) is not a plan.

Tests: `tests/traen/scripts/test_plan_guard.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

#: The Scaleway resource types a plan may never delete or replace.
PROTECTED_TYPES = frozenset({
    "scaleway_rdb_instance",
    "scaleway_rdb_database",
    "scaleway_registry_namespace",
    "scaleway_secret",
    "scaleway_secret_version",
    "scaleway_object_bucket",
})


class PlanError(ValueError):
    """The document is not a `terraform show -json` plan this guard can read."""


def resource_changes(plan: object) -> list[dict]:
    """The plan's resource changes, each checked to carry an address, a type and actions."""
    if not isinstance(plan, dict) or "planned_values" not in plan:
        raise PlanError("not a `terraform show -json` plan (it has no planned_values)")
    changes = plan.get("resource_changes", [])
    if not isinstance(changes, list):
        raise PlanError("resource_changes is not a list")
    for change in changes:
        if not isinstance(change, dict):
            raise PlanError("a resource change is not an object")
        body = change.get("change")
        actions = body.get("actions") if isinstance(body, dict) else None
        if not (
            isinstance(change.get("address"), str)
            and isinstance(change.get("type"), str)
            and isinstance(actions, list)
            and all(isinstance(action, str) for action in actions)
        ):
            raise PlanError("a resource change has no address, type or list of actions")
    return changes


def offenders(changes: list[dict]) -> list[str]:
    """`address: actions` for each protected resource the plan deletes or replaces."""
    lines = []
    for change in changes:
        actions = change["change"]["actions"]
        if change["type"] in PROTECTED_TYPES and "delete" in actions:
            deposed = " (deposed)" if change.get("deposed") else ""
            lines.append(f"{change['address']}{deposed}: {', '.join(actions)}")
    return lines


def _kind(actions: list[str]) -> str:
    if "delete" in actions and "create" in actions:
        return "replace"
    return "+".join(actions) or "none"


def summary(changes: list[dict]) -> str:
    """One line: how many changes of each kind, and that none touches a protected resource."""
    counts = Counter(_kind(change["change"]["actions"]) for change in changes)
    kinds = ", ".join(f"{kind} {count}" for kind, count in sorted(counts.items()))
    noun = "change" if len(changes) == 1 else "changes"
    detail = f" ({kinds})" if kinds else ""
    return f"plan guard: passed - {len(changes)} resource {noun}{detail}; none deletes or replaces a protected resource"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Fail a Terraform plan that deletes or replaces a protected resource.",
    )
    ap.add_argument("plan", type=Path, help="the output of `terraform show -json <planfile>`")
    args = ap.parse_args(argv)
    try:
        changes = resource_changes(json.loads(args.plan.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:  # JSONDecodeError and PlanError are ValueErrors
        print(f"plan guard: refused - cannot read {args.plan} as a plan: {exc}", file=sys.stderr)
        return 1
    found = offenders(changes)
    if not found:
        print(summary(changes))
        return 0
    for line in found:
        print(line)
    noun = "resource" if len(found) == 1 else "resources"
    print(
        f"plan guard: refused - {len(found)} protected {noun} would be deleted or replaced "
        "(PROTECTED_TYPES in scripts/infra/plan_guard.py)",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
