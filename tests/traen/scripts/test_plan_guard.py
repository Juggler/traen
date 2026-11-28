"""The plan guard fails any plan that deletes or replaces a protected resource (SEC-009, TEST-004).

CI runs `scripts/infra/plan_guard.py` on `terraform show -json` of every plan before an
apply. A plan that would delete the database, a bucket, the registry or a secret must
stop there, whether Terraform calls it a delete or a replace. Creates, in-place updates,
no-ops and reads must pass, and so must a delete of a type that holds no data. The
fixtures below are trimmed `terraform show -json` documents: only the keys the guard
reads, plus a secret value in `before`/`after` that must never reach the output.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.infra import plan_guard

GUARD = Path(plan_guard.__file__)
SECRET = "s3cret-value-only-the-plan-holds"

DELETES = (["delete"], ["delete", "create"], ["create", "delete"])
BENIGN = (["create"], ["update"], ["no-op"], ["read"])


def _change(resource_type: str, actions: list[str], *, address: str | None = None, deposed: str | None = None) -> dict:
    change = {
        "address": address or f"{resource_type}.main",
        "mode": "data" if actions == ["read"] else "managed",
        "type": resource_type,
        "name": "main",
        "provider_name": "registry.terraform.io/scaleway/scaleway",
        "change": {
            "actions": actions,
            "before": None if actions == ["create"] else {"password": SECRET},
            "after": None if actions == ["delete"] else {"password": SECRET},
            "after_unknown": {},
        },
    }
    if deposed:
        change["deposed"] = deposed
    return change


def _plan(*changes: dict) -> dict:
    plan: dict = {
        "format_version": "1.2",
        "terraform_version": "1.10.5",
        "planned_values": {"root_module": {}},
        "configuration": {},
    }
    if changes:  # Terraform omits resource_changes when there are none
        plan["resource_changes"] = list(changes)
    return plan


def _guard(tmp_path: Path, plan: object, capsys) -> tuple[int, str, str]:
    path = tmp_path / "plan.json"
    path.write_text(plan if isinstance(plan, str) else json.dumps(plan), encoding="utf-8")
    code = plan_guard.main([str(path)])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_protected_types_are_the_stateful_six():
    """SEC-009 names them: the database instance, the database, the registry namespace,
    the secrets (and their versions, which hold the values) and the buckets."""
    assert plan_guard.PROTECTED_TYPES == {
        "scaleway_rdb_instance",
        "scaleway_rdb_database",
        "scaleway_registry_namespace",
        "scaleway_secret",
        "scaleway_secret_version",
        "scaleway_object_bucket",
    }


@pytest.mark.parametrize("actions", DELETES, ids=["delete", "replace", "replace-create-first"])
@pytest.mark.parametrize("resource_type", sorted(plan_guard.PROTECTED_TYPES))
def test_a_delete_or_replace_of_a_protected_type_fails(tmp_path, capsys, resource_type, actions):
    code, out, err = _guard(tmp_path, _plan(_change(resource_type, actions)), capsys)
    assert code == 1
    assert out.splitlines() == [f"{resource_type}.main: {', '.join(actions)}"]
    assert "refused" in err


@pytest.mark.parametrize("actions", BENIGN, ids=lambda a: a[0])
@pytest.mark.parametrize("resource_type", sorted(plan_guard.PROTECTED_TYPES))
def test_a_create_update_no_op_or_read_of_a_protected_type_passes(tmp_path, capsys, resource_type, actions):
    code, out, err = _guard(tmp_path, _plan(_change(resource_type, actions)), capsys)
    assert code == 0 and err == ""
    assert out.startswith("plan guard: passed - 1 resource change") and out.count("\n") == 1


@pytest.mark.parametrize("actions", DELETES, ids=["delete", "replace", "replace-create-first"])
@pytest.mark.parametrize("resource_type", ["scaleway_container", "scaleway_job_definition", "scaleway_cockpit_token"])
def test_a_delete_of_an_unprotected_type_passes(tmp_path, capsys, resource_type, actions):
    """A container or a Job definition holds no data; the next apply recreates it."""
    code, out, _ = _guard(tmp_path, _plan(_change(resource_type, actions)), capsys)
    assert code == 0 and "passed" in out


def test_only_the_offenders_are_printed_and_never_a_value(tmp_path, capsys):
    plan = _plan(
        _change("scaleway_container", ["delete", "create"], address="scaleway_container.app"),
        _change("scaleway_secret", ["delete", "create"], address='scaleway_secret.app["SESSION_SECRET"]'),
        _change("scaleway_rdb_instance", ["no-op"], address="module.data.scaleway_rdb_instance.main"),
        _change("scaleway_rdb_database", ["delete"], address="module.data.scaleway_rdb_database.traen"),
    )
    code, out, err = _guard(tmp_path, plan, capsys)
    assert code == 1
    assert out.splitlines() == [
        'scaleway_secret.app["SESSION_SECRET"]: delete, create',
        "module.data.scaleway_rdb_database.traen: delete",
    ]
    assert "2 protected resources" in err
    assert SECRET not in out + err and "password" not in out + err


def test_a_passing_plan_prints_one_summary_line_and_no_value(tmp_path, capsys):
    plan = _plan(
        _change("scaleway_rdb_instance", ["no-op"]),
        _change("scaleway_container", ["update"], address="scaleway_container.app"),
        _change("scaleway_container", ["delete", "create"], address="scaleway_container.old"),
        _change("scaleway_secret_version", ["create"], address="scaleway_secret_version.app"),
    )
    code, out, err = _guard(tmp_path, plan, capsys)
    assert (code, err) == (0, "")
    assert out == (
        "plan guard: passed - 4 resource changes (create 1, no-op 1, replace 1, update 1); "
        "none deletes or replaces a protected resource\n"
    )
    assert SECRET not in out


def test_a_deposed_protected_object_being_deleted_fails(tmp_path, capsys):
    """A failed create-before-destroy leaves the old object deposed; its cleanup is a
    delete of the real thing."""
    plan = _plan(_change("scaleway_rdb_instance", ["delete"], deposed="a1b2c3d4"))
    code, out, _ = _guard(tmp_path, plan, capsys)
    assert code == 1 and out.splitlines() == ["scaleway_rdb_instance.main (deposed): delete"]


def test_forget_is_not_a_delete(tmp_path, capsys):
    """A `removed` block with `destroy = false` leaves the object running."""
    code, out, _ = _guard(tmp_path, _plan(_change("scaleway_rdb_instance", ["forget"])), capsys)
    assert code == 0 and "forget 1" in out


def test_a_plan_with_no_changes_passes(tmp_path, capsys):
    code, out, _ = _guard(tmp_path, _plan(), capsys)
    assert code == 0 and out.startswith("plan guard: passed - 0 resource changes;")


@pytest.mark.parametrize(
    "document",
    [
        "",
        "{not json",
        "[]",
        json.dumps({"format_version": "1.0", "values": {"root_module": {}}}),  # a state, not a plan
        json.dumps({**_plan(), "resource_changes": {"scaleway_rdb_instance.main": "delete"}}),
        json.dumps(_plan({"address": "scaleway_rdb_instance.main", "type": "scaleway_rdb_instance"})),
        json.dumps(_plan({"address": "x", "type": "scaleway_rdb_instance", "change": {"actions": "delete"}})),
        json.dumps(_plan("scaleway_rdb_instance.main")),
    ],
    ids=["empty", "invalid", "a-list", "a-state", "changes-not-a-list", "no-actions", "actions-not-a-list",
         "change-not-an-object"],
)
def test_a_document_that_is_not_a_readable_plan_fails(tmp_path, capsys, document):
    """Passing what it could not read would vouch for a plan nobody checked."""
    code, out, err = _guard(tmp_path, document, capsys)
    assert code == 1 and out == "" and "cannot read" in err


def test_a_missing_file_fails(tmp_path, capsys):
    assert plan_guard.main([str(tmp_path / "absent.json")]) == 1
    assert "cannot read" in capsys.readouterr().err


def test_the_command_line_is_what_ci_runs(tmp_path):
    """The exit code is the gate, so drive the script the way the workflow does."""
    refused = tmp_path / "refused.json"
    refused.write_text(json.dumps(_plan(_change("scaleway_object_bucket", ["delete"]))), encoding="utf-8")
    passed = tmp_path / "passed.json"
    passed.write_text(json.dumps(_plan(_change("scaleway_object_bucket", ["update"]))), encoding="utf-8")

    def run(path: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(GUARD), str(path)], capture_output=True, text=True, timeout=60, check=False,
        )

    no = run(refused)
    assert no.returncode == 1 and no.stdout.strip() == "scaleway_object_bucket.main: delete"
    yes = run(passed)
    assert yes.returncode == 0 and yes.stdout.startswith("plan guard: passed")
