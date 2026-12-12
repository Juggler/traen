"""The gate: the registry of every check, the runners for ruff, pytest and vitest, and `main`.

`python scripts/harness/check_repo.py` calls `main`; `_parser` is the one usage text (`--help`).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from scripts.harness import (
    architecture,
    ci_infra,
    data_kept,
    domain_rules,
    served_text,
    suite_checks,
    web_ui,
    worklog,
)
from scripts.harness import paths as _paths
from scripts.harness.common import PYTEST_TARGETS, CheckResult, _exception_text


def _run(name: str, command: list[str]) -> CheckResult:
    """Run one external command and report it as a check result, on any platform.

    The executable is resolved with ``shutil.which``: npm on Windows is ``npm.CMD``, which
    ``subprocess`` will not launch by bare name (``shell=True`` would bring quoting bugs back). A
    command that cannot be launched is a failed check, never an exception that ends the gate before a
    result prints. The pipe is decoded as UTF-8 with ``errors="replace"``, never with the locale's
    codec: on cp1252 one byte of ruff's or pytest's output killed the reader thread, and a whole run
    printed nothing (2026-09-02). A diagnostic with one replaced character beats no report.
    """
    executable = shutil.which(command[0]) or command[0]
    try:
        completed = subprocess.run(
            [executable, *command[1:]],
            cwd=_paths.ROOT,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        return CheckResult(name=name, ok=False, detail=f"could not launch {command[0]!r}: {exc}")
    output = "\n".join(part for part in (completed.stdout.strip(), completed.stderr.strip()) if part)
    return CheckResult(name=name, ok=completed.returncode == 0, detail=output)


#: pytest's section banners: ``==== short test summary info ====``.
_PYTEST_BANNER = re.compile(r"^=+ (?P<title>.+?) =+$")
#: pytest's closing tally, e.g. ``2 failed, 6232 passed, 1 deselected in 1923.45s (0:32:03)``.
#: Under ``-q`` it is a bare line; at normal verbosity it is wrapped in ``=``.
_PYTEST_TALLY = re.compile(
    r"^(?:=+ )?(?P<tally>(?:\d+ \w+|no tests ran)(?:, \d+ \w+)* in [\d.]+s(?: \([\d:]+\))?)(?: =+)?$"
)
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


def _echo(line: str) -> None:
    """Pass one line of a child's output through to this console, NOW.

    A console that cannot encode a character (cp1252 on a Danish Windows box,
    meeting pytest's box-drawing or an arrow in an assertion) gets the line in
    ASCII rather than killing the run that produced it.
    """
    try:
        sys.stdout.write(line)
    except UnicodeEncodeError:
        sys.stdout.write(line.encode("ascii", "replace").decode("ascii"))
    sys.stdout.flush()


def _run_streamed(name: str, command: list[str], *, tail: int = 60) -> CheckResult:
    """Run a long command with its output passed through LIVE, and report it as a check.

    ``_run`` captures everything and prints it only once the command has
    finished — right for ruff's second of output, wrong for pytest. The suite is
    nearly all of CI's runtime (the median green run grew from 23 to 34 minutes
    over three weeks of September 2026, and the slow tail took 85–133), and
    under ``_run`` the job log stayed EMPTY for all of it: a hung test and a slow
    runner looked identical, and so did a run one test from green and one that
    had not started. Here every line reaches the console as the child writes it.

    ``PYTHONUNBUFFERED=1`` is what makes that true: a Python child writing to a
    pipe block-buffers its stdout, so without it nothing would arrive until the
    buffer filled or the child exited, and this would be ``_run`` with extra
    steps. The three contracts ``_run`` documents hold here too — the executable
    is resolved with ``shutil.which``, a launch failure is a failed check rather
    than an exception, and the pipe decodes as UTF-8 with ``errors="replace"``
    (tests/traen/harness/test_harness_run.py pins all three for both functions).

    The output is then read back as pytest's, by its ``==== title ====`` banners:

    - ``detail`` (printed under a FAILED check) is the "short test summary info"
      section — the FAILED/ERROR lines and the tally — not the whole log again,
      which has already scrolled past. A run that died without that section (a
      crash, an interrupted collection) gets its last ``tail`` lines instead.
    - ``report`` (the CI job summary, see ``_publish_summary``) is the tally and
      the "slowest …" section, so the next slow-suite investigation starts from
      the run page instead of a local profile.
    """
    executable = shutil.which(command[0]) or command[0]
    try:
        proc = subprocess.Popen(
            [executable, *command[1:]],
            cwd=_paths.ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
    except OSError as exc:
        return CheckResult(name=name, ok=False, detail=f"could not launch {command[0]!r}: {exc}")
    lines: list[str] = []
    with proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            _echo(line)
            lines.append(line.rstrip("\r\n"))
    returncode = proc.returncode

    clean = [_ANSI_ESCAPE.sub("", line).rstrip() for line in lines]
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in clean:
        banner = _PYTEST_BANNER.match(line)
        if banner:
            # A repeated title restarts its section: captured output inside a
            # failure could print a banner of its own, and pytest's real one is last.
            current = sections[banner.group("title")] = []
        elif current is not None:
            current.append(line)
    tally = next((m.group("tally") for line in reversed(clean) if (m := _PYTEST_TALLY.match(line))), None)

    summary = sections.get("short test summary info")
    if summary is not None:
        detail_lines = [line for line in summary if line.strip()]
        if tally and not any(_PYTEST_TALLY.match(line) for line in detail_lines):
            detail_lines.append(tally)  # normal verbosity prints the tally as a banner
    else:
        detail_lines = clean[-tail:]
    detail = "\n".join(detail_lines).strip()

    report = [f"**{name}**: {tally or f'no tally line; exited {returncode}'}"]
    slowest = next((title for title in sections if title.startswith("slowest")), None)
    if slowest is not None:
        # Under -q with no failures the tally line follows this section directly.
        body = [line for line in sections[slowest] if line.strip() and not _PYTEST_TALLY.match(line)]
        report += ["", f"<details><summary>{slowest}</summary>", "", "```", *body, "```", "", "</details>"]
    return CheckResult(name=name, ok=returncode == 0, detail=detail, report="\n".join(report))


def check_web_tests() -> CheckResult:
    """The dashboard's own test suite runs in the gate: `npm --prefix web run --silent test`.

    Runs when `web/package.json` exists and `web/src` holds a `*.test.js`, and passes with nothing to
    run otherwise. Full tier only, beside pytest, so `--fast` (the pre-push hook) stays quick. No `npm`
    on PATH, or no `web/node_modules`, is a FAILURE, not a skip: the same contract pytest has with a
    live Postgres.
    Why: a suite no step invokes stays green while it runs nowhere, and a skip is how one gets
    stranded again.
    Fix: install Node 22 (CI: `actions/setup-node`), run `npm --prefix web ci`, then fix the failing test.
    Incident: 2026-09-01 — `inbox.svelte.js` shipped with no test file and reverted an answered check-in.
    """
    web = _paths.ROOT / "web"
    if not (web / "package.json").exists():
        return CheckResult("web-tests", True, "no web/ package — nothing to run.")
    tests = sorted((web / "src").rglob("*.test.js")) if (web / "src").exists() else []
    if not tests:
        return CheckResult("web-tests", True, "web/src carries no *.test.js files.")
    if shutil.which("npm") is None:
        return CheckResult(
            "web-tests",
            False,
            f"{len(tests)} web test files and no npm on PATH — install Node 22 "
            "(CI: actions/setup-node) or the dashboard suite runs nowhere.",
        )
    if not (web / "node_modules").exists():
        return CheckResult(
            "web-tests",
            False,
            f"{len(tests)} web test files and web/node_modules is missing — "
            "run `npm --prefix web ci` first.",
        )
    result = _run("web-tests", ["npm", "--prefix", "web", "run", "--silent", "test"])
    if result.ok:
        return CheckResult("web-tests", True, f"vitest green over {len(tests)} files.")
    return result


#: How much of one failed check's detail the job summary carries. The full output is
#: in the job log; the summary is for reading the verdict without opening it.
SUMMARY_DETAIL_LINES = 200


def _publish_summary(results: list[CheckResult], label: str) -> None:
    """Put the verdict on the CI run page: the job summary, and a file for later jobs.

    Until this existed a red harness said WHICH check failed only in the last
    screen of a 30-minute log, and a green one said nothing at all about the
    suite's shape. Two destinations, both named by the environment and both
    absent outside CI, so a local run writes nothing:

    - ``$GITHUB_STEP_SUMMARY`` — APPENDED to, as GitHub expects (another step
      may already have written there); it renders on the run page.
    - ``$HARNESS_REPORT`` — OVERWRITTEN; checks.yml uploads it as the
      ``harness-report`` artifact, which the ``main health`` job posts to the
      ``main-red`` issue, so a broken trunk carries its own diagnosis.

    The markdown is the verdict, each failed check's detail (at most
    ``SUMMARY_DETAIL_LINES`` lines), every check's ``report``, then every check's
    seconds, slowest first, folded. Never raises: the gate's exit code is the
    verdict, and a summary that cannot be written must not turn a green run red or
    hide which check made it red.
    """
    targets = [(os.environ.get("GITHUB_STEP_SUMMARY"), "a"), (os.environ.get("HARNESS_REPORT"), "w")]
    targets = [(path, mode) for path, mode in targets if path]
    if not targets:
        return
    failed = [r for r in results if not r.ok]
    if failed:
        names = ", ".join(f"`{r.name}`" for r in failed)
        verdict = f"**FAIL** — {len(failed)} of {len(results)} check(s) failed: {names}"
    else:
        verdict = f"**OK** — all {len(results)} checks passed."
    out = [f"## traen repo harness{label}", "", verdict]
    for result in failed:
        detail = result.detail.splitlines() or ["(no output)"]
        shown = detail[:SUMMARY_DETAIL_LINES]
        # A fence longer than any backtick run inside it, so tool output that
        # prints its own ``` cannot close the block early.
        longest = max((len(run) for line in shown for run in re.findall(r"`+", line)), default=0)
        fence = "`" * max(3, longest + 1)
        out += ["", f"### ✗ {result.name}", "", fence, *shown, fence]
        if len(detail) > len(shown):
            out.append(f"_… {len(detail) - len(shown)} more line(s) in the job log._")
    for result in results:
        if result.report:
            out += ["", result.report]
    total = sum(r.seconds for r in results)
    out += ["", f"<details><summary>seconds per check, slowest first ({total:.1f}s in all)</summary>", ""]
    out += ["| check | seconds | verdict |", "|---|---:|---|"]
    out += [
        f"| `{r.name}` | {r.seconds:.1f} | {'pass' if r.ok else 'FAIL'} |"
        for r in sorted(results, key=lambda r: r.seconds, reverse=True)
    ]
    out += ["", "</details>"]
    text = "\n".join(out) + "\n"
    for path, mode in targets:
        try:
            with open(path, mode, encoding="utf-8") as handle:
                handle.write(text)
        except OSError as exc:
            print(f"harness: could not write the summary to {path}: {exc}")


def _ruff() -> CheckResult:
    # sys.executable, not bare "python": subprocess PATH lookup on Windows can
    # resolve to a different interpreter than the one running this harness.
    return _run("ruff", [sys.executable, "-m", "ruff", "check", "traen", "tests/traen", "scripts", "research/lab"])


def _pytest() -> CheckResult:
    # pytest needs a live Postgres and dominates the runtime, so it is full tier only:
    # --fast skips it so the pre-push hook can gate `main` in seconds; CI always runs
    # the full suite.
    #
    # PYTEST_TARGETS, not a literal: check_test_discovery reconciles the tracked
    # tree against the same constant, so the suite the gate runs and the suite
    # the inventory is measured against can never be two different suites.
    #
    # Streamed, so the CI log shows the suite as it runs (see _run_streamed).
    # --durations feeds the job summary's slowest-tests table. The faulthandler
    # timeout dumps every thread's stack when one test runs past ten minutes, so
    # a hang names its own line instead of just running into the job timeout.
    #
    # Parallel: one xdist worker per CPU — capped by what the test Postgres has
    # connections for — each on a database of its own (tests/traen/conftest.py:
    # pytest_xdist_auto_num_workers). The per-test timeout fails ONE stuck test
    # after five minutes and lets the rest of the suite finish, where a hang used
    # to take the whole job with it.
    pytest_command = [sys.executable, "-m", "pytest", *PYTEST_TARGETS, "-q"]
    pytest_command += ["-n", "auto", "--timeout=300"]
    pytest_command += ["--durations=25", "-o", "faulthandler_timeout=600"]
    return _run_streamed("pytest", pytest_command)


@dataclass(frozen=True)
class Check:
    """One registered check: its id (the name its result carries), the function that runs
    it, its tier (``both``: ``--fast`` and the full run; ``full``: the full run only) and the
    module that holds it."""

    id: str
    run: Callable[[], CheckResult]
    tier: str
    module: str


def _check(check_id: str, run: Callable[[], CheckResult], tier: str = "both") -> Check:
    module = run.__module__.rsplit(".", 1)[-1]
    return Check(check_id, run, tier, module)


#: Every check, in the order the gate runs them: the cheap ones (tier ``both``) first and the
#: full tier last, so a guard's verdict prints in the first minute rather than after a
#: twenty-minute suite (a test holds the order). A new check is one line here, in the module
#: its subject belongs to (`testing.md`). Its id must be the name its `CheckResult` carries
#: (a test holds the two equal).
REGISTRY: tuple[Check, ...] = (
    _check("ruff", _ruff),
    # Before pytest deliberately: two heads make every test error at setup, so this
    # one line is the answer to a run that would otherwise take ten minutes to
    # report 3 498 errors that are nobody's fault. The merge gate in
    # .github/workflows/auto-merge.yml also runs it alone (`--only alembic-single-head`)
    # against the PR's CURRENT merge ref seconds before merging, the one window
    # `checks` cannot cover: its green was computed against whatever `main` was then.
    _check("alembic-single-head", ci_infra.check_alembic_single_head),
    _check("migration-imports", ci_infra.check_migration_module_imports),
    _check("migration-role-names", ci_infra.check_migration_role_names),
    _check("migration-no-definer", ci_infra.check_migration_no_definer),
    # The cheap AST/text guards always run: they are what protect the architecture.
    _check("test-discovery", suite_checks.check_test_discovery),
    _check("schemas-at-the-bottom", architecture.check_schemas_at_the_bottom),
    _check("layer-order", architecture.check_layer_order),
    _check("threshold-pipeline", architecture.check_threshold_pipeline),
    _check("stream-read-chokepoint", architecture.check_stream_read_chokepoint),
    _check("rpe-resolution", architecture.check_rpe_resolution),
    _check("environment-purity", domain_rules.check_environment_purity),
    _check("environment-vocabulary", domain_rules.check_environment_vocabulary),
    _check("session-assessment-vocabulary", domain_rules.check_session_assessment_vocabulary),
    _check("life-stage-boundary", domain_rules.check_life_stage_boundary),
    _check("llm-accounting-chokepoint", architecture.check_llm_accounting_chokepoint),
    _check("core-purity", architecture.check_core_purity),
    _check("prompt-phrases", served_text.check_prompt_phrases),
    _check("prompt-antipatterns", served_text.check_banned_prompt_phrases),
    _check("prompt-tool-refs", served_text.check_prompt_tool_references),
    _check("write-authors", served_text.check_write_authors),
    _check("mcp-surface", served_text.check_mcp_surface),
    _check("plugin-skill", served_text.check_plugin_skills),
    _check("mcp-tool-budget", served_text.check_mcp_tool_budget),
    _check("query-dictionary", served_text.check_query_dictionary),
    _check("census-live-schema-confined", ci_infra.check_census_live_schema_confined),
    _check("census-read-only", ci_infra.check_census_read_only),
    _check("audit-no-acwr", domain_rules.check_audit_has_no_acwr),
    _check("overview-measured-only", domain_rules.check_overview_measured_only),
    _check("athlete-calendar", architecture.check_athlete_calendar),
    _check("iso-week-home", architecture.check_iso_week_home),
    _check("ui-copy-plurals", web_ui.check_ui_copy_plurals),
    _check("season-row-dormant", domain_rules.check_season_row_dormant),
    _check("ui-colour-literals", web_ui.check_ui_colour_literals),
    _check("ui-token-contrast", web_ui.check_ui_token_contrast),
    _check("ui-image-budget", web_ui.check_ui_image_budget),
    _check("deploy-filter-lockstep", ci_infra.check_deploy_filter_lockstep),
    _check("gate-filter-polarity", ci_infra.check_gate_filter_polarity),
    _check("workflows-parse", ci_infra.check_workflows_parse),
    _check("job-schedule-lockstep", ci_infra.check_job_schedule_lockstep),
    _check("runtime-secrets", ci_infra.check_runtime_secrets),
    _check("strength-duration-doctrine", served_text.check_strength_duration_doctrine),
    _check("authoring-contract-examples", served_text.check_authoring_contract_examples),
    _check("taught-zones-resolve", served_text.check_taught_zones_resolve),
    _check("automerge-gate-lockstep", ci_infra.check_automerge_gate_lockstep),
    _check("lockfile-covers-deps", ci_infra.check_lockfile_covers_dependencies),
    _check("python-pin-lockstep", ci_infra.check_python_pin_lockstep),
    _check("workflow-hardening", ci_infra.check_workflow_hardening),
    _check("test-protocol-registry", domain_rules.check_test_protocol_registry),
    _check("commitment-authorship", domain_rules.check_commitment_authorship),
    _check("dated-fixture-clocks", suite_checks.check_dated_fixture_clocks),
    _check("unordered-positional-reads", suite_checks.check_unordered_positional_reads),
    _check("fail-closed-tests", suite_checks.check_fail_closed_tests),
    _check("past-done-override", domain_rules.check_past_done_override),
    _check("plan-link-week-lock", domain_rules.check_plan_link_week_lock),
    _check("authored-rpe-reading", domain_rules.check_authored_rpe_reading),
    _check("title-reads-session-parts", domain_rules.check_title_reads_session_parts),
    _check("item-write-stamp", domain_rules.check_item_write_stamp),
    _check("athlete-input-noted", domain_rules.check_athlete_input_noted),
    _check("completion-claim", data_kept.check_completion_claim),
    _check("session-report-detached", data_kept.check_session_report_detached),
    _check("withdrawn-activity-kept", data_kept.check_withdrawn_activity_kept),
    _check("activity-flag-kept", data_kept.check_activity_flag_kept),
    _check("flag-readers", data_kept.check_flag_readers),
    _check("one-result-per-raw", data_kept.check_one_result_per_raw),
    _check("audit-exposure-scope", domain_rules.check_audit_exposure_scope),
    _check("detached-model-calls", architecture.check_detached_model_calls),
    _check("contained-paths", architecture.check_contained_paths),
    _check("page-cache-reads", architecture.check_page_cache_reads),
    _check("store-not-in-model-jobs", architecture.check_store_not_in_model_jobs),
    _check("page-cache-not-in-model-jobs", architecture.check_page_cache_not_in_model_jobs),
    _check("job-claim-writes", architecture.check_job_claim_writes),
    _check("typed-field-readers", domain_rules.check_typed_field_readers),
    _check("subject-scope-callers", architecture.check_subject_scope_callers),
    _check("checkin-schedule", architecture.check_checkin_schedule),
    _check("illness-days", architecture.check_illness_days),
    _check("no-db-exception-text", architecture.check_no_db_exception_text),
    _check("log-no-athlete-text", architecture.check_log_no_athlete_text),
    _check("fenced-tables", architecture.check_fenced_tables),
    _check("refusal-codes", architecture.check_refusal_codes),
    _check("research-lab", data_kept.check_research_lab),
    _check("worklog-size", worklog.check_worklog_size),
    # The full tier, last: pytest needs Postgres and is nearly all of the run, so every
    # cheap verdict above has printed before it starts.
    _check("pytest", _pytest, "full"),
    # Beside pytest deliberately: same tier, same reasoning. See the docstring
    # for why this being absent for so long was not harmless.
    _check("web-tests", check_web_tests, "full"),
    # Full tier too: `terraform init` downloads providers, and --fast stays offline.
    _check("terraform-valid", ci_infra.check_terraform_valid, "full"),
)
CHECKS: dict[str, Check] = {check.id: check for check in REGISTRY}

#: How many of the slowest checks the console's closing summary names (the CI job summary
#: lists every check's seconds).
SLOWEST_SHOWN = 8


def _run_one(check: Check) -> CheckResult:
    """Run one check, timed; a check that raises is a failed check, never the end of the run.

    The exception is said by type and ``_exception_text`` (never ``str(exc)``, which for a
    database error quotes the connection string), with the frames that raised it.
    """
    start = time.perf_counter()
    try:
        result = check.run()
    except Exception as exc:
        kind, said = type(exc).__name__, _exception_text(exc)
        frames = "".join(traceback.format_tb(exc.__traceback__)).rstrip()
        raised = kind if said in (kind, "") else f"{kind}: {said}"
        result = CheckResult(check.id, False, f"the check raised {raised}, at\n{frames}")
    return replace(result, seconds=time.perf_counter() - start)


def _print_verdict(result: CheckResult) -> None:
    print(f"[{'PASS' if result.ok else 'FAIL'}] {result.name} ({result.seconds:.1f}s)")
    if not result.ok and result.detail:
        for line in result.detail.splitlines():
            print(f"    {line}")
    sys.stdout.flush()


def run_checks(checks: Sequence[Check]) -> list[CheckResult]:
    """Run ``checks`` in order, printing each verdict the moment its check finishes.

    Until 2026-11 every verdict printed only once the last check was done, so a guard that
    failed in its first second said so only after pytest's twenty minutes.
    """
    results: list[CheckResult] = []
    for check in checks:
        result = _run_one(check)
        _print_verdict(result)
        results.append(result)
    return results


def _parser() -> argparse.ArgumentParser:
    """The flags. An unknown flag or check id exits 2 and runs nothing: never fall through to the
    full tier, since a merge gate that silently ran everything (pytest included, against no
    Postgres) would fail for the wrong reason and read as the thing it was gating."""
    parser = argparse.ArgumentParser(
        prog="check_repo.py", allow_abbrev=False, exit_on_error=False,
        description="The repository's quality gate. With no flag: the full tier; exit 0 is green.",
    )
    parser.add_argument("--fast", action="store_true", help="ruff and the guards: no pytest, no Postgres")
    parser.add_argument("--only", action="append", default=[], metavar="ID",
                        help="run only this check; repeatable, each runs in the order named")
    parser.add_argument("--skip", action="append", default=[], metavar="ID",
                        help="every check the tier selects but this one; repeatable; not with --only")
    parser.add_argument("--list", action="store_true", help="each check's id, tier and module, in run order")
    return parser


def main() -> int:
    try:
        args, extra = _parser().parse_known_args(sys.argv[1:])
    except argparse.ArgumentError as exc:
        print(f"{exc}; `--list` prints the checks")
        return 2
    if extra:
        print(f"unknown argument {extra[0]!r}; `--help` prints the flags")
        return 2
    if args.list:
        for check in REGISTRY:
            print(f"{check.id}\t{check.tier}\t{check.module}")
        return 0
    for flag, values in (("--only", args.only), ("--skip", args.skip)):
        unknown = [value for value in values if value not in CHECKS]
        if unknown:
            print(f"{flag}: unknown check {unknown[0]!r}; `--list` prints the checks")
            return 2
    if args.only and args.skip:
        # `--only` already names what runs; one that is also skipped would run nothing and pass.
        print("--only and --skip do not combine: --only names the checks that run")
        return 2
    if args.only:
        only = list(dict.fromkeys(args.only))
        selected = [CHECKS[check_id] for check_id in only]
        label = f" — only {', '.join(only)}"
    else:
        selected = [c for c in REGISTRY if (not args.fast or c.tier == "both") and c.id not in args.skip]
        label = " — fast (ruff + guards, no pytest)" if args.fast else ""
        if args.skip:
            label += f"{',' if args.fast else ' —'} skipping {', '.join(dict.fromkeys(args.skip))}"
    print("=" * 60)
    print("traen repo harness" + label)
    print("=" * 60)
    sys.stdout.flush()
    results = run_checks(selected)
    failed = [r for r in results if not r.ok]
    slowest = sorted(results, key=lambda r: r.seconds, reverse=True)[:SLOWEST_SHOWN]
    print("-" * 60)
    total = f"{len(results)} check(s) in {sum(r.seconds for r in results):.1f}s"
    if len(results) > 1:
        print(f"{total}; the slowest:")
        for result in slowest:
            print(f"    {result.seconds:7.1f}s  {result.name}")
    else:
        print(f"{total}.")
    if failed:
        # Named again here, so the last screen of a long log still says what is red.
        print(f"FAIL - {len(failed)} check(s) failed: {', '.join(r.name for r in failed)}")
    else:
        print("OK - all checks passed.")
    _publish_summary(results, label)
    return 1 if failed else 0
