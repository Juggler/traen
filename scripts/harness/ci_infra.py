"""Checks on CI, deployment and infrastructure: migrations and their single head, the workflows'
filters and gates, the Scaleway Jobs, terraform, the lockfile and the census scripts."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import (
    CheckResult,
    _module_file,
    _package_of,
    bindings,
    docstring_nodes,
    import_targets,
    imports_in_scope,
    parsed,
    resolve_from,
    walked,
)


def _workflow_files(root: Path) -> list[Path]:
    """Every workflow GitHub runs under ``root``: ``.github/workflows/*.yml`` and ``*.yaml``."""
    workflows = root / ".github" / "workflows"
    return sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")])


def _filter_block(workflow_text: str, name: str) -> str:
    """The lines of one named block inside checks.yml's `filters:` literal scalar.

    `filters:` is a block scalar, so its contents are a STRING to YAML and the
    named sub-blocks (`app:`, `gate:`) only exist once dorny/paths-filter parses
    it. Both readers below want one block at a time; slicing on indentation is
    enough and keeps them independent of each other's patterns.
    """
    match = re.search(
        rf"^(?P<indent>[ ]*){re.escape(name)}:[ ]*\n(?P<body>(?:(?P=indent)[ ].*\n|[ ]*\n)*)",
        workflow_text,
        flags=re.MULTILINE,
    )
    return match.group("body") if match else ""


def check_deploy_filter_lockstep() -> CheckResult:
    """Every `Dockerfile` `COPY` source is covered by the `app` deploy paths-filter in `checks.yml`.

    Each `COPY` line's sources (inter-stage `--from=` copies excepted) must equal, or sit under, an entry
    of the `app:` block in `.github/workflows/checks.yml`. That filter decides whether a merge to `main`
    redeploys, so an uncovered source merges green and never reaches production (it once missed
    `docs/mcp`, the served authoring contract).
    Fix: add the source (`dir/**`, or the file) to the `app:` block.
    """
    dockerfile = (_paths.ROOT / "Dockerfile").read_text(encoding="utf-8")
    workflow = (_paths.ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8")

    # The filter entries: lines like `- 'traen/**'` inside the `app:` block —
    # sliced out first, because the same `filters:` scalar now also carries the
    # `gate:` block (the harness tier filter), whose patterns are exclusions and
    # would only muddy this check if a whole-file scan swallowed them too.
    entries = re.findall(r"^\s+-\s+'([^']+)'\s*$", _filter_block(workflow, "app"), flags=re.MULTILINE)
    prefixes = {e.removesuffix("/**").rstrip("/") for e in entries}

    def covered(src: str) -> bool:
        src = src.rstrip("/")
        return any(src == p or src.startswith(p + "/") for p in prefixes)

    missing: list[str] = []
    for line in dockerfile.splitlines():
        line = line.strip()
        if not line.startswith("COPY") or "--from=" in line:
            continue  # inter-stage copies don't read the build context
        srcs = line.split()[1:-1]  # COPY <src...> <dest>
        for src in srcs:
            if not covered(src):
                missing.append(f"COPY source {src!r} is not covered by the deploy paths-filter")
    if missing:
        return CheckResult(
            "deploy-filter-lockstep",
            False,
            "Dockerfile COPY sources missing from the checks.yml paths filter "
            "(edits there would never redeploy):\n" + "\n".join(f"  - {m}" for m in missing),
        )
    return CheckResult("deploy-filter-lockstep", True, "Deploy paths-filter covers every COPY source.")


def check_gate_filter_polarity() -> CheckResult:
    """`checks.yml`'s `gate` filter is default-deny, in its own `every` step, and spares every deploy path.

    `gate` picks the tier (`changes.outputs.full`): the whole gate, or ruff plus the guards (`--fast`). In the
    `changes` job, the step declaring `gate` sets `predicate-quantifier: every` and the step declaring `app`
    keeps the default `some` (two steps: the quantifier is step-wide); `gate` opens with `'**'` and every later
    pattern is a `!` exclusion; no exclusion overlaps an `app` (deploy) path. `guards` and `repo-harness`
    (the verdict auto-merge reads) `needs: changes` and never read the tier in their `if:`.
    Why: each slip fails quietly. Without `every` the exclusions never subtract; an allow-list tiers new paths
    down untested; an excluded deploy path ships untested; a skipped verdict job strands PRs in auto-merge.
    Fix: restore that shape; an exclusion claims nothing the suite reads.
    Incident: #170 — `gate` shipped without `every` and stayed always true until a whitespace-only probe PR.
    """
    import yaml

    workflow_text = (_paths.ROOT / ".github" / "workflows" / "checks.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(workflow_text)
    jobs = workflow.get("jobs") or {}
    problems: list[str] = []

    steps = ((jobs.get("changes") or {}).get("steps")) or []

    def owning_step(name: str) -> tuple[dict | None, str]:
        """The paths-filter step whose `filters:` scalar declares this filter."""
        for step in steps:
            text = str((step.get("with") or {}).get("filters") or "")
            if _filter_block(text, name):
                return step, text
        return None, ""

    def patterns(text: str, name: str) -> list[str]:
        return [
            line.strip().removeprefix("-").strip().strip("'\"")
            for line in _filter_block(text, name).splitlines()
            if line.strip().startswith("-")
        ]

    app_step, app_text = owning_step("app")
    gate_step, gate_text = owning_step("gate")
    app, gate = patterns(app_text, "app"), patterns(gate_text, "gate")

    def quantifier(step: dict | None) -> str:
        return str((step or {}).get("with", {}).get("predicate-quantifier") or "some")

    if not app:
        problems.append("no `app:` paths-filter block found in checks.yml")
    if not gate:
        problems.append("no `gate:` paths-filter block found in checks.yml")
    else:
        # THE bug this check exists for, shipped in #170 and caught by a
        # whitespace-only probe PR: paths-filter ORs a filter's patterns
        # (`patterns.some(...)`), so `'**'` matches every file and the `!`
        # exclusions can never subtract. `gate` was constantly true and the
        # tiering was inert.
        if quantifier(gate_step) != "every":
            problems.append(
                "the step declaring `gate` does not set `predicate-quantifier: every` — its "
                "patterns are then OR'd, `'**'` matches everything, the `!` exclusions never "
                "subtract, and the tiering is silently inert (gate always true)"
            )
        # The mirror, and the dangerous direction: `app` is an OR allow-list. Under
        # `every` a file would have to be in traen/ AND web/ AND alembic/ at once,
        # so nothing would ever match and deploys would stop without a red build.
        if quantifier(app_step) != "some":
            problems.append(
                f"the step declaring `app` sets `predicate-quantifier: {quantifier(app_step)}` — "
                "`app` is an allow-list, so requiring every pattern makes it match nothing and "
                "runtime changes would silently stop deploying"
            )
        if app_step is not None and app_step is gate_step:
            problems.append(
                "`app` and `gate` share one paths-filter step — `predicate-quantifier` is "
                "step-wide and they need opposite values, so one of them must be wrong"
            )
        if gate[0] != "**":
            problems.append(
                f"the `gate` filter opens with {gate[0]!r}, not '**' — an allow-list tiers "
                "unlisted paths DOWN to the guards, so new code would stop being tested"
            )
        for pattern in gate[1:]:
            if not pattern.startswith("!"):
                problems.append(
                    f"`gate` pattern {pattern!r} is an inclusion — after the opening '**' every "
                    "entry must be a `!` exclusion stating what the harness does not read"
                )

    def prefix(pattern: str) -> str:
        return pattern.lstrip("!").removesuffix("/**").removesuffix("/*").rstrip("/")

    for excluded in (p for p in gate if p.startswith("!")):
        for shipped in app:
            a, b = prefix(excluded), prefix(shipped)
            if a == b or a.startswith(b + "/") or b.startswith(a + "/"):
                problems.append(
                    f"`gate` excludes {excluded!r}, which overlaps the deploy path {shipped!r} — "
                    "that content would reach production without the suite ever running on it"
                )

    for job_id in ("guards", "repo-harness"):
        job = jobs.get(job_id) or {}
        needs = job.get("needs") or []
        if isinstance(needs, str):
            needs = [needs]
        if not job:
            problems.append(f"checks.yml has no `{job_id}` job")
        elif "changes" not in needs:
            problems.append(
                f"the {job_id} job does not `needs: changes` — `needs.changes.outputs.full` would "
                "render empty and EVERY run would silently take the fast tier"
            )
        if re.search(r"outputs\.(full|gate)\b", str(job.get("if") or "")):
            problems.append(
                f"the {job_id} job's `if:` reads the tier — skipping it strands every PR the filter "
                "tiers down (auto-merge needs the verdict green). Branch inside the step."
            )

    if problems:
        return CheckResult(
            "gate-filter-polarity",
            False,
            "checks.yml's harness tiering is unsafe:\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "gate-filter-polarity",
        True,
        f"gate filter is default-deny with {len(gate) - 1} verified-inert exclusion(s); "
        "every deploy path still runs the full suite.",
    )


def check_workflows_parse() -> CheckResult:
    """Every `.github/workflows/*.yml` and `*.yaml` parses to a YAML mapping with a `name:` and a trigger.

    The trigger is the `on:` key (PyYAML reads the bare key as `True`; both are accepted). A malformed
    workflow fails silently: GitHub records a zero-second, zero-job run with no logs, titled by the file
    path, and whatever the workflow schedules stops firing. No other gate reads these files.
    Fix: quote the offending scalar (a plain YAML value cannot hold colon-space), and give the file a
    `name:` and an `on:` block.
    Incident: 2026-08-25 — an unquoted `name:` value containing "anthropic: refs" landed on `main`.
    """
    import yaml

    problems: list[str] = []
    checked = 0
    for path in _workflow_files(_paths.ROOT):
        checked += 1
        rel = path.relative_to(_paths.ROOT).as_posix()
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            problems.append(f"{rel} is not valid YAML: {str(exc).splitlines()[0]}")
            continue
        if not isinstance(doc, dict):
            problems.append(f"{rel} does not parse to a mapping")
            continue
        if not doc.get("name"):
            problems.append(f"{rel} has no `name:` — GitHub will title its runs by path")
        # PyYAML resolves the bare key `on` to the boolean True (YAML 1.1), so a
        # workflow's trigger block lands under True, not "on". Check both rather
        # than "fixing" the file to quote it.
        if not (doc.get(True) or doc.get("on")):
            problems.append(f"{rel} declares no trigger — it can never fire")
    if problems:
        return CheckResult(
            "workflows-parse",
            False,
            "Workflow files GitHub cannot run (it reports these as zero-job runs "
            "with no logs):\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "workflows-parse", True, f"All {checked} workflow files parse, and name a trigger."
    )
#: The keys each row of jobs.tf's ``scheduled_jobs`` sets, every value a literal.
_JOB_KEYS = ("slot", "schedule", "timezone", "timeout", "retries")
#: Scaleway stops a Serverless Job at 24 hours (m002, ARCH-003), and its stop records nothing.
SCALEWAY_JOB_MAX_S = 24 * 60 * 60


def _scaleway_jobs(jobs_tf: Path) -> tuple[list[dict[str, str]], list[str]]:
    """The rows of infra/scaleway/jobs.tf's ``scheduled_jobs`` slot table, each its name and its
    ``_JOB_KEYS`` (any order or layout Terraform allows), and what in the table is not such a row: an
    entry that is not ``"name" = { ... }``, or a row missing a key or setting one to a non-literal."""
    table = _Scaleway({jobs_tf.name: jobs_tf}).local("scheduled_jobs")
    if table is None:
        return [], []
    entries, others = _hcl_entries(table)
    problems = [f"scheduled_jobs holds `{other[:100]}`, which is not a `\"name\" = {{ ... }}` row" for other in others]
    rows: list[dict[str, str]] = []
    for name, value in entries.items():
        fields = _hcl_map(value)
        row = {"name": name}
        for key in _JOB_KEYS:
            literal = re.fullmatch(r'"([^"]*)"|(\d+)', fields.get(key, ""))
            if literal is None:
                problems.append(f"the row {name} sets {key} to `{fields.get(key, '(nothing)')[:60]}`, not a literal")
                break
            row[key] = literal[1] if literal[1] is not None else literal[2]
        else:
            rows.append(row)
    if not entries and not others:
        problems.append("scheduled_jobs holds no row")
    return rows, problems


def _go_duration_s(value: str) -> int:
    """Seconds in a Go duration as Terraform writes a Job timeout: ``11h``, ``7h30m``, ``90s``."""
    parts = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", value)
    if not parts or not any(parts.groups()):
        raise ValueError(f"not a Go duration: {value!r}")
    hours, minutes, seconds = (int(part or 0) for part in parts.groups())
    return hours * 3600 + minutes * 60 + seconds


def _run_sh_slot_worst_case_s(code: str, slot: str) -> int | None:
    """The longest cron/run.sh's case for ``slot`` can run before its own kills fire.

    Every ``timeout [-k grace] cap`` in the case block, cap and SIGKILL grace summed. ``code``
    is run.sh with its comment lines removed. ``None`` when no case label names the slot.
    Raises ``ValueError`` for a case that loops: a loop's timeouts fire once per item, a count
    this sum cannot read (the retired urgent slot synced once per summoned athlete).
    """
    def summed(text: str) -> int:
        caps = re.findall(r"\btimeout(?:\s+-k\s+(\d+))?\s+(\d+)\b", text)
        return sum(int(cap) + int(grace or 0) for grace, cap in caps)

    for label, body in re.findall(r"^\s*([a-z|]+)\)\n(.*?)^\s*;;", code, flags=re.M | re.S):
        if slot in label.split("|"):
            if re.search(r"^\s*(?:for|while|until)\s", body, flags=re.M):
                raise ValueError(
                    f"cron/run.sh's `{slot}` case loops, and a loop's timeouts have no bound this check can sum"
                )
            return summed(body)
    return None
#: How far a slot's fire must stay from a freshener grant: a sync overlapping a grant
#: risks the two rotating-token lineages clobbering each other.
FRESHENER_MARGIN_MINUTES = 20
#: The slots that sync at their start, every one held clear of the grants.
FRESHENER_CLEAR_SLOTS = frozenset({"sync"})
#: The slots allowed a retry: none. A retry repeats a deterministic failure in full — a
#: doctor CRITICAL re-pulled Garmin at once, every slot (2026-10-13) — and, while the
#: routine slots ran, could send an athlete something twice (m002, ARCH-003).
RETRYABLE_SLOTS: frozenset[str] = frozenset()


def _cron_field(field: str, low: int, high: int) -> set[int]:
    """The values one cron field matches: ``*``, ``*/n``, ``a-b``, ``n`` and lists of them."""
    values: set[int] = set()
    for part in field.split(","):
        if part == "*":
            values |= set(range(low, high + 1))
        elif part.startswith("*/"):
            values |= set(range(low, high + 1, int(part[2:])))
        elif "-" in part:
            first, last = part.split("-")
            values |= set(range(int(first), int(last) + 1))
        else:
            values.add(int(part))
    return values


def _cron_utc_minutes(schedule: str, timezone_name: str, day) -> set[int]:
    """The minutes of the UTC day at which a cron line in ``timezone_name`` fires on ``day``.

    Only the minute and hour fields are read: a day-of-week restriction
    makes a slot fire on fewer days, never at another time, so ignoring it is the strict
    reading for a distance check.
    """
    import datetime as dt
    from zoneinfo import ZoneInfo

    minute, hour = schedule.split()[:2]
    zone = ZoneInfo(timezone_name)
    out: set[int] = set()
    for h in _cron_field(hour, 0, 23):
        for m in _cron_field(minute, 0, 59):
            utc = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=zone).astimezone(dt.timezone.utc)
            out.add(utc.hour * 60 + utc.minute)
    return out


def _cron_cadence_s(schedule: str, timezone_name: str, day) -> int:
    """The shortest gap between consecutive fires of a cron line on ``day``, in seconds.

    A day when it fires once. Read like :func:`_cron_utc_minutes` — the minute and hour
    fields only — so a weekly line reads as daily: the strict reading for a slot that must
    end before its next fire.
    """
    fires = sorted(_cron_utc_minutes(schedule, timezone_name, day))
    if len(fires) < 2:
        return 24 * 60 * 60
    gaps = [later - earlier for earlier, later in zip(fires, fires[1:])] + [fires[0] + 1440 - fires[-1]]
    return min(gaps) * 60


def _jobs_watch_problems(rows: list[dict[str, str]], watch: Path) -> list[str]:
    """Where `scripts/ci/jobs_watch.py`'s ``GRACES`` differ from the slot table's rows: a Job it does not
    watch, or watches that is not there; a cron its ``cadence`` cannot read; a grace not under its cadence,
    or under its ``START_LAG`` plus the hours the Job's timezone moves its UTC offset by in the year
    (``cadence`` reads the cron on that clock, so a daylight-saving change lengthens one gap)."""
    import datetime as dt
    import importlib.util
    from zoneinfo import ZoneInfo

    rel = watch.relative_to(_paths.ROOT).as_posix() if watch.is_relative_to(_paths.ROOT) else watch.name
    if not watch.exists():
        return [f"{rel} is missing: nothing outside Scaleway sees a Job that stops starting"]
    spec = importlib.util.spec_from_file_location("_jobs_watch_under_check", watch)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    graces, lag = getattr(module, "GRACES", None), getattr(module, "START_LAG", None)
    if not isinstance(graces, dict) or not isinstance(lag, dt.timedelta):
        return [f"{rel} has no `GRACES` table of the Jobs it watches, or no `START_LAG` under them"]
    problems: list[str] = []
    names = {row["name"] for row in rows}
    for name in sorted(names - set(graces)):
        problems.append(f"{name} is not in {rel}'s GRACES: nothing would say when it stops starting")
    for name in sorted(set(graces) - names):
        problems.append(f"{rel}'s GRACES watches {name}, which jobs.tf's slot table does not hold: "
                        "it would report that Job missing on every run")
    for row in rows:
        if row["name"] not in graces:
            continue
        try:
            every = module.cadence(row["schedule"])
        except module.WatchError as exc:
            problems.append(f"{rel} cannot judge {row['name']}: {exc}")
            continue
        if not graces[row["name"]] < every:
            problems.append(f"{rel} gives {row['name']} a grace of {graces[row['name']]}, not under its "
                            f"{every} cadence: a whole missed run would pass unseen")
        zone, year = ZoneInfo(row["timezone"]), dt.date.today().year
        offsets = [dt.datetime(year, month, 15, 12, tzinfo=zone).utcoffset() for month in (1, 7)]
        floor = lag + max(offsets) - min(offsets)
        if graces[row["name"]] < floor:
            problems.append(f"{rel} gives {row['name']} a grace of {graces[row['name']]}, under its {floor} floor "
                            f"(START_LAG, plus {max(offsets) - min(offsets)} of daylight saving in "
                            f"{row['timezone']}): Scaleway's usual lateness would alarm")
    return problems


def check_job_schedule_lockstep(
    jobs_tf: Path | None = None, run_sh: Path | None = None, wrangler: Path | None = None,
    watch: Path | None = None,
) -> CheckResult:
    """Each Scaleway Job runs a real `cron/run.sh` slot, ends in time, stays clear of the freshener, and is watched.

    `infra/scaleway/jobs.tf`'s `scheduled_jobs` table (`mirror-sync` and `evening-push`) copies facts that live in
    `cron/run.sh` and `infra/garmin-token-freshener/wrangler.jsonc`, and `scripts/ci/jobs_watch.py` copies its
    names. Each Job must run a slot `run.sh` has a case for; have a timeout above that slot's worst case
    (every `timeout` cap plus its `-k` grace, summed) and at most `SCALEWAY_JOB_MAX_S`; fit that worst case
    inside its cron cadence; not retry (`RETRYABLE_SLOTS`); and, for `FRESHENER_CLEAR_SLOTS`, fire
    `FRESHENER_MARGIN_MINUTES` or more from every freshener grant on a winter and a summer day. Every row is
    read, in any key order or layout; one that is not `"name" = { ... }` with each of `_JOB_KEYS` a literal
    fails, as does a table with none. The jobs watch's `GRACES` name exactly the table's Jobs, its `cadence`
    reads each one's cron, and each grace is under that cadence and at or above its `START_LAG` plus the
    daylight-saving shift of the Job's timezone (`_jobs_watch_problems`).
    Why: the platform's stop records nothing, a long run meets the next fire, a retry repeats a deterministic
    failure, and a sync during a grant risks clobbering the rotating Garmin token. A Job the watch does not
    name stops starting unseen; one it names that is gone opens its issue on every run; a cron it cannot read
    turns it red; a grace as long as the cadence lets a whole run go missing, and one under the floor alarms on
    a late start or the autumn's longer gap.
    Fix: change `jobs.tf` (or `run.sh`, or the watch's `GRACES`) until the copy matches. The parameters are
    for tests.
    """
    import datetime as dt

    jobs_tf = jobs_tf or _paths.JOBS_TF
    run_sh = run_sh or _paths.ROOT / "cron" / "run.sh"
    wrangler = wrangler or _paths.FRESHENER_WRANGLER
    watch = watch or _paths.JOBS_WATCH
    if not jobs_tf.exists():
        return CheckResult(
            "job-schedule-lockstep", False, "infra/scaleway/jobs.tf is missing — the Scaleway slot table is gone",
        )
    rows, problems = _scaleway_jobs(jobs_tf)
    if not rows and not problems:
        return CheckResult(
            "job-schedule-lockstep", False,
            "infra/scaleway/jobs.tf has no `scheduled_jobs` slot table — nothing to hold",
        )
    table_read_whole = not problems
    code = "\n".join(
        line for line in run_sh.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")
    )
    year = dt.date.today().year
    days = (dt.date(year, 1, 15), dt.date(year, 7, 15))
    for row in rows:
        if int(row["retries"]) > 0 and row["slot"] not in RETRYABLE_SLOTS:
            problems.append(
                f"{row['name']} retries {row['retries']} time(s): a retry repeats a deterministic failure "
                "(a doctor CRITICAL) in full"
            )
        try:
            worst = _run_sh_slot_worst_case_s(code, row["slot"])
        except ValueError as exc:
            problems.append(f"{row['name']}: {exc}")
            continue
        if worst is None:
            problems.append(f"{row['name']} runs slot '{row['slot']}', which cron/run.sh has no case for")
            continue
        try:
            timeout_s = _go_duration_s(row["timeout"])
        except ValueError as exc:
            problems.append(f"infra/scaleway/jobs.tf's {row['name']}: {exc}")
            continue
        if timeout_s <= worst:
            problems.append(
                f"infra/scaleway/jobs.tf gives {row['name']} {row['timeout']} ({timeout_s} s), not above its "
                f"cron/run.sh slot's worst case ({worst} s, every timeout and SIGKILL grace summed): the platform's "
                "stop lands before run.sh's own, and records nothing"
            )
        if timeout_s > SCALEWAY_JOB_MAX_S:
            problems.append(
                f"infra/scaleway/jobs.tf gives {row['name']} {row['timeout']}, over the Job platform's "
                f"{SCALEWAY_JOB_MAX_S} s maximum"
            )
        cadence_s = min(_cron_cadence_s(row["schedule"], row["timezone"], day) for day in days)
        if worst >= cadence_s:
            problems.append(
                f"cron/run.sh's {row['slot']} slot can run {worst} s (its caps and SIGKILL graces summed), not "
                f"inside {row['name']}'s {cadence_s} s cadence: a long run meets the next fire"
            )

    wrangler_text = wrangler.read_text(encoding="utf-8") if wrangler.exists() else ""
    crons_block = re.search(r'"crons"\s*:\s*\[([^\]]*)\]', wrangler_text)
    if crons_block is None:
        problems.append("cannot read the freshener's `crons` in infra/garmin-token-freshener/wrangler.jsonc")
    else:
        grants = re.findall(r'"([^"]+)"', crons_block.group(1))
        seen: set[str] = set()
        for day in days:
            grant_minutes: set[int] = set()
            for grant in grants:
                grant_minutes |= _cron_utc_minutes(grant, "UTC", day)
            for row in rows:
                if row["slot"] not in FRESHENER_CLEAR_SLOTS:
                    continue
                for fire in sorted(_cron_utc_minutes(row["schedule"], row["timezone"], day)):
                    gap = min(min(abs(fire - g), 1440 - abs(fire - g)) for g in grant_minutes)
                    if gap < FRESHENER_MARGIN_MINUTES and row["name"] not in seen:
                        seen.add(row["name"])
                        problems.append(
                            f"{row['name']} fires at {fire // 60:02d}:{fire % 60:02d} UTC on {day:%b %d}, {gap} min "
                            f"from a freshener grant (wrangler.jsonc {grants}) — under the "
                            f"{FRESHENER_MARGIN_MINUTES}-minute margin that keeps a sync off the rotating token lineage"
                        )

    if table_read_whole:  # else a row it could not read would come back as a Job the watch names but jobs.tf lacks
        problems.extend(_jobs_watch_problems(rows, watch))

    if problems:
        return CheckResult(
            "job-schedule-lockstep", False,
            "infra/scaleway/jobs.tf's slot table drifted from what it copies:\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "job-schedule-lockstep", True,
        f"{len(rows)} Scaleway Job(s) run cron/run.sh slots that end inside their timeout and cadence, retry "
        f"nothing, stay {FRESHENER_MARGIN_MINUTES}+ min clear of the freshener where documented, and are each "
        "watched for a missed start.",
    )


#: The owner role's database URL, and the one runtime that may hold it: the Job that runs the migrations.
OWNER_DATABASE_URL = "DATABASE_URL"
OWNER_URL_RUNTIMES = frozenset({"migrate"})
#: The app's variables whose source secret var.app_database_endpoint places (secrets.tf's override map),
#: and the role every such source logs in as: the runtime role, never the owner.
APP_DB_OVERRIDES = frozenset({"APP_DATABASE_URL", "DB_PROBE_URL"})
RUNTIME_DB_ROLE = "traen_app"
#: The variable the Anthropic SDK reads its key from (``traen/app/server.py``'s preflight names its other forms).
ANTHROPIC_KEY = "ANTHROPIC_API_KEY"
#: The code that reads each secret: a module (read once it is imported) or a module's function (once
#: that function, or its module, is imported). Pinned to the code by
#: tests/traen/harness/test_harness_runtime_secrets.py. A model key is not here: the configured
#: refs say which keys are read, each by its provider's driver (``MODEL_DRIVERS``).
SECRET_READERS: dict[str, tuple[str, ...]] = {
    "APP_DATABASE_URL": ("traen.db.session",),
    OWNER_DATABASE_URL: (
        "traen.db.migrate.run_migrations",
        "traen.db.readonly_grants.refresh_readonly_grants",
        "traen.db.readonly_grants.refresh_append_only",
    ),
    "DB_PROBE_URL": ("traen.app.db_probe.start_db_probe",),
    "SESSION_SECRET": ("traen.app.server", "traen.app.mcp.oauth", "traen.app.mcp.brief_token"),
    "FRESHENER_KEY": ("traen.app.garmin_internal",),
    "GARMIN_VAULT_KEY": ("traen.garmin.vault",),
    "GOOGLE_CLIENT_ID": ("traen.app.web_login",),
    "GOOGLE_CLIENT_SECRET": ("traen.app.web_login",),
    "VAPID_PRIVATE_KEY": ("traen.integrations.webpush",),
    "VAPID_SUBJECT": ("traen.integrations.webpush",),
    "META_RELAY_KEY": ("traen.llm.drivers.openai",),
}
#: The driver module that serves each model provider, and so reads its key.
MODEL_DRIVERS: dict[str, str] = {
    "anthropic": "traen.llm.drivers.anthropic",
    "openai": "traen.llm.drivers.openai",
    "meta": "traen.llm.drivers.openai",
}
#: The one-off operator commands a Job runs as a contextual run with its own startup command
#: (operations.md, "Scheduled work"), on the secrets of that Job's row.
CONTEXTUAL_COMMANDS: dict[str, tuple[str, ...]] = {"migrate": ("notify", "users")}

#: How a runtime's secrets must be wired, each expression with its whitespace collapsed: the container's
#: map, each Job's one `dynamic "secret_reference"` block (its row's index in ``{key}``), and the two
#: parts of `app_secret_sources`.
_CONTAINER_SECRETS = re.compile(
    r"\{ for (\w+), (\w+) in local\.app_secret_sources : \1 => "
    r"base64decode\(data\.scaleway_secret_version\.runtime\[\2\]\.data\) \}"
)
_JOB_SECRETS = (
    "for_each = toset(local.runtime_secrets{key}) content {{ "
    "secret_id = local.secret_ids[secret_reference.value] environment = secret_reference.value }}"
)
_APP_ROW_PART = re.compile(r"\{ for (\w+) in local\.runtime_secrets\.app : \1 => \1(?: if .+)? \}")
_APP_OVERRIDE = re.compile(r"local\.app_db_url_sources\[.+\]")


def _hcl_string_end(code: str, start: int) -> int:
    """The index just past the string literal that opens at ``start``."""
    i = start + 1
    while i < len(code) and code[i] not in '"\n':
        i += 2 if code[i] == "\\" else 1
    return min(i + 1, len(code))


def _hcl_code(text: str) -> str:
    """HCL with its comments dropped and each heredoc reduced to ``""``, strings kept."""
    out: list[str] = []
    i = 0
    while i < len(text):
        heredoc = re.match(r"<<-?([A-Z]+)\n", text[i:i + 40]) if text.startswith("<<", i) else None
        if text[i] == '"':
            end = _hcl_string_end(text, i)
            out.append(text[i:end])
            i = end
        elif heredoc:
            close = re.compile(rf"^\s*{heredoc[1]}\s*$", re.M).search(text, i + heredoc.end())
            out.append('""')
            i = close.end() if close else len(text)
        elif text[i] == "#" or text.startswith("//", i):
            end = text.find("\n", i)
            i = end if end >= 0 else len(text)
        elif text.startswith("/*", i):
            end = text.find("*/", i)
            i = end + 2 if end >= 0 else len(text)
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _hcl_masked(code: str, *, strings: bool = False) -> str:
    """``code`` with every bracket's contents blanked, same length: a regex over it sees only the
    top-level syntax, at ``code``'s offsets (a string at the top level is kept, for a block label,
    unless ``strings``)."""
    out = list(code)
    depth = i = 0
    while i < len(code):
        if code[i] == '"':
            end = _hcl_string_end(code, i)
            if depth or strings:
                out[i:end] = " " * (end - i)
            i = end
            continue
        if code[i] in "([{":
            depth += 1
            out[i] = code[i] if depth == 1 else " "
        elif code[i] in ")]}":
            depth = max(depth - 1, 0)
            out[i] = code[i] if depth == 0 else " "
        elif depth:
            out[i] = " "
        i += 1
    return "".join(out)


def _hcl_attrs(body: str, name: str) -> list[str]:
    """The expressions assigned to ``name`` at the top level of a block body (or a file)."""
    masked = _hcl_masked(body)
    out = []
    for match in re.finditer(rf"^[ \t]*\"?{re.escape(name)}\"?[ \t]*=(?!=)", masked, flags=re.M):
        end = masked.find("\n", match.end())
        out.append(body[match.end():end if end >= 0 else len(body)].strip().rstrip(","))
    return out


def _hcl_blocks(body: str, header: str) -> list[tuple[tuple[str, ...], str]]:
    """The top-level blocks of a body whose header (type and labels) matches the regex ``header``:
    each as (its header's groups, its body)."""
    masked = _hcl_masked(body)
    out = []
    for match in re.finditer(rf"^[ \t]*{header}[ \t]*\{{", masked, flags=re.M):
        opened = match.end() - 1
        out.append((match.groups(), body[opened + 1:masked.find("}", opened)]))
    return out


def _hcl_parts(expr: str, call: str) -> list[str] | None:
    """The arguments of ``call(...)`` when ``expr`` is that call, each stripped."""
    if not (expr.startswith(f"{call}(") and expr.endswith(")")):
        return None
    inner = expr[len(call) + 1:-1]
    cuts = [i for i, char in enumerate(_hcl_masked(inner)) if char == ","]
    pieces = [inner[a + 1:b].strip() for a, b in zip([-1, *cuts], [*cuts, len(inner)])]
    return [piece for piece in pieces if piece]


def _flat(expr: str) -> str:
    """``expr`` with every run of whitespace one space, to compare an expression whatever its layout."""
    return " ".join(expr.split())


def _hcl_entries(expr: str) -> tuple[dict[str, str], list[str]]:
    """A ``{ KEY = value, ... }`` literal's entries, each value as written (so a nested map keeps its
    line breaks), and the parts of it that are no entry (a ``for`` expression, say); both empty if
    ``expr`` is not one. Entries end at a comma or line break outside any bracket or string."""
    if not (expr.startswith("{") and expr.endswith("}")):
        return {}, []
    inner = expr[1:-1]
    cuts = [i for i, char in enumerate(_hcl_masked(inner, strings=True)) if char in ",\n"]
    out: dict[str, str] = {}
    others: list[str] = []
    for a, b in zip([-1, *cuts], [*cuts, len(inner)]):
        entry = re.fullmatch(r'\s*"?([A-Za-z0-9_-]+)"?\s*=(?![=>])\s*(.*?)\s*', inner[a + 1:b], flags=re.S)
        if entry:
            out[entry[1]] = entry[2]
        elif inner[a + 1:b].strip():
            others.append(_flat(inner[a + 1:b]))
    return out, others


def _hcl_map(expr: str) -> dict[str, str]:
    """A ``{ KEY = value, ... }`` literal's entries (``_hcl_entries``), each value with its whitespace
    collapsed (``_flat``), its other parts dropped."""
    return {key: _flat(value) for key, value in _hcl_entries(expr)[0].items()}


def _hcl_strings(expr: str) -> list[str]:
    """The string literals in ``expr``, in order."""
    return re.findall(r'"([^"\n]*)"', expr)


class _Scaleway:
    """infra/scaleway's Terraform, comments dropped: its locals, resources and variables."""

    def __init__(self, files: dict[str, Path]):
        self.code = {name: _hcl_code(path.read_text(encoding="utf-8")) for name, path in files.items()
                     if path.exists()}

    def local(self, name: str) -> str | None:
        for code in self.code.values():
            for _, body in _hcl_blocks(code, "locals"):
                found = _hcl_attrs(body, name)
                if found:
                    return found[0]
        return None

    def blocks(self, kind: str, label: str | None = None) -> dict[str, str]:
        """Each top-level ``kind`` block (of type ``label``, for a resource or data source) by its name."""
        header = rf'{kind}[ \t]+"{label}"[ \t]+"(\w+)"' if label else rf'{kind}[ \t]+"(\w+)"'
        return {groups[0]: body for code in self.code.values() for groups, body in _hcl_blocks(code, header)}

    def attr(self, body: str, name: str) -> str:
        found = _hcl_attrs(body, name)
        return " ".join(found[0].split()) if found else ""


def _runtime_secrets(secrets_tf: Path) -> tuple[dict[str, list[str]], list[str]]:
    """infra/scaleway/secrets.tf's ``runtime_secrets`` table, runtime => the names it receives (empty if
    there is none), and each part of it that is not literal: the table must be a map of rows and each
    row a list of quoted names, since an expression (``concat(..., keys(local.db_url_targets))``) adds
    names no reader of the text sees."""
    table = _Scaleway({"secrets.tf": secrets_tf}).local("runtime_secrets")
    if table is None:
        return {}, []
    if not (table.startswith("{") and table.endswith("}")):
        return {}, [f"runtime_secrets is `{_flat(table)[:100]}`, not a literal map of rows"]
    entries, others = _hcl_entries(table)
    problems = [f"runtime_secrets holds `{other[:100]}`, which is not a `runtime = [names]` row" for other in others]
    rows: dict[str, list[str]] = {}
    for runtime, value in entries.items():
        items = value[1:-1].split(",") if value.startswith("[") and value.endswith("]") else [value]
        if not all(re.fullmatch(r'\s*(?:"[A-Za-z0-9_]+")?\s*', item) for item in items):
            problems.append(
                f"the row {runtime} is `{_flat(value)[:100]}`, not a list of quoted names: what it adds no check "
                "can read"
            )
        rows[runtime] = _hcl_strings(value)
    return rows, problems


def _defined_secrets(tf: _Scaleway, problems: list[str]) -> tuple[set[str], dict[str, str]]:
    """The secret names ``local.secret_ids`` can look up, and ``db_url_targets``' name => role."""
    targets = {
        name: (_hcl_strings(_hcl_map(row).get("role", "")) or [""])[0]
        for name, row in _hcl_entries(tf.local("db_url_targets") or "")[0].items()
    }
    copied_var = tf.blocks("variable").get("copied_secret_names", "")
    sources = {
        "var.copied_secret_names": set(_hcl_strings(_hcl_attrs(copied_var, "default")[0] if copied_var else "")),
        "toset(keys(local.db_url_targets))": set(targets),
    }
    resources = tf.blocks("resource", "scaleway_secret")
    defined: set[str] = set()
    for part in _hcl_parts(tf.local("secret_ids") or "", "merge") or [""]:
        loop = re.fullmatch(r"\{ for (\w+), (\w+) in scaleway_secret\.(\w+) : \1 => \2\.id \}", _flat(part))
        if loop:
            body = resources.get(loop[3], "")
            names = sources.get(tf.attr(body, "for_each"))
            if names is None or tf.attr(body, "name") != "each.key":
                problems.append(f"secret_ids reads scaleway_secret.{loop[3]}, whose names this check cannot read")
            defined |= names or set()
            continue
        entries = _hcl_map(part)
        for key, value in entries.items():
            ref = re.fullmatch(r"scaleway_secret\.(\w+)\.id", value)
            if not ref or tf.attr(resources.get(ref[1], ""), "name") != f'"{key}"':
                problems.append(f"secret_ids maps {key} to {value}, not to the scaleway_secret named {key}")
            else:
                defined.add(key)
        if not entries:
            problems.append(f"secret_ids holds `{_flat(part)}`, a part this check cannot read")
    return defined, targets


def _plain_env_problems(tf: _Scaleway, secret_names: set[str]) -> list[str]:
    """Where a secret could reach a runtime through its plain environment: the container's
    ``environment_variables`` and each Job's ``env`` must be ``local.plain_env`` (or absent), and that
    local holds only literals and non-sensitive variables, under no secret's name."""
    problems: list[str] = []
    for kind, attr in (("scaleway_container", "environment_variables"), ("scaleway_job_definition", "env")):
        for name, body in tf.blocks("resource", kind).items():
            if tf.attr(body, attr) not in ("", "local.plain_env"):
                problems.append(f"{kind}.{name}'s {attr} is `{tf.attr(body, attr)[:100]}`, not `local.plain_env`")
    plain = tf.local("plain_env") or ""
    sensitive = {name for name, body in tf.blocks("variable").items() if tf.attr(body, "sensitive") == "true"}
    for key in sorted(set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=(?![=>])", plain))):
        if key.upper() in secret_names:
            problems.append(f"plain_env sets {key}, a secret's name: a secret goes in a runtime's row")
    unquoted = re.sub(r'"[^"\n]*"', lambda m: m[0] if "${" in m[0] else '""', plain)
    for scope, attr in sorted(set(re.findall(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)", unquoted))):
        if scope != "var" or attr in sensitive:
            problems.append(
                f"plain_env reads `{scope}.{attr}`: the plain environment holds literals and non-sensitive "
                "variables only, so no secret value reaches a runtime outside its row"
            )
    return problems


def _wiring_problems(tf: _Scaleway, rows: dict[str, list[str]], targets: dict[str, str]) -> list[str]:
    """Where a runtime's secrets are wired other than from its own row of the table."""
    problems: list[str] = []
    containers = tf.blocks("resource", "scaleway_container")
    if len(containers) != 1:
        problems.append(f"infra/scaleway defines {len(containers)} containers; the table has one app row")
    for name, body in containers.items():
        if not _CONTAINER_SECRETS.fullmatch(tf.attr(body, "secret_environment_variables")):
            problems.append(
                f"scaleway_container.{name}'s secret_environment_variables is not `{{ for variable, source in "
                "local.app_secret_sources : variable => base64decode(data.scaleway_secret_version.runtime[source]"
                ".data) }`"
            )
        if tf.attr(body, "command") or tf.attr(body, "args"):
            problems.append(f"scaleway_container.{name} overrides the image's command, which this check reads")
    lookup = tf.blocks("data", "scaleway_secret_version").get("runtime", "")
    if (tf.attr(lookup, "for_each"), tf.attr(lookup, "secret_id")) != (
            "toset(values(local.app_secret_sources))", "local.secret_ids[each.key]"):
        problems.append(
            'data "scaleway_secret_version" "runtime" does not read `local.secret_ids[each.key]` for each of '
            "`toset(values(local.app_secret_sources))`"
        )

    parts = _hcl_parts(tf.local("app_secret_sources") or "", "merge")
    overrides = _hcl_map(parts[1]) if parts and len(parts) == 2 else {}
    if not parts or len(parts) != 2 or not _APP_ROW_PART.fullmatch(_flat(parts[0])):
        problems.append(
            "app_secret_sources is not `merge({ for name in local.runtime_secrets.app : name => name [if ...] }, "
            "{ the override map })`"
        )
    if set(overrides) != APP_DB_OVERRIDES or not all(_APP_OVERRIDE.fullmatch(v) for v in overrides.values()):
        problems.append(
            f"app_secret_sources' override map sets {sorted(overrides)}, not {sorted(APP_DB_OVERRIDES)} each from "
            "local.app_db_url_sources[...]: the app would receive a name its row does not hold"
        )
    for name in sorted(APP_DB_OVERRIDES - set(rows.get("app", []))):
        problems.append(f"the app's row lacks {name}, which app_secret_sources' override map sets")
    for endpoint, value in _hcl_map(tf.local("app_db_url_sources") or "").items():
        source = (_hcl_strings(value) or [value])[0]
        if targets.get(source) != RUNTIME_DB_ROLE:
            problems.append(
                f"app_db_url_sources' {endpoint} source {source} is not a db_url_targets URL of the "
                f"{RUNTIME_DB_ROLE} role"
            )

    for name, body in tf.blocks("resource", "scaleway_job_definition").items():
        scheduled = tf.attr(body, "for_each") == "local.scheduled_jobs"
        runtime = (_hcl_strings(tf.attr(body, "name")) or [None])[0]
        if scheduled and tf.attr(body, "name") != "each.key":
            problems.append(f"scaleway_job_definition.{name} runs the slot table, but is not named `each.key`")
        if not scheduled and (runtime is None or tf.attr(body, "for_each") or tf.attr(body, "count")):
            problems.append(f"scaleway_job_definition.{name} is neither the slot table's nor one named Job")
            continue
        if tf.attr(body, "command") or tf.attr(body, "args"):
            problems.append(f"scaleway_job_definition.{name} sets a command or args beside its startup command")
        if scheduled:
            key = "[each.key]"
        else:
            key = f".{runtime}" if re.fullmatch(r"\w+", runtime) else f'["{runtime}"]'
        refs = _hcl_blocks(body, r'dynamic[ \t]+"secret_reference"')
        if _hcl_blocks(body, "secret_reference") or len(refs) != 1 or \
                " ".join(refs[0][1].split()) != _JOB_SECRETS.format(key=key):
            problems.append(
                f"scaleway_job_definition.{name} does not take its secrets from one `dynamic \"secret_reference\"` "
                f"block, {_JOB_SECRETS.format(key=key)}"
            )
    return problems


def _runtime_commands(
    tf: _Scaleway, jobs_tf: Path, dockerfile: Path, run_sh: Path, problems: list[str],
) -> dict[str, list[str]]:
    """Each runtime's `traen` commands: the image's CMD for the app, each Job's startup command (through
    cron/run.sh's slot for the slot table's) plus its ``CONTEXTUAL_COMMANDS``."""
    import json

    def traen_words(text: str) -> list[str]:
        return re.findall(r"\btraen\s+([a-z][a-z_-]*)", text)

    commands: dict[str, list[str]] = {}
    cmd_lines = re.findall(r"^CMD\s+(\[.*\])\s*$", dockerfile.read_text(encoding="utf-8"), flags=re.M)
    try:
        cmd = json.loads(cmd_lines[-1]) if cmd_lines else []
    except ValueError:
        cmd = []
    if cmd[:1] != ["traen"] or len(cmd) < 2:
        problems.append(f"the Dockerfile's CMD is {cmd}, not a `traen` command: the app's code is unknown")
    commands["app"] = cmd[1:2]
    run_code = "\n".join(
        line for line in run_sh.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")
    )
    slots = dict(re.findall(r"^\s*([a-z|]+)\)\n(.*?)^\s*;;", run_code, flags=re.M | re.S))
    rows, unread = _scaleway_jobs(jobs_tf)
    problems += [f"infra/scaleway/jobs.tf: {problem}" for problem in unread]
    scheduled = {row["name"]: row["slot"] for row in rows}
    for name, body in tf.blocks("resource", "scaleway_job_definition").items():
        start = tf.attr(body, "startup_command")
        if tf.attr(body, "for_each") == "local.scheduled_jobs":
            if start != '["sh", "/app/cron/run.sh", each.value.slot]':
                problems.append(f"scaleway_job_definition.{name} does not run `sh /app/cron/run.sh <slot>`")
            for runtime, slot in scheduled.items():
                body_of_slot = next((b for label, b in slots.items() if slot in label.split("|")), "")
                commands[runtime] = traen_words(body_of_slot)
        else:
            runtime = (_hcl_strings(tf.attr(body, "name")) or [name])[0]
            if not re.fullmatch(r'\[(?: ?"[^"$\n]*" ?,?)*\]', start):
                problems.append(
                    f"scaleway_job_definition.{name}'s startup_command is `{start[:100]}`, not a list of literal "
                    "strings: this check reads its commands there"
                )
            commands[runtime] = traen_words(" ".join(_hcl_strings(start)))
    for runtime, extra in CONTEXTUAL_COMMANDS.items():
        if runtime in commands:
            commands[runtime] += extra
        else:
            problems.append(f"CONTEXTUAL_COMMANDS names {runtime}, a Job Terraform does not define")
    for runtime, words in sorted(commands.items()):
        if not words:
            problems.append(f"{runtime} runs no `traen` command this check can read")
    return commands


def _import_reach(entries: list[str]) -> tuple[set[str], set[str]]:
    """What the code of ``entries`` (modules) can reach by import: the modules it loads, and the
    names it imports from them (a module imported whole counts for all its names). Imports inside
    functions count; so does a ``"module:attr"`` string (a uvicorn factory)."""
    modules: set[str] = set()
    names: set[str] = set()
    stack = list(entries)

    def take(module: str, wholesale: bool) -> None:
        stack.append(module)
        if wholesale:
            names.add(f"{module}.*")

    while stack:
        module = stack.pop()
        if module in modules or not module.startswith("traen"):
            continue
        path = _module_file(module)
        if path is None:
            continue
        modules.add(module)
        stack.extend(".".join(module.split(".")[:i]) for i in range(1, module.count(".") + 1))
        package = _package_of(path)
        for node in walked(parsed(path)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    take(alias.name, wholesale=True)
            elif isinstance(node, ast.ImportFrom) and (base := resolve_from(node, package)):
                take(base, wholesale=False)
                for alias in node.names:
                    qualified = f"{base}.{alias.name}"
                    if _module_file(qualified):
                        take(qualified, wholesale=True)
                    else:
                        names.add(qualified)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and \
                    re.fullmatch(r"traen(\.\w+)+(:\w+)?", node.value):
                module_name, _, attr = node.value.partition(":")
                take(module_name, wholesale=not attr)
                if attr:
                    names.add(f"{module_name}.{attr}")
    return modules, names


def _reaches(reader: str, modules: set[str], names: set[str]) -> bool:
    """Whether code that reaches ``modules`` and ``names`` (``_import_reach``) reaches ``reader``."""
    if _module_file(reader):
        return reader in modules
    module = reader.rsplit(".", 1)[0]
    return reader in names or f"{module}.*" in names


def _model_keys(tf: _Scaleway, problems: list[str]) -> tuple[dict[str, set[str]], dict[str, str]]:
    """The model keys the configured refs need: key => the driver modules that read it, and key => the
    first ref field needing it. The refs are their defaults, Terraform setting none (held here)."""
    from traen.app.server import model_ref_fields
    from traen.config import TraenSettings
    from traen.llm.models import Provider, resolve

    refs = model_ref_fields()
    plain = set(re.findall(r"\b([A-Z][A-Z0-9_]*)\s*=", tf.local("plain_env") or ""))
    for field in sorted(field for field in refs if field.upper() in plain):
        problems.append(f"plain_env sets {field.upper()}: this check reads the refs' defaults, Terraform no ref")
    readers: dict[str, set[str]] = {}
    needed: dict[str, str] = {}
    for field in refs:
        spec = resolve(TraenSettings.model_fields[field].default)
        key = spec.api_key_env or (ANTHROPIC_KEY if spec.provider == Provider.ANTHROPIC else None)
        driver = MODEL_DRIVERS.get(spec.provider)
        if driver is None:
            problems.append(f"{field}'s provider {spec.provider} has no driver in MODEL_DRIVERS")
        if key:
            readers.setdefault(key, set()).update([driver] if driver else [])
            needed.setdefault(key, field)
    return readers, needed


def check_runtime_secrets(
    secrets_tf: Path | None = None, jobs_tf: Path | None = None, scaleway_dir: Path | None = None,
    dockerfile: Path | None = None, run_sh: Path | None = None,
) -> CheckResult:
    """Each Scaleway runtime receives only defined secrets its code reads, and only `migrate` the owner's URL.

    `infra/scaleway/secrets.tf`'s `runtime_secrets` table names, per runtime (the app container, each Job of
    `jobs.tf`'s slot table, each named Job such as `migrate`), the variables it receives. Held here:
    - **Rows**: one per runtime Terraform defines, no other; the table a literal map, each row a literal
      list of quoted names.
    - **Wiring**: the container's secret map iterates `local.app_secret_sources`, which is its row by
      identity plus an override map setting exactly `APP_DB_OVERRIDES`, each from `app_db_url_sources`,
      whose sources are `RUNTIME_DB_ROLE` URLs; each Job has one `dynamic "secret_reference"` block over
      its own row, and no other. The container's `environment_variables` and each Job's `env` are
      `local.plain_env`, which holds literals and non-sensitive variables under no secret's name; the
      container sets no command or args, a Job none beside its startup command, which is the slot
      table's `run.sh` line or a list of literal strings. In the lock's provider those are every
      attribute that sets a runtime's environment or command line; a secret handed to Terraform as a
      non-sensitive variable's value is beyond this check.
    - **Defined**: every name (an override's sources in its place) is a secret `local.secret_ids` can look
      up: `copied_secret_names`, `db_url_targets`, or a `scaleway_secret` of that literal name.
    - **Owner URL**: `DATABASE_URL` in each of `OWNER_URL_RUNTIMES`' rows, and in no other.
    - **Read**: every name is read by the code its runtime runs. A runtime's commands are the image's CMD
      (the app), cron/run.sh's slot (the slot table) or the startup command, plus `CONTEXTUAL_COMMANDS`;
      its code is what each `traen/commands/<command>.py` reaches by import. A name is read when that code
      reaches one of its `SECRET_READERS`, or, for a model key, the driver of a configured ref that needs
      it (the refs' defaults: Terraform sets no ref, which is held too).
    - **Model keys**: the app's row holds every configured ref's key, without which the boot preflight
      refuses to serve (`traen/app/server.py`).
    Not held: reach is by import, not by call, so code a command imports and never runs counts as read
    (`traen sync` reaches the migration code through `traen/db/tenancy.py`: hence the owner rule); nor
    that a row holds every name its code needs, beyond the model keys.
    Why: a secret a runtime holds and never reads is exposure for nothing, and the owner role owns the
    schema, so a serving process holding its URL is one unset variable from serving as the table owner.
    Fix: change the row, the wiring or the code (and `SECRET_READERS`) until they agree. The parameters
    are for tests.
    """
    scaleway_dir = scaleway_dir or _paths.SCALEWAY
    files = {path.name: path for path in sorted(scaleway_dir.glob("*.tf"))}
    files[_paths.SECRETS_TF.name] = secrets_tf or _paths.SECRETS_TF
    files[_paths.JOBS_TF.name] = jobs_tf or _paths.JOBS_TF
    tf = _Scaleway(files)
    rows, problems = _runtime_secrets(files[_paths.SECRETS_TF.name])
    if not rows:
        return CheckResult(
            "runtime-secrets", False,
            "infra/scaleway/secrets.tf has no `runtime_secrets` table in its one-row-per-runtime shape — "
            "nothing to hold" + "".join(f"\n  - {p}" for p in problems),
        )
    commands = _runtime_commands(tf, files[_paths.JOBS_TF.name], dockerfile or _paths.ROOT / "Dockerfile",
                                 run_sh or _paths.ROOT / "cron" / "run.sh", problems)
    for runtime in sorted(commands.keys() - rows.keys()):
        problems.append(f"{runtime} has no row: Terraform defines it, so the table must say what it receives")
    for runtime in sorted(rows.keys() - commands.keys()):
        problems.append(f"the row {runtime} names no runtime Terraform defines")

    from traen.llm.models import REGISTRY

    defined, targets = _defined_secrets(tf, problems)
    problems += _wiring_problems(tf, rows, targets)
    model_key_names = {spec.api_key_env for spec in REGISTRY.values() if spec.api_key_env} | {ANTHROPIC_KEY}
    problems += _plain_env_problems(tf, defined | APP_DB_OVERRIDES | set(SECRET_READERS) | model_key_names)
    for runtime, names in sorted(rows.items()):
        undefined = sorted(set(names) - defined - (APP_DB_OVERRIDES if runtime == "app" else set()))
        if undefined:
            problems.append(f"{runtime} receives {undefined}, which Terraform defines no secret for")
        if OWNER_DATABASE_URL in names and runtime not in OWNER_URL_RUNTIMES:
            problems.append(
                f"{runtime} receives {OWNER_DATABASE_URL}, the owner role's URL: only {sorted(OWNER_URL_RUNTIMES)} "
                "runs the migrations"
            )
        if runtime in OWNER_URL_RUNTIMES and OWNER_DATABASE_URL not in names:
            problems.append(
                f"{runtime}'s row lacks {OWNER_DATABASE_URL}: the migrations and the grant steps run as the owner "
                "role, and without it they would run as the runtime role"
            )

    model_keys, needed = _model_keys(tf, problems)
    for key, field in sorted(needed.items()):
        if key not in rows.get("app", []):
            problems.append(
                f"app does not receive {key}, which {field}'s model needs: the boot preflight refuses to serve"
            )

    for runtime, names in sorted(rows.items()):
        if runtime not in commands:
            continue
        words = commands[runtime]
        modules, imported = _import_reach([f"traen.commands.{word.replace('-', '_')}" for word in words])
        for word in words:
            if f"traen.commands.{word.replace('-', '_')}" not in modules:
                problems.append(f"{runtime} runs `traen {word}`, which has no module in traen/commands/")
        for name in sorted(set(names)):
            readers = SECRET_READERS.get(name, ()) + tuple(sorted(model_keys.get(name, ())))
            if not readers:
                problems.append(
                    f"{runtime} receives {name}, which no code reads: not in SECRET_READERS, and no configured "
                    "model ref needs it"
                )
            elif not any(_reaches(reader, modules, imported) for reader in readers):
                problems.append(
                    f"{runtime} receives {name}, which its code (traen {', traen '.join(words)}) never reads: it "
                    f"reaches none of {list(readers)}"
                )

    if problems:
        return CheckResult(
            "runtime-secrets", False,
            "infra/scaleway/secrets.tf's runtime_secrets drifted from Terraform or the code:\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "runtime-secrets", True,
        f"{len(rows)} runtimes receive, as wired, only secrets Terraform defines and their code reads; "
        f"{OWNER_DATABASE_URL} reaches {sorted(OWNER_URL_RUNTIMES)} alone, and the app holds its models' keys.",
    )


def check_terraform_valid() -> CheckResult:
    """infra/scaleway must stay formatted, initialisable, valid Terraform, and pass its tests (m002).

    Runs ``terraform fmt -check -recursive``, ``init -backend=false -lockfile=readonly``, ``validate``
    and ``test`` in ``infra/scaleway``, in a throwaway ``TF_DATA_DIR``: no backend, no credentials,
    an operator's ``.terraform`` left unread and the committed lock file unchanged. ``test`` runs
    ``infra/scaleway/tests/*.tftest.hcl``, which plan on a mock Scaleway provider (the lock's
    version), so it reads and creates nothing. Full tier only (``init`` downloads providers). No
    ``terraform`` on PATH fails in CI (``checks.yml`` installs it) and skips locally, saying so.
    Why: a pull request does not plan (the deployer key is ``main``'s alone, in the ``production``
    environment), so otherwise a Terraform error would surface only in ``infra.yml``'s apply on
    ``main``.
    Fix: run ``terraform fmt -recursive`` in ``infra/scaleway``, fix what ``validate`` or a failed
    test run reports, and commit the lock file's update with any provider change.
    """
    tf_dir = _paths.ROOT / "infra" / "scaleway"
    if not tf_dir.exists():
        return CheckResult("terraform-valid", True, "no infra/scaleway to validate.")
    exe = shutil.which("terraform")
    if exe is None:
        if os.environ.get("CI"):
            return CheckResult(
                "terraform-valid", False,
                "terraform is not on PATH in CI — checks.yml's harness job must set it up (hashicorp/setup-terraform), "
                "or this guard passes by not running",
            )
        return CheckResult("terraform-valid", True, "skipped locally: no terraform on PATH (CI runs this guard).")
    steps = (
        ["fmt", "-check", "-recursive", "-no-color"],
        ["init", "-backend=false", "-lockfile=readonly", "-input=false", "-no-color"],
        ["validate", "-no-color"],
        ["test", "-no-color"],
    )
    with tempfile.TemporaryDirectory(prefix="traen-tf-") as data_dir:
        env = {**os.environ, "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1",
               "TF_DATA_DIR": data_dir}
        for args in steps:
            # Decoded as UTF-8, a bad byte replaced, as `gate._run` does: the locale's codec raises
            # on one byte it cannot map (round 2's survey, K-20).
            result = subprocess.run([exe, f"-chdir={tf_dir}", *args], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", env=env, timeout=600)
            if result.returncode != 0:
                output = (result.stdout + result.stderr)[-3000:]
                return CheckResult(
                    "terraform-valid", False, f"`terraform {' '.join(args)}` failed in infra/scaleway:\n{output}",
                )
    return CheckResult(
        "terraform-valid", True,
        "infra/scaleway is formatted, initialises without a backend, validates, and passes its mock-provider tests.",
    )


def check_automerge_gate_lockstep() -> CheckResult:
    """`auto-merge.yml` demands exactly the gate jobs `checks.yml` makes `deploy` need.

    The gate set is `checks.yml`'s `deploy` job `needs:` minus `changes`. Their job `name:` fields must equal
    the names the `gates` step of `auto-merge.yml`'s `merge` job requires (`.name == "…"`), and a gate job or a
    job it needs, at any depth, must run `scripts/harness/check_repo.py`, the only place the suite and ruff run.
    Why: a `checks` run concludes `success` even when its gate jobs were skipped, so auto-merge names the
    jobs it needs green, and those names are copies. A name no run produces stalls every green PR; a gate
    job left out lets a PR merge without the evidence its deploy waits for.
    Fix: rename or add the job in both files together.
    Incident: #124 — a draft PR's run concluded `success` with its gate jobs skipped; it sat unmerged.
    """
    import yaml

    wf_dir = _paths.ROOT / ".github" / "workflows"
    checks = yaml.safe_load((wf_dir / "checks.yml").read_text(encoding="utf-8"))
    automerge = yaml.safe_load((wf_dir / "auto-merge.yml").read_text(encoding="utf-8"))

    jobs = checks.get("jobs") or {}
    needs = (jobs.get("deploy") or {}).get("needs") or []
    if isinstance(needs, str):
        needs = [needs]
    gate_ids = [job_id for job_id in needs if job_id != "changes"]

    problems: list[str] = []
    gate_names: set[str] = set()
    for job_id in gate_ids:
        if job_id not in jobs:
            problems.append(f"deploy `needs:` {job_id!r}, which checks.yml does not define")
        else:
            gate_names.add(jobs[job_id].get("name", job_id))
    if not gate_ids:
        problems.append("checks.yml's deploy job needs no gate jobs beyond `changes`")

    upstream, queue = set(), list(gate_ids)
    while queue:
        job_id = queue.pop()
        if job_id in upstream or job_id not in jobs:
            continue
        upstream.add(job_id)
        more = jobs[job_id].get("needs") or []
        queue += [more] if isinstance(more, str) else more
    if not any(
        "scripts/harness/check_repo.py" in str(step.get("run") or "")
        for job_id in upstream
        for step in jobs[job_id].get("steps") or []
    ):
        problems.append(
            "no gate job runs scripts/harness/check_repo.py — the suite and ruff run only "
            "inside the harness, so this gate set gates nothing"
        )

    steps = ((automerge.get("jobs") or {}).get("merge") or {}).get("steps") or []
    gates_step = next((s for s in steps if s.get("id") == "gates"), None)
    required: set[str] = set()
    if gates_step is None:
        problems.append("auto-merge.yml has no step with id `gates` — the evidence step is gone")
    else:
        required = set(re.findall(r'\.name == "([^"]+)"', str(gates_step.get("run") or "")))
        if not required:
            problems.append('auto-merge.yml\'s `gates` step requires no job by name (no `.name == "…"`)')

    for name in sorted(required - gate_names):
        problems.append(
            f"auto-merge.yml requires job {name!r}, which is not a deploy-gate job in checks.yml — "
            "no run can produce that evidence, so every green PR would stall open"
        )
    for name in sorted(gate_names - required):
        problems.append(
            f"checks.yml gate job {name!r} is not required by auto-merge.yml's evidence step — "
            "a PR could merge without the evidence a deploy waits for"
        )

    if problems:
        return CheckResult(
            "automerge-gate-lockstep",
            False,
            "auto-merge.yml's gate evidence has drifted from checks.yml's gate jobs "
            "(rename there, rename here):\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "automerge-gate-lockstep",
        True,
        f"auto-merge demands exactly the deploy-gate job(s): {', '.join(sorted(gate_names))}.",
    )


def check_lockfile_covers_dependencies() -> CheckResult:
    """Every dependency `pyproject.toml` declares resolves by name in `uv.lock`.

    Reads `[project].dependencies` and every `optional-dependencies` extra, normalises names (PEP 503) and
    requires each among `uv.lock`'s packages. Names only: version drift within declared ranges is `uv lock`'s
    to referee, and a resolver call would need the network.
    Why: the image and CI install with `uv sync --locked`, exactly `uv.lock`, so a dependency added without
    re-locking does not ship; this moves that failure onto the PR that forgot to re-lock.
    Fix: run `uv lock` and commit `uv.lock`.
    Incident: 2026-08-30 — a stale lock left a newly declared SDK out of the image; a run died on import.
    """
    import tomllib

    def _norm(name: str) -> str:
        return re.sub(r"[-_.]+", "-", name).lower()

    def _req_name(req: str) -> str | None:
        # The distribution name is the leading token — everything before an
        # extra ([...]), a version operator, a space or an env marker.
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", req)
        return _norm(m.group(1)) if m else None

    pyproject = tomllib.loads((_paths.ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject.get("project", {})
    declared: set[str] = set()
    for req in project.get("dependencies", []):
        name = _req_name(req)
        if name:
            declared.add(name)
    for extra_reqs in project.get("optional-dependencies", {}).values():
        for req in extra_reqs:
            name = _req_name(req)
            if name:
                declared.add(name)

    lock_path = _paths.ROOT / "uv.lock"
    if not lock_path.exists():
        return CheckResult("lockfile-covers-deps", False, "uv.lock is missing — run `uv lock` and commit it.")
    lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    locked = {_norm(p["name"]) for p in lock.get("package", []) if "name" in p}

    missing = sorted(declared - locked)
    if missing:
        return CheckResult(
            "lockfile-covers-deps",
            False,
            "uv.lock does not resolve every pyproject dependency — run `uv lock` and commit "
            "it (the deploy surfaces install with `uv sync --locked`, so an unlocked "
            "dependency does not ship):\n" + "\n".join(f"  - {m}" for m in missing),
        )
    return CheckResult(
        "lockfile-covers-deps", True, f"uv.lock resolves all {len(declared)} declared dependencies."
    )


def check_python_pin_lockstep() -> CheckResult:
    """`.python-version` names the Python that every workflow's `setup-python` and the image's base run.

    Reads the first line of `.python-version`, every `python-version:` in `.github/workflows/*.yml`
    and `*.yaml`, and every `FROM python:<version>` in the `Dockerfile`, and requires one `major.minor` across them.
    Why: uv builds a local or cloud session's venv on the version `.python-version` names, CI runs
    the one `setup-python` installs, production the image's base. A test can pass on one and fail on
    another (3.13 strips docstring indentation when it compiles), so drift makes a green gate vouch
    for an interpreter the sessions or the image do not run.
    Fix: change every pin together.
    Incident: 2026-11-21 — with no `.python-version`, a cloud session's venv got the image's default
    3.13 and a docstring test failed there (`WORKLOG D132`).
    """
    root = _paths.ROOT
    pin_file = root / ".python-version"
    lines = pin_file.read_text(encoding="utf-8").split() if pin_file.exists() else []
    if not lines:
        return CheckResult(
            "python-pin-lockstep", False,
            ".python-version is missing or empty: it pins the Python uv builds every venv on (WORKLOG D132).",
        )
    want = lines[0]

    def _minor(version: str) -> str:
        return ".".join(version.split(".")[:2])

    pins: list[tuple[str, str]] = []
    for workflow in _workflow_files(root):
        text = workflow.read_text(encoding="utf-8")
        for match in re.finditer(r"^\s*python-version:\s*[\"']?([0-9][0-9.]*)", text, flags=re.MULTILINE):
            pins.append((f".github/workflows/{workflow.name}", match.group(1)))
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    for match in re.finditer(r"^FROM\s+python:([0-9][0-9.]*)", dockerfile, flags=re.MULTILINE):
        pins.append(("Dockerfile", match.group(1)))
    if not pins:
        return CheckResult(
            "python-pin-lockstep", False,
            "found no `python-version:` in the workflows and no `FROM python:` in the Dockerfile to compare "
            "with .python-version: this check no longer reads what pins CI's and the image's Python.",
        )
    off = [f"  - {where}: {version}" for where, version in pins if _minor(version) != _minor(want)]
    if off:
        return CheckResult(
            "python-pin-lockstep", False,
            f".python-version names {want}; these pins name another Python (change every pin together):\n"
            + "\n".join(off),
        )
    return CheckResult(
        "python-pin-lockstep", True,
        f".python-version {want} matches all {len(pins)} pins (the workflows' setup-python, the image's base).",
    )


#: `uses: owner/repo[/path]@ref  # comment` in a workflow or a composite action.
_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(?P<action>[^@\s#]+)@(?P<ref>[^\s#]+)[ \t]*(?:#[ \t]*(?P<note>\S+))?", re.M)


def check_workflow_hardening(root: Path | None = None) -> CheckResult:
    """Each workflow scopes its token, leaves it out of every checkout, and runs third-party actions by commit.

    Reads `.github/workflows/*.yml` and `*.yaml` and `.github/actions/*/action.yml` (or `.yaml`): GitHub
    runs both extensions. A workflow declares a top-level
    `permissions:`; every `actions/checkout` step sets `persist-credentials: false`; a `uses:` outside
    `actions/` (GitHub's own) and `./` (this repository) names a 40-hex commit followed by a `# vX.Y.Z`
    comment, and each action is pinned to the same commit everywhere. A job that runs
    `dorny/paths-filter` checks out the whole history (`fetch-depth: 0`). `root` is for tests.
    Why: without `permissions:` a job gets the repository's default token; a persisted token sits in
    `.git/config` for every later step (auto-merge runs a PR's migrations); a tag is the publisher's
    to move, and the deploy job runs third-party code beside the production keys. paths-filter
    fetches a compare base the clone lacks, which fails once the token is gone: the first push to
    `main` after the tokens left (2026-11-27) failed `changes`, so the run went red and nothing deployed.
    Fix: add the block or the input; for a pin, `git ls-remote https://github.com/OWNER/REPO
    refs/tags/vX.Y.Z` (the `^{}` line if the tag is annotated), then `uses: OWNER/REPO@<sha>  # vX.Y.Z`
    in every file that uses it.
    """
    import yaml

    base = root if root is not None else _paths.ROOT
    workflows = _workflow_files(base)
    actions = base / ".github" / "actions"
    files = workflows + sorted([*actions.glob("*/action.yml"), *actions.glob("*/action.yaml")])
    problems: list[str] = []
    pins: dict[str, set[tuple[str, str]]] = {}
    for path in files:
        rel = path.relative_to(base).as_posix()
        text = path.read_text(encoding="utf-8")
        doc = yaml.safe_load(text) or {}
        if path in workflows and "permissions" not in doc:
            problems.append(f"{rel} declares no top-level `permissions:`")
        jobs = {name: job for name, job in (doc.get("jobs") or {}).items() if isinstance(job, dict)}
        for name, job in jobs.items():
            job_steps = job.get("steps") or []
            checkouts = [s for s in job_steps if str(s.get("uses", "")).startswith("actions/checkout@")]
            filters = any(str(s.get("uses", "")).startswith("dorny/paths-filter@") for s in job_steps)
            if filters and checkouts and any(
                    str((s.get("with") or {}).get("fetch-depth", 1)) != "0" for s in checkouts):
                problems.append(f"{rel}: job `{name}` runs paths-filter on a shallow checkout "
                                "(`fetch-depth: 0` missing; without its token it cannot fetch the base)")
        steps = [step for job in jobs.values() for step in job.get("steps") or []]
        steps += list((doc.get("runs") or {}).get("steps") or [])
        for step in steps:
            if str(step.get("uses", "")).startswith("actions/checkout@") and \
                    (step.get("with") or {}).get("persist-credentials") is not False:
                problems.append(f"{rel}: a checkout keeps its token (`persist-credentials: false` missing)")
        for match in _USES.finditer(text):
            action, ref, note = match["action"], match["ref"], match["note"]
            if action.startswith(("./", "actions/")):
                continue
            if not re.fullmatch(r"[0-9a-f]{40}", ref) or not (note and re.fullmatch(r"v\d+(\.\d+){1,2}", note)):
                problems.append(f"{rel}: `{action}@{ref}` is not `@<40-hex commit>  # vX.Y.Z`")
                continue
            pins.setdefault(action, set()).add((ref, note))
    for action, refs in sorted(pins.items()):
        if len(refs) > 1:
            shown = ", ".join(sorted(f"{ref[:7]} ({note})" for ref, note in refs))
            problems.append(f"`{action}` is pinned to {len(refs)} commits: {shown}")
    if problems:
        return CheckResult(
            "workflow-hardening", False,
            "the workflows hand out more than they need:\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "workflow-hardening", True,
        f"{len(workflows)} workflows scope their token and keep it out of checkouts; "
        f"{len(pins)} third-party actions each run one pinned commit.",
    )


def check_alembic_single_head() -> CheckResult:
    """The migration graph must have exactly ONE head.

    Reads ``alembic/versions`` through Alembic's own ``ScriptDirectory`` (``alembic.ini``) and opens
    no database, so it runs in ``--fast``: the ``.githooks/pre-push`` hook, every PR run (which checks
    out the PR merged into the current base, where a second head appears) and the ``push: main`` run;
    ``auto-merge.yml`` runs it alone before it merges.
    Why: two heads make ``alembic upgrade head`` ambiguous, so every test errors at schema setup.
    Fix: add a **merge revision** (``down_revision = (head_a, head_b)``, empty upgrade/downgrade).
    Never repoint an existing migration's ``down_revision``: AGENTS.md forbids editing a migration
    already on ``main``.
    Incident: 2026-08-12, #79 — two commuting migrations met on ``main`` and left it red for 19 hours.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(_paths.ROOT / "alembic.ini")))
    heads = sorted(script.get_heads())
    if len(heads) == 1:
        return CheckResult("alembic-single-head", True, f"One migration head ({heads[0]}).")
    if not heads:
        return CheckResult(
            "alembic-single-head",
            False,
            "No migration head at all — the versions directory is empty or unreadable.",
        )
    lines = []
    for head in heads:
        rev = script.get_revision(head)
        lines.append(f"  - {head}  {Path(rev.path).name}  (down_revision = {rev.down_revision!r})")
    return CheckResult(
        "alembic-single-head",
        False,
        f"{len(heads)} migration heads — `alembic upgrade head` is ambiguous and every test "
        "will error at schema setup:\n"
        + "\n".join(lines)
        + "\nFix with a MERGE REVISION whose down_revision is every head above "
        "(empty upgrade/downgrade). Do not repoint an existing migration's down_revision — "
        "editing a migration already on main is forbidden (AGENTS.md).",
    )


#: What a migration module may import AT MODULE LEVEL. The auto-merge gate imports
#: every `alembic/versions/*.py` in an environment holding only `alembic` (and its
#: dependency `sqlalchemy`) — `auto-merge.yml` installs nothing else on purpose, so
#: the single-head check stays a one-second pre-merge gate. A module-level import of
#: anything heavier fails that gate with a `ModuleNotFoundError`, which the gate
#: reports as "most likely two Alembic heads": #130's data migration imported a
#: Pydantic planner at module level on 2026-08-22, its CI was green, and auto-merge
#: refused it. `traen.db.base` is the one precedent (many migrations import it for
#: the `UTCDateTime` column type) and reaches nothing beyond sqlalchemy. Anything
#: else is imported INSIDE `upgrade()` / `downgrade()`, which the gate never runs.
MIGRATION_IMPORT_ALLOWED_ROOTS: frozenset[str] = frozenset({"alembic", "sqlalchemy"})
MIGRATION_IMPORT_ALLOWED_MODULES: frozenset[str] = frozenset({"traen.db.base"})


def check_migration_module_imports(versions_dir: Path | None = None) -> CheckResult:
    """Every migration's MODULE-LEVEL imports resolve in an alembic-only environment.

    Walks the top-level statements of each ``alembic/versions/*.py`` (not function, ``if`` or ``try``
    bodies) and fails a relative import, or any import whose root is not the standard library or in
    ``MIGRATION_IMPORT_ALLOWED_ROOTS`` (``alembic``, ``sqlalchemy``) and that is not exactly
    ``traen.db.base`` (``MIGRATION_IMPORT_ALLOWED_MODULES``); ``from __future__`` is always fine.
    Syntactic: it does not prove the allowed modules stay light. Runs in ``--fast``.
    Why: ``auto-merge.yml`` loads every migration with only ``alembic`` installed, and a heavier
    module-level import fails that step, which reads as "two Alembic heads".
    Fix: import it inside ``upgrade()`` / ``downgrade()``, which the gate never runs. A module-level
    ``if`` or ``try`` is not inspected but still runs in the gate, so it is no fix. ``versions_dir`` is for tests.
    """
    directory = versions_dir if versions_dir is not None else _paths.ROOT / "alembic" / "versions"
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    offences: list[str] = []
    for path in sorted(directory.glob("*.py")):
        tree = parsed(path)
        for node in tree.body:
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # a relative import inside alembic/versions is its own smell
                    offences.append(f"  - {path.name}:{node.lineno}  relative import")
                    continue
                names = [node.module or ""]
            for name in names:
                root = name.split(".")[0]
                if root in stdlib or root in MIGRATION_IMPORT_ALLOWED_ROOTS:
                    continue
                if name in MIGRATION_IMPORT_ALLOWED_MODULES:
                    continue
                offences.append(f"  - {path.name}:{node.lineno}  {name}")
    if offences:
        return CheckResult(
            "migration-imports",
            False,
            "Migration modules import, at MODULE level, something the auto-merge gate's "
            "alembic-only environment cannot resolve (it would refuse the merge as a "
            "misread second head). Import it inside upgrade()/downgrade() instead:" + chr(10)
            + chr(10).join(offences),
        )
    return CheckResult(
        "migration-imports", True, "Every migration's module-level imports are alembic-safe."
    )


#: The database roles no migration may name in SQL it executes (`migration-role-names`).
MIGRATION_ROLE_NAMES = ("claude_readonly", "traen_app", "traen_owner")
_MIGRATION_ROLE = re.compile(r"\b(" + "|".join(MIGRATION_ROLE_NAMES) + r")\b", re.IGNORECASE)
# A GRANT to or REVOKE from PUBLIC (the pseudo-role every role holds), up to the statement's end; not
# `FROM public.athletes` in a query (a dot follows), and not on a routine (`_PUBLIC_ON_ROUTINE`).
_PUBLIC_GRANT = re.compile(
    r"\b(?:GRANT|REVOKE)\b[^;]*?\b(?:TO|FROM)\s+(?:\"PUBLIC\"|PUBLIC\b)(?!\s*\.)", re.IGNORECASE
)
_PUBLIC_ON_ROUTINE = re.compile(r"\bON\s+(?:ALL\s+)?(?:FUNCTIONS?|PROCEDURES?|ROUTINES?)\b", re.IGNORECASE)
#: The only SECURITY DEFINER routine a migration may create (`migration-no-definer`); the read-only
#: role's fence allows exactly this one (`traen.db.readonly_grants.DEFINER_FUNCTIONS_ALLOWED`).
MIGRATION_DEFINER_NAMES: frozenset[str] = frozenset({"bump_athlete_data_version"})
#: Its creation that predates the rule, as (revision, routine): no REVOKE from PUBLIC follows it, and
#: migrations are never edited. A migration creating it anew must revoke.
MIGRATION_DEFINER_GRANDFATHERED: frozenset[tuple[str, str]] = frozenset(
    {("e3b7c5a9d2f4", "bump_athlete_data_version")}
)
# A function or procedure, its name optionally schema-qualified (any schema, quoted or not).
_CREATE_FUNCTION = re.compile(
    r"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:FUNCTION|PROCEDURE)\s+(?:\"?\w+\"?\.)?\"?(\w+)\"?", re.IGNORECASE
)
_ALTER_DEFINER = re.compile(
    r"\bALTER\s+(?:FUNCTION|PROCEDURE|ROUTINE)\s+(?:\"?\w+\"?\.)?\"?(\w+)\"?[^;]*?\bSECURITY\s+DEFINER\b",
    re.IGNORECASE,
)
_SECURITY_DEFINER = re.compile(r"\bSECURITY\s+DEFINER\b", re.IGNORECASE)


def _migration_sql(tree: ast.Module) -> list[tuple[int, str]]:
    """Every string a migration could execute, in source order, with SQL ``--`` comments removed.

    Docstrings (module, class, function) are left out; an f-string's fields resolve through the
    module's top-level string constants (``f"CREATE FUNCTION {_TRIGGER}()"``), else read ``{?}``.
    """
    docstrings = docstring_nodes(tree)
    constants = {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }
    inside_fstrings: set[int] = set()
    found: list[tuple[int, int, str]] = []
    for node in walked(tree):
        if isinstance(node, ast.JoinedStr):
            parts: list[str] = []
            for value in node.values:
                inside_fstrings.add(id(value))
                if isinstance(value, ast.Constant):
                    parts.append(str(value.value))
                elif isinstance(value, ast.FormattedValue):
                    inside_fstrings.update(id(n) for n in ast.walk(value))
                    name = value.value.id if isinstance(value.value, ast.Name) else None
                    parts.append(constants.get(name, "{?}") if name else "{?}")
            found.append((node.lineno, node.col_offset, "".join(parts)))
    for node in walked(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
                and id(node) not in inside_fstrings):
            found.append((node.lineno, node.col_offset, node.value))
    return [(line, re.sub(r"--[^\n]*", "", text)) for line, _, text in sorted(found)]


def check_migration_role_names(versions_dir: Path | None = None) -> CheckResult:
    """No migration names a database role (``MIGRATION_ROLE_NAMES``, any case) in a string it could
    execute, nor grants to or revokes from PUBLIC on anything but a routine.

    Reads every string literal of each ``alembic/versions/*.py`` except docstrings, with SQL ``--``
    comments removed; a Python comment is never read. Docstrings and comments may name a role.
    ``REVOKE EXECUTE ON FUNCTION … FROM PUBLIC`` stays allowed (``migration-no-definer`` requires it of
    the allowed trigger function created anew); a table, view, schema or sequence privilege for PUBLIC
    reaches the read-only role too.
    Why: roles are per cluster, not per database. A GRANT or REVOKE naming ``traen_app`` or
    ``claude_readonly`` errors (42704) in every test and CI cluster, where neither exists, and a
    grant a migration makes is undone or contradicted by the step that applies the roles'
    privileges after the migrations (``traen/db/readonly_grants.py``), which is the one place they
    live; the restore runbook re-applies that step, never the migrations.
    Fix: put the privilege in ``traen/db/readonly_grants.py`` (``coach upgrade`` and
    ``scripts/infra/bootstrap_db.py grants`` apply it after the migrations); say the role's name in
    the docstring only. ``versions_dir`` is for tests.
    """
    directory = versions_dir if versions_dir is not None else _paths.ROOT / "alembic" / "versions"
    offences: list[str] = []
    for path in sorted(directory.glob("*.py")):
        for line, text in _migration_sql(parsed(path)):
            for match in _MIGRATION_ROLE.finditer(text):
                offences.append(f"  - {path.name}:{line}  names {match.group(1)}")
            for match in _PUBLIC_GRANT.finditer(text):
                if not _PUBLIC_ON_ROUTINE.search(match.group(0)):
                    offences.append(f"  - {path.name}:{line}  grants to or revokes from PUBLIC")
    if offences:
        return CheckResult(
            "migration-role-names", False,
            "Migrations name a database role in SQL they could execute; role privileges live in "
            "traen/db/readonly_grants.py, applied after the migrations:" + chr(10) + chr(10).join(offences),
        )
    return CheckResult("migration-role-names", True, "No migration names a database role in executed SQL.")


def check_migration_no_definer(versions_dir: Path | None = None) -> CheckResult:
    """No migration creates or alters a routine to ``SECURITY DEFINER``, bar the page-cache trigger
    function; a migration that creates that one anew revokes its EXECUTE from PUBLIC after it.

    Reads each ``alembic/versions/*.py``'s executable strings in source order (``_migration_sql``): a
    ``CREATE [OR REPLACE] FUNCTION`` or ``PROCEDURE`` (any schema) whose statement says ``SECURITY
    DEFINER``, or an ``ALTER FUNCTION|PROCEDURE|ROUTINE … SECURITY DEFINER``, fails unless its name is in
    ``MIGRATION_DEFINER_NAMES``; such a one needs ``REVOKE EXECUTE|ALL ON FUNCTION|PROCEDURE|ROUTINE
    <name> … FROM PUBLIC`` after it, except where ``MIGRATION_DEFINER_GRANDFATHERED`` names its migration
    (the one creation that predates the rule; migrations are never edited).
    Why: a definer routine runs with its owner's rights, past row-level security's FORCE on any table
    the owner can read, and revoking EXECUTE from PUBLIC does not keep it from the read-only role: an
    aggregate's transition function is checked against the aggregate's owner, not its caller, so an
    aggregate over a revoked definer function returned the stored pages' content (measured on 16 and
    17). The grant step's own check (``readonly_grants.fence_exposures``) refuses every such routine on
    the database; this check finds it in the PR, before a deploy stops on it after its migration
    committed.
    Fix: make the routine ``SECURITY INVOKER`` (the default) and grant what it needs in
    ``traen/db/readonly_grants.py``, or, if a definer routine is truly needed, bring it to the owner:
    it joins both allow-lists (here and ``readonly_grants.DEFINER_FUNCTIONS_ALLOWED``) in the same PR.
    ``versions_dir`` is for tests.
    """
    directory = versions_dir if versions_dir is not None else _paths.ROOT / "alembic" / "versions"
    offences: list[str] = []
    for path in sorted(directory.glob("*.py")):
        revision = path.stem.split("_", 1)[0]
        text = chr(10).join(t for _, t in _migration_sql(parsed(path)))
        creates = list(_CREATE_FUNCTION.finditer(text))
        definers: list[tuple[str, int]] = []
        for i, match in enumerate(creates):
            end = creates[i + 1].start() if i + 1 < len(creates) else len(text)
            if _SECURITY_DEFINER.search(text, match.end(), end):
                definers.append((match.group(1), match.start()))
        definers += [(m.group(1), m.start()) for m in _ALTER_DEFINER.finditer(text)]
        for name, start in definers:
            if (revision, name) in MIGRATION_DEFINER_GRANDFATHERED:
                continue
            if name not in MIGRATION_DEFINER_NAMES:
                offences.append(f"  - {path.name}  {name}: no SECURITY DEFINER routine may be created")
                continue
            revoke = re.compile(
                r"\bREVOKE\s+(?:EXECUTE|ALL(?:\s+PRIVILEGES)?)\s+ON\s+(?:FUNCTION|PROCEDURE|ROUTINE)\s+"
                r"(?:\"?\w+\"?\.)?\"?" + re.escape(name) + r"\b[^;]*?\bFROM\s+PUBLIC\b",
                re.IGNORECASE,
            )
            if not revoke.search(text, start):
                offences.append(f"  - {path.name}  {name}: created anew without REVOKE EXECUTE … FROM PUBLIC")
    if offences:
        return CheckResult(
            "migration-no-definer", False,
            "Migrations create or alter routines to SECURITY DEFINER; none may, bar the page-cache trigger "
            "function (and that one revokes PUBLIC when created anew):" + chr(10) + chr(10).join(offences),
        )
    return CheckResult(
        "migration-no-definer", True, "No migration creates a SECURITY DEFINER routine but the allowed one."
    )


#: The one module that makes a census read at the live schema (session stimulus, the
#: census tools against production's schema), and the census entry points that may use it:
#: per file, the function its import must sit in, or None for a script that is a census
#: and nothing else.
LIVE_SCHEMA_MODULE = "traen.db.live_schema"
LIVE_SCHEMA_IMPORTERS: dict[str, str | None] = {
    # `traen db retransform --dry-run` (W3b, W3f, W4a); never the writing retransform beside it.
    "traen/commands/db.py": "_dry_run",
}


def check_census_live_schema_confined(root: Path | None = None) -> CheckResult:
    """Only the census entry points in `LIVE_SCHEMA_IMPORTERS` import `traen.db.live_schema`.

    Scans `traen/` and `scripts/` (tests may import it), resolving relative imports. Each allowed file
    may import it only inside the function its entry names: today `traen/commands/db.py`, in `_dry_run`
    alone, since the same file hosts the writing retransform. Why: while its context is open every ORM
    select leaves out a column the database lacks (it reads as None) and skips a missing table (it
    reads as empty); right for a read-only census, but in the app or a writer it turns a missing
    migration into silently empty reads. Fix: import it inside a census entry point and register that
    entry in `LIVE_SCHEMA_IMPORTERS`. `root` is for tests."""
    base = root if root is not None else _paths.ROOT
    offenders: list[str] = []
    for top in ("traen", "scripts"):
        for path in sorted((base / top).rglob("*.py")):
            rel = path.relative_to(base).as_posix()
            if rel == "traen/db/live_schema.py":
                continue
            text = path.read_text(encoding="utf-8")
            if "live_schema" not in text:
                continue
            package = _package_of(path, base)
            for node, function in imports_in_scope(parsed(path, text)):
                names = import_targets(node, package)
                if not any(n == LIVE_SCHEMA_MODULE or n.startswith(LIVE_SCHEMA_MODULE + ".") for n in names):
                    continue
                if rel in LIVE_SCHEMA_IMPORTERS:
                    required = LIVE_SCHEMA_IMPORTERS[rel]
                    if required is None or required == function:
                        continue
                    offenders.append(f"{rel}:{node.lineno} imports {LIVE_SCHEMA_MODULE} outside {required}()")
                else:
                    offenders.append(f"{rel}:{node.lineno} imports {LIVE_SCHEMA_MODULE}")
    if offenders:
        entries = ", ".join(f"{rel} ({fn}() only)" if fn else rel for rel, fn in LIVE_SCHEMA_IMPORTERS.items())
        return CheckResult(
            "census-live-schema-confined", False,
            f"Reading at the live schema is for the census tools only — {entries} may import it:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "census-live-schema-confined", True,
        "Only the census tools' entry points read at the live schema.",
    )


#: The one module every census script connects through (``check_census_read_only``), and the
#: pieces it must still define for that to mean anything.
CENSUS_DB_MODULE = "scripts.census_db"
CENSUS_DB_PIECES = ("read_only_engine", "athlete_session", "failure_line")
#: What opens a database connection other than through that module. An engine factory, from
#: anywhere; the app's own engines and sessions (``traen.*``: the app's role and its default
#: engine, never the census's, and ``_ENGINES``, the cache that holds it); and a DBAPI's
#: ``connect``.
CENSUS_ENGINE_FACTORIES = frozenset({"create_engine", "create_async_engine", "engine_from_config"})
CENSUS_APP_OPENERS = frozenset({
    "create_read_only_engine", "get_engine", "open_session", "_ENGINES",
})
CENSUS_DBAPI_MODULES = frozenset({"psycopg", "psycopg2", "psycopg_pool", "asyncpg", "pg8000"})
#: The DBAPI connection under the census's own engine: a raw connection, or a cursor on it, skips
#: the engine's ``begin`` listener, so nothing states READ ONLY or stamps the tenant on it.
CENSUS_RAW_ACCESS = frozenset({"raw_connection", "dbapi_connection", "driver_connection"})
#: Scoping an athlete by hand: ``use_athlete`` alone reads the athlete's zone through the app's
#: default engine (another database), which ``athlete_session`` pins away; a tenant stamped in the
#: census's own SQL is the hand-made copy of the app's stamp the module replaced.
CENSUS_HAND_SCOPE = "use_athlete"
CENSUS_HAND_STAMP = "app.athlete_id"
#: Besides every ``*_census.py``, a script under ``scripts/`` is a census when it names the
#: census's connection string or the read-only role's secret, or imports the module.
CENSUS_DSN_MARKERS = ("TRAEN_CENSUS_DSN", "CLAUDE_READONLY_URL")
#: Scripts that name those and are no census: the module itself, and the harness, which name
#: them; owner-role administration, which writes by design (``scripts/infra/``: bootstrap, copy,
#: restore); and the production runner (``scripts/prod/``), which opens no connection: it hands
#: the read-only role, or with ``--write`` the app's, to the CLI it runs, and scrubs what it relays.
CENSUS_SCOPE_EXEMPT_FILES = frozenset({"scripts/census_db.py"})
CENSUS_SCOPE_EXEMPT_DIRS = ("scripts/harness/", "scripts/infra/", "scripts/prod/")


def _dotted(node: ast.AST, bound: dict[str, str]) -> str | None:
    """A reference as a dotted name, its root resolved through the module's imports: a name or an
    attribute chain on one, ``getattr(x, "a")`` read as ``x.a``, and ``importlib.import_module("m")``
    or ``__import__("m")`` read as ``m``. None for anything else (a call's result, a subscript)."""
    parts: list[str] = []
    while True:
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Call) and node.args:
            callee = _dotted(node.func, bound)
            first = node.args[0]
            named = node.args[1] if len(node.args) > 1 else None
            if callee == "getattr" and isinstance(named, ast.Constant) and isinstance(named.value, str):
                parts.append(named.value)
                node = first
            elif (
                callee in ("importlib.import_module", "__import__")
                and isinstance(first, ast.Constant) and isinstance(first.value, str)
            ):
                parts.append(first.value)
                return ".".join(reversed(parts))
            else:
                return None
        elif isinstance(node, ast.Name):
            parts.append(bound.get(node.id, node.id))
            return ".".join(reversed(parts))
        else:
            return None


def _opens_its_own_connection(name: str) -> bool:
    last = name.rsplit(".", 1)[-1]
    if last in CENSUS_ENGINE_FACTORIES or last in CENSUS_RAW_ACCESS:
        return True
    if last in CENSUS_APP_OPENERS and name.startswith("traen."):
        return True
    return last == "connect" and name.split(".", 1)[0] in CENSUS_DBAPI_MODULES


def _census_references(tree: ast.AST, bound: dict[str, str]) -> list[tuple[int, str]]:
    """Every reference a census makes, called or not, as ``(line, dotted name)``: a factory bound
    to a name first (``make = sa.create_engine``) or handed on (``functools.partial``) is still
    the factory."""
    found: dict[tuple[int, str], None] = {}
    for node in walked(tree):
        if isinstance(node, (ast.Name, ast.Attribute)) and not isinstance(node.ctx, ast.Load):
            continue
        if not isinstance(node, (ast.Name, ast.Attribute, ast.Call)):
            continue
        name = _dotted(node, bound)
        if name is None and isinstance(node, ast.Attribute):
            # An attribute of a call's result (``read_only_engine(dsn).raw_connection``): its own
            # name still says what it reaches.
            name = f"<expr>.{node.attr}"
        if name is not None:
            found[(node.lineno, name)] = None
    return list(found)


def _catches_a_connection_failure(kind: ast.expr | None, bound: dict[str, str]) -> bool:
    """Whether an ``except`` clause can catch a failed connection, whose text quotes the DSN: a bare
    one, ``Exception`` or ``BaseException``, a SQLAlchemy or DBAPI error, or a type it cannot read."""
    if kind is None:
        return True
    for each in kind.elts if isinstance(kind, ast.Tuple) else [kind]:
        name = _dotted(each, bound)
        if name is None or name in ("Exception", "BaseException"):
            return True
        if name.split(".", 1)[0] in {"sqlalchemy", *CENSUS_DBAPI_MODULES}:
            return True
    return False


def _exception_text_leaks(tree: ast.AST, bound: dict[str, str]) -> list[tuple[int, str]]:
    """Where a census can print a failure's text, as ``(line, how)``.

    In an ``except`` clause that can catch a failed connection, the exception goes to
    ``failure_line`` and nowhere else: not to ``print``, ``str``, ``repr`` or an f-string, not as
    the cause of another exception (``raise … from exc``), and the clause does not re-raise it
    (a bare ``raise`` prints it at the top). Anywhere in the census: no ``traceback`` call, no
    ``.exception(…)`` log call, no ``exc_info=``, no ``sys.exc_info()`` or ``sys.exception()``."""
    failure_line = f"{CENSUS_DB_MODULE}.failure_line"
    found: list[tuple[int, str]] = []
    for handler in walked(tree):
        if not isinstance(handler, ast.ExceptHandler) or not _catches_a_connection_failure(handler.type, bound):
            continue
        handed = {
            id(arg)
            for call in ast.walk(handler)
            if isinstance(call, ast.Call) and _dotted(call.func, bound) == failure_line
            for arg in [*call.args, *(keyword.value for keyword in call.keywords)]
        }
        for node in ast.walk(handler):
            if isinstance(node, ast.Raise) and node.exc is None:
                found.append((node.lineno, "re-raises it with a bare `raise`"))
            elif (
                handler.name and isinstance(node, ast.Name) and node.id == handler.name
                and isinstance(node.ctx, ast.Load) and id(node) not in handed
            ):
                found.append((node.lineno, f"uses `{handler.name}` other than as failure_line's argument"))
    for node in walked(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func, bound) or ""
        if name.startswith("traceback.") or name in ("sys.exc_info", "sys.exception"):
            found.append((node.lineno, f"{name}()"))
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "exception":
            found.append((node.lineno, "logs it with .exception()"))
        elif any(keyword.arg == "exc_info" for keyword in node.keywords):
            found.append((node.lineno, "logs it with exc_info="))
    return found


def _census_scripts(base: Path) -> list[tuple[str, ast.Module, dict[str, str]]]:
    """Every census script under ``scripts/``, as ``(path, tree, import bindings)``: each
    ``*_census.py``, and any script that names a census connection string or the read-only role's
    secret (:data:`CENSUS_DSN_MARKERS`) or imports the module, outside the exempt places."""
    found: list[tuple[str, ast.Module, dict[str, str]]] = []
    for path in sorted((base / "scripts").rglob("*.py")):
        rel = path.relative_to(base).as_posix()
        if rel in CENSUS_SCOPE_EXEMPT_FILES or rel.startswith(CENSUS_SCOPE_EXEMPT_DIRS):
            continue
        text = path.read_text(encoding="utf-8")
        named = path.name.endswith("_census.py") or any(marker in text for marker in CENSUS_DSN_MARKERS)
        if not named and "census_db" not in text:
            continue  # cannot be a census: nothing to parse
        tree = parsed(path, text)
        package = _package_of(path, base)
        imported = {
            name for node in walked(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in import_targets(node, package)
        }
        if named or any(name == CENSUS_DB_MODULE or name.startswith(CENSUS_DB_MODULE + ".") for name in imported):
            found.append((rel, tree, bindings(tree, package)))
    return found


def check_census_read_only(root: Path | None = None) -> CheckResult:
    """Every census script connects through the one read-only module, `scripts/census_db.py`.

    In scope: each `*_census.py` under `scripts/` and any script there that names a `CENSUS_DSN_MARKERS`
    entry or imports the module, outside the module and `CENSUS_SCOPE_EXEMPT_DIRS`. A census fails when
    it opens its own connection (an engine factory, the app's engines or sessions, a DBAPI `connect`, a
    raw DBAPI connection; called or not, through any alias), scopes an athlete by hand (a `traen`
    `use_athlete`, or a `set_config` of `app.athlete_id` in a non-docstring string), lets a
    failure's text out (anything but `failure_line` in an `except`
    that can catch a connection error; `traceback`, `.exception()`, `exc_info=`), or connects but never
    uses `failure_line`; and when the module no longer defines `CENSUS_DB_PIECES`. Why: a census reads
    production, and libpq's error text quotes the DSN, password included. Fix: connect with
    `read_only_engine`, scope with `athlete_session`, print with `failure_line`. `root` is for tests.
    """
    base = root if root is not None else _paths.ROOT
    offenders: list[str] = []
    shared = base / "scripts" / "census_db.py"
    if not shared.is_file():
        offenders.append("scripts/census_db.py is missing: every census connects through it")
    else:
        defined = {
            node.name for node in parsed(shared).body
            if isinstance(node, ast.FunctionDef)
        }
        offenders += [
            f"scripts/census_db.py no longer defines {piece}()" for piece in CENSUS_DB_PIECES if piece not in defined
        ]
    for rel, tree, bound in _census_scripts(base):
        references = _census_references(tree, bound)
        offenders += [
            f"{rel}:{line} opens its own connection ({name}): connect through {CENSUS_DB_MODULE}.read_only_engine"
            for line, name in references if _opens_its_own_connection(name)
        ]
        offenders += [
            f"{rel}:{line} scopes the athlete by hand ({name}): use {CENSUS_DB_MODULE}.athlete_session, which "
            "reads the athlete's zone on the census's own connection"
            for line, name in references
            if name.startswith("traen.") and name.rsplit(".", 1)[-1] == CENSUS_HAND_SCOPE
        ]
        docstrings = docstring_nodes(tree)
        offenders += [
            f"{rel}:{node.lineno} stamps {CENSUS_HAND_STAMP} by hand: {CENSUS_DB_MODULE}.athlete_session's "
            "engine stamps it from use_athlete"
            for node in walked(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
            and CENSUS_HAND_STAMP in node.value and "set_config" in node.value
        ]
        offenders += [
            f"{rel}:{line} prints a failure's text ({how}): hand the exception to {CENSUS_DB_MODULE}.failure_line "
            "alone (the type and SQLSTATE: libpq's text quotes the DSN)"
            for line, how in dict.fromkeys(_exception_text_leaks(tree, bound))
        ]
        names = {name for _, name in references}
        if f"{CENSUS_DB_MODULE}.read_only_engine" in names and f"{CENSUS_DB_MODULE}.failure_line" not in names:
            offenders.append(
                f"{rel} connects but never prints a failure through {CENSUS_DB_MODULE}.failure_line "
                "(the type and SQLSTATE only: libpq's text quotes the DSN)"
            )
    if offenders:
        return CheckResult(
            "census-read-only", False,
            "A census script must reach production through the one read-only connection "
            "(scripts/census_db.py):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "census-read-only", True,
        "Every census script connects through scripts/census_db.py: read-only, scoped by use_athlete, silent.",
    )
