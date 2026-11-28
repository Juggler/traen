"""infra.yml applies Terraform on a push that changes what the plan reads, and on nothing else.

The trigger was the whole `infra/scaleway/**` folder, so a README edit ran a production plan and
apply. It now lists the Terraform sources, the provider lock, the plan guard and the workflow.
GitHub matches `paths` like the `gate` filter's globs (`**` spans folders, zero included).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.traen.scripts.test_ci_gate_filter import _glob

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "infra.yml"


def _applies(path: str) -> bool:
    paths = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]["push"]["paths"]
    return any(_glob(pattern).match(path) for pattern in paths)


@pytest.mark.parametrize("path", [
    "infra/scaleway/app.tf", "infra/scaleway/modules/x/main.tf", "infra/scaleway/.terraform.lock.hcl",
    "scripts/infra/plan_guard.py", ".github/workflows/infra.yml",
])
def test_a_change_the_plan_reads_applies(path):
    assert _applies(path)


@pytest.mark.parametrize("path", [
    "infra/scaleway/README.md", "infra/scaleway/tf.sh", "infra/garmin-token-freshener/x.ts",
])
def test_a_change_the_plan_does_not_read_does_not_apply(path):
    assert not _applies(path)
