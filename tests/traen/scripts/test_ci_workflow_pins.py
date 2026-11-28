"""The workflows run what the lock and their pins name, with a scoped token kept out of checkouts.

The `workflow-hardening` guard holds every third-party action to one reviewed commit
(it replaced a test that held `setup-uv` to one release after the restore drill drifted); the
auto-merge re-check installs the locked Alembic and ruff, not a bare `pip install alembic`; and every
`setup-uv` installs the uv the image builds with (a pinned action still installed the newest uv,
so a uv release could change CI's `uv sync --locked` with no commit here).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from scripts.harness import ci_infra

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"


def _locked_version(name: str) -> str:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return next(package["version"] for package in lock["package"] if package["name"] == name)


def _hardening(tmp_path: Path, **files: str):
    """Each keyword a workflow (``name.yml``, or ``name.yaml`` for ``name_yaml``) or ``action``."""
    for name, text in files.items():
        workflow = f"workflows/{name.removesuffix('_yaml')}.{'yaml' if name.endswith('_yaml') else 'yml'}"
        path = tmp_path / ".github" / ("actions/setup/action.yml" if name == "action" else workflow)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return ci_infra.check_workflow_hardening(tmp_path)


SHA_A, SHA_B = "a" * 40, "b" * 40
SCOPED = "permissions:\n  contents: read\njobs:\n  j:\n    steps:\n"


def test_the_real_workflows_are_hardened():
    result = ci_infra.check_workflow_hardening()
    assert result.ok, result.detail


def test_a_tag_a_bare_commit_or_two_commits_for_one_action_fail(tmp_path):
    result = _hardening(
        tmp_path,
        checks=SCOPED + f"      - uses: dorny/paths-filter@v3\n      - uses: astral-sh/setup-uv@{SHA_A}\n",
        action=f"runs:\n  steps:\n    - uses: docker/build-push-action@{SHA_A}  # v6.19.2\n",
        infra=SCOPED + f"      - uses: docker/build-push-action@{SHA_B}  # v6.19.1\n",
    )
    assert not result.ok
    assert "`dorny/paths-filter@v3` is not" in result.detail
    assert f"`astral-sh/setup-uv@{SHA_A}` is not" in result.detail
    assert "`docker/build-push-action` is pinned to 2 commits" in result.detail


def test_an_unscoped_workflow_or_a_checkout_that_keeps_its_token_fails(tmp_path):
    result = _hardening(
        tmp_path,
        checks="jobs:\n  j:\n    steps:\n      - run: true\n",
        infra=SCOPED + "      - uses: actions/checkout@v4\n",
    )
    assert not result.ok
    assert ".github/workflows/checks.yml declares no top-level `permissions:`" in result.detail
    assert ".github/workflows/infra.yml: a checkout keeps its token" in result.detail


def test_a_workflow_named_yaml_is_held_too(tmp_path):
    """GitHub runs `.yaml` as well as `.yml`; the guard read only `.yml` (round 2's survey, K-3)."""
    result = _hardening(
        tmp_path,
        checks=SCOPED + "      - run: true\n",
        release_yaml="jobs:\n  j:\n    steps:\n      - uses: actions/checkout@v4\n      - uses: some/action@v3\n",
    )
    assert not result.ok
    assert ".github/workflows/release.yaml declares no top-level `permissions:`" in result.detail
    assert ".github/workflows/release.yaml: a checkout keeps its token" in result.detail
    assert "`some/action@v3` is not" in result.detail


def test_paths_filter_on_a_shallow_token_less_checkout_fails(tmp_path):
    """The first push to main after #900: `changes` dropped its token on a depth-1 checkout, so
    paths-filter could not fetch the push's `before` and the run went red with nothing deployed."""
    checkout = "      - uses: actions/checkout@v4\n        with:\n          persist-credentials: false\n"
    filter_step = f"      - uses: dorny/paths-filter@{SHA_A}  # v3.0.4\n"
    shallow = _hardening(tmp_path / "shallow", checks=SCOPED + checkout + filter_step)
    assert not shallow.ok
    assert "job `j` runs paths-filter on a shallow checkout" in shallow.detail
    whole = _hardening(
        tmp_path / "whole", checks=SCOPED + checkout + "          fetch-depth: 0\n" + filter_step,
    )
    assert whole.ok, whole.detail


def test_github_s_own_and_local_actions_and_a_pinned_one_pass(tmp_path):
    result = _hardening(
        tmp_path,
        checks=SCOPED + (
            "      - uses: actions/checkout@v4\n        with:\n          persist-credentials: false\n"
            f"      - uses: ./.github/actions/setup-scw\n      - uses: hashicorp/setup-terraform@{SHA_A}  # v3.1.2\n"
        ),
        infra=SCOPED + f"      - uses: hashicorp/setup-terraform@{SHA_A} # v3.1.2\n",
    )
    assert result.ok, result.detail


def test_the_merge_gate_installs_the_locked_alembic_and_ruff():
    text = (WORKFLOWS / "auto-merge.yml").read_text(encoding="utf-8")
    installs = re.findall(r"pip install[^\n]*", text)
    assert installs, "auto-merge.yml no longer installs anything: drop this test with the step"
    for line in installs:
        assert f"alembic=={_locked_version('alembic')}" in line, line
        assert f"ruff=={_locked_version('ruff')}" in line, line


def test_every_setup_uv_installs_the_image_s_uv():
    import yaml

    (image_uv,) = re.findall(r"^COPY --from=ghcr\.io/astral-sh/uv:(\S+) ", (ROOT / "Dockerfile").read_text(
        encoding="utf-8"), flags=re.MULTILINE)
    steps = [
        (path.name, step)
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values()
        for step in job.get("steps") or []
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]
    assert len(steps) >= 4, "fewer setup-uv steps than the four this test was written for: re-read it"
    for name, step in steps:
        assert str((step.get("with") or {}).get("version")) == image_uv, name


def test_the_project_s_mcp_servers_run_a_pinned_release():
    """`.mcp.json` starts its servers with `npx -y` in every session that loads it: at `@latest`
    each session ran whatever npm served that moment, unreviewed. Raised by hand, like an action."""
    import json

    servers = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    npx = {name: server for name, server in servers.items() if server.get("command") == "npx"}
    assert npx, "no npx server left: drop this test"
    for name, server in npx.items():
        (package,) = [arg for arg in server["args"] if not arg.startswith("-")]
        assert re.fullmatch(r"(@[\w.-]+/)?[\w.-]+@\d+\.\d+\.\d+", package), f"{name}: {package}"
