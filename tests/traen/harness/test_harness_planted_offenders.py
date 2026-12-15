"""Guards seen to fail: one planted offender each, in the scratch tree (WP41, O7; #829).

A guard that has never failed on a planted offender may not be able to fail at all, and these six
fail quietly when they are wrong: `gate-filter-polarity` (#170 shipped the bug it guards),
`automerge-gate-lockstep` (#124: PRs stall), `deploy-filter-lockstep` (a change never deploys),
`alembic-single-head` (#79: main red for 19 hours), `commitment-authorship` (it follows imports
transitively) and `strength-duration-doctrine` (a regex over the contract's worked example, where
a non-match must fail rather than pass). #829 added the six that had none: `lockfile-covers-deps`,
`workflows-parse`, `macro-fields-single-source` (retired with the season model, plan-store package 5)
and `prompt-antipatterns` (never seen red), and `taught-zones-resolve` and
`authoring-contract-examples` (seen red only through their helpers, never reading the file).
`python-pin-lockstep` (2026-11-21) came with its own. Each test checks the guard passes on the
copy, plants the offender there, and asserts the guard fails naming the planted file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import ci_infra, domain_rules, served_text


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{path.name} no longer holds exactly one {old!r} to plant over"
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_gate_filter_polarity_fails_when_the_gate_step_loses_every(scratch_tree):
    """#170's own bug: without `every` the `gate` filter's exclusions never subtract."""
    assert ci_infra.check_gate_filter_polarity().ok
    _replace(scratch_tree / ".github/workflows/checks.yml", "          predicate-quantifier: 'every'\n", "")
    result = ci_infra.check_gate_filter_polarity()
    assert not result.ok and "checks.yml" in result.detail and "predicate-quantifier: every" in result.detail, (
        result.detail
    )


def test_automerge_gate_lockstep_fails_when_the_verdict_skips_drafts(scratch_tree):
    """#124's shape: a draft's run skips the verdict, concludes `success`, and auto-merge merges on it."""
    assert ci_infra.check_automerge_gate_lockstep().ok
    _replace(
        scratch_tree / ".github/workflows/checks.yml",
        "    if: ${{ !cancelled() }}\n",
        "    if: ${{ !cancelled() && !github.event.pull_request.draft }}\n",
    )
    result = ci_infra.check_automerge_gate_lockstep()
    assert not result.ok and "checks.yml" in result.detail and "`repo-harness` `if:`" in result.detail, result.detail


def test_deploy_filter_lockstep_fails_on_a_copy_source_the_filter_misses(scratch_tree):
    """A new `COPY` source outside the `app` filter merges green and never deploys."""
    assert ci_infra.check_deploy_filter_lockstep().ok
    _replace(scratch_tree / "Dockerfile", "COPY cron ./cron\n", "COPY cron ./cron\nCOPY wp41_planted ./wp41_planted\n")
    result = ci_infra.check_deploy_filter_lockstep()
    assert not result.ok and "Dockerfile" in result.detail and "'wp41_planted'" in result.detail, result.detail


def test_alembic_single_head_fails_on_a_second_head(scratch_tree):
    """#79: two migrations on the same parent leave `alembic upgrade head` ambiguous."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    assert ci_infra.check_alembic_single_head().ok
    script = ScriptDirectory.from_config(Config(str(scratch_tree / "alembic.ini")))
    (head,) = script.get_heads()
    parent = script.get_revision(head).down_revision
    (scratch_tree / "alembic/versions/wp41_second_head.py").write_text(
        f'"""A sibling of the head (planted)."""\n\nrevision = "wp41secondhead"\ndown_revision = {parent!r}\n'
        "branch_labels = None\ndepends_on = None\n\n\ndef upgrade() -> None:\n    pass\n\n\n"
        "def downgrade() -> None:\n    pass\n",
        encoding="utf-8",
    )
    result = ci_infra.check_alembic_single_head()
    assert not result.ok and "wp41_second_head.py" in result.detail and head in result.detail, result.detail


def test_commitment_authorship_fails_on_a_two_hop_route_from_the_write(scratch_tree):
    """No direct import names the expander: the write reaches it through an innocent module."""
    assert domain_rules.check_commitment_authorship().ok
    (scratch_tree / "traen/plan/wp41_hop.py").write_text(
        '"""An innocent-looking module (planted)."""\n\nfrom traen.plan import commitments\n\nX = commitments\n',
        encoding="utf-8",
    )
    write = scratch_tree / "traen/coach/write/put.py"
    write.write_text(write.read_text(encoding="utf-8") + "\nimport traen.plan.wp41_hop  # noqa: E402,F401\n",
                     encoding="utf-8")
    result = domain_rules.check_commitment_authorship()
    assert not result.ok and "traen.plan.wp41_hop" in result.detail and "traen.plan.commitments" in result.detail, (
        result.detail
    )


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("is **87 minutes**", "is **60 minutes**", "the estimator computes"),
        ("with 2 min rest is **87 minutes**", "with 2 min rest takes **87 minutes**", "lost its worked example"),
    ],
    ids=["a-wrong-total", "an-example-the-regex-no-longer-finds"],
)
def test_strength_duration_doctrine_fails_on_a_drifted_worked_example(scratch_tree, old, new, said):
    """A wrong total fails, and so does an example reworded past the regex: a non-match is not a pass."""
    assert served_text.check_strength_duration_doctrine().ok
    _replace(scratch_tree / "docs/mcp/authoring-contract.md", old, new)
    result = served_text.check_strength_duration_doctrine()
    assert not result.ok and "authoring-contract.md" in result.detail and said in result.detail, result.detail


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Eight exercises at four sets", "Twelve exercises at four sets", "the estimator computes"),
        ("Eight exercises at four sets", "Umpteen exercises at four sets", "holds a count the check cannot read"),
    ],
    ids=["a-count-above-ten", "a-count-no-word-names"],
)
def test_strength_duration_doctrine_reports_rather_than_crashes_on_a_spelled_out_count(
    scratch_tree, old, new, said
):
    """#829: a spelled-out count above ten raised in `int()`; it is read, and an unreadable one is reported."""
    assert served_text.check_strength_duration_doctrine().ok
    _replace(scratch_tree / "docs/mcp/authoring-contract.md", old, new)
    result = served_text.check_strength_duration_doctrine()
    assert not result.ok and "authoring-contract.md" in result.detail and said in result.detail, result.detail


def test_lockfile_covers_deps_fails_on_a_dependency_never_locked(scratch_tree):
    """2026-08-30: a dependency declared without `uv lock` never ships in the image."""
    assert ci_infra.check_lockfile_covers_dependencies().ok
    _replace(scratch_tree / "pyproject.toml", 'dependencies = [\n', 'dependencies = [\n    "wp829-planted>=1.0",\n')
    result = ci_infra.check_lockfile_covers_dependencies()
    assert not result.ok and "uv.lock" in result.detail and "wp829-planted" in result.detail, result.detail


def test_python_pin_lockstep_fails_when_the_image_moves_alone(scratch_tree):
    """2026-11-21: a docstring test passed on CI's 3.12 and failed on a cloud venv's 3.13."""
    assert ci_infra.check_python_pin_lockstep().ok
    _replace(scratch_tree / "Dockerfile", "FROM python:3.12-slim AS app\n", "FROM python:3.13-slim AS app\n")
    result = ci_infra.check_python_pin_lockstep()
    assert not result.ok and "Dockerfile: 3.13" in result.detail, result.detail


def test_python_pin_lockstep_reads_a_workflow_named_yaml(scratch_tree):
    """GitHub runs `.yaml` workflows too; the check read only `.yml` (round 2's survey, K-3)."""
    (scratch_tree / ".github/workflows/zz_planted.yaml").write_text(
        "name: planted\non: push\npermissions: {}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - uses: actions/setup-python@v5\n        with:\n          python-version: \"3.10\"\n",
        encoding="utf-8",
    )
    result = ci_infra.check_python_pin_lockstep()
    assert not result.ok and ".github/workflows/zz_planted.yaml: 3.10" in result.detail, result.detail


def test_workflows_parse_fails_on_an_unquoted_colon(scratch_tree):
    """2026-08-25: a `name:` value holding colon-space made a workflow GitHub runs as zero jobs."""
    assert ci_infra.check_workflows_parse().ok
    (scratch_tree / ".github/workflows/wp829_planted.yml").write_text(
        "name: planted: refs\non: push\njobs: {}\n", encoding="utf-8",
    )
    result = ci_infra.check_workflows_parse()
    assert not result.ok and "wp829_planted.yml" in result.detail and "not valid YAML" in result.detail, (
        result.detail
    )


def test_prompt_antipatterns_fails_on_a_self_verification_pass(scratch_tree):
    """Served text that asks the athlete's Claude for an extra verification pass."""
    assert served_text.check_banned_prompt_phrases().ok
    contract = scratch_tree / "docs/mcp/authoring-contract.md"
    contract.write_text(contract.read_text(encoding="utf-8") + "\nDouble-check every session.\n", encoding="utf-8")
    result = served_text.check_banned_prompt_phrases()
    assert not result.ok and "authoring-contract.md" in result.detail and "'double-check'" in result.detail, (
        result.detail
    )


def test_taught_zones_resolve_fails_on_a_zone_no_set_holds(scratch_tree):
    """The check reads the contract itself: a target taught from a zone its anchor's set lacks."""
    assert served_text.check_taught_zones_resolve().ok
    _replace(scratch_tree / "docs/mcp/authoring-contract.md", "intensity: {zone: Z2, of: ftp}",
             "intensity: {zone: Z9, of: ftp}")
    result = served_text.check_taught_zones_resolve()
    assert not result.ok and "authoring-contract.md" in result.detail and "Z9" in result.detail, result.detail


def test_authoring_contract_examples_fails_on_an_example_missing_a_required_field(scratch_tree):
    """#225, through the check rather than its helper: the served file loses a required field."""
    assert served_text.check_authoring_contract_examples().ok
    _replace(scratch_tree / "docs/mcp/authoring-contract.md",
             "          priority: must_do       # must_do | nice_to_have — required on EVERY item\n", "")
    result = served_text.check_authoring_contract_examples()
    assert not result.ok and "priority" in result.detail, result.detail
