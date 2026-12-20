# Project guidelines — traen

The shared guide for every coding agent here; Claude Code reads it through `CLAUDE.md`.

## What traen is

An endurance-training app (triathlon, running, cycling) for a small, closed circle, not a
commercial product. One core, the `traen/` Python package (also a CLI), serves:

- **The web app** (Today, Calendar, Plan, Session, Activity, Stats, Coach, Profile): a Svelte SPA in
  `web/`, served with its REST API by one FastAPI host (`traen serve`) behind Google login.
- **The Garmin pipeline**: the Scaleway Job `mirror-sync` runs `traen sync --all` every hour,
  then `traen doctor --all`, which fails on a dead feed unless that athlete's alarm is muted.
- **The traen plugin** (`plugins/traen/`, served at `/mcp` by `traen/app/mcp/`): the athlete's own
  Claude reads the data and writes the plan through it.
- **The coach chat** (`traen/chat/`, the Coach screen, D298): the in-app coach, one endless thread
  per athlete, which runs the same published tools in the app as the `coach` surface and, where it is
  switched on, sends the athlete's weekly review itself in the night after Sunday (D301). Coaching
  happens in these two, the athlete's own Claude and the coach chat, and nowhere else.

The app makes three model calls: the swim-report parse and the shoe pick (which row of the shoe
table a planned run is), each a background job, and the coach chat's turns. Push tells the athlete
when their Claude adds a check-in or changes the plan, and at 20:00 when a check-in on Today is
still unanswered (the Scaleway Job `evening-push`). All state is in **one Postgres database**,
athlete-scoped by **row-level security**, its schema owned by **Alembic**. It runs on Scaleway.

Out of scope on the owner's word: a workout push to the watch (D39); coach buttons outside the
Coach screen, an admin page or health forms (D5, whose "no in-app coach" D298 reverses); an
illness beyond the plan store's episode, so no severity, symptoms or inferred illness (D221); a
plan item measure outside its closed list, such as ACWR, a ramp rate or a vendor score (D123). An
athlete's Garmin Personal API key serves only that athlete's own data (Garmin's terms, D219).

## The MCP surface

- `/mcp` publishes exactly `ALL_TOOLS` (`traen/app/tools/__init__.py`, the core 32) and serves one
  document, the Structured Authoring Contract (`docs/mcp/authoring-contract.md`, via
  `read_authoring_contract`). The plugin is a manifest, one server URL and two skills,
  `athlete-notes` and `training-evidence` (`mcp-surface`, `plugin-skill`).
- `OPTIONAL_TOOLS` (9) are implemented, tested and unpublished; publishing one means moving it
  alone into `ALL_TOOLS`. Registering and classifying a tool: the `traen/app/tools/__init__.py` docstring.
- **The definitions are a budget**, sent in every conversation the athlete's Claude holds:
  `mcp-tool-budget` holds the published set and every tool, description and parameter to the caps
  `traen/app/mcp/budget.py` states once (`python -m traen.app.mcp.budget [--optional]` prints the
  sizes).
- A call runs as the athlete its token names, inside RLS, as the `mcp` caller, bound by every gate
  a writer meets. Tools take and return ISO dates; storage keeps `(iso_week, day)`.
- **Give Claude the right data at the right time** (the owner, 2026-11-29). A change to the plugin
  is judged three ways: what each tool requires and returns; how the tools work together (what a
  read hands the next write, what a write answers); and which tools Claude actually calls, read
  from the call record (`tool_calls`; `scripts/perf/tool_call_census.py`). Everything a write asks
  for or answers points at the athlete's training dose for their goal and state, not at
  bookkeeping (E-A100 to E-A107). **Watch for priming:** what fills
  most of what Claude reads, or comes first, draws its attention (E-A44, E-A106), so a change
  reports its text's share and position in the brief, the skill and the tool returns.

## Product invariants

- **Thresholds only via the pipeline.** `ThresholdAnchorCandidate` is read by
  `traen/analytics/threshold_state/` (selection) and, for metadata only,
  `traen/analytics/distribution.py`; any other reader is a value-selection bypass that
  `threshold-pipeline` fails. A threshold is never hand-computed: a declared value enters as a
  candidate, and readers call `get_threshold_state` / `select_authoritative`.
- **Structured Authoring Contract.** Every fixed quantitative fact in a session (rep count,
  per-rep distance or time, prescribed rest or intensity) lives in a structured field
  (`repeat.count`, a work child's `prescription`, a recovery child, `targets`), never in a
  `description`; a multi-part set is a `block` of `segment`s and `repeat`s. `STRUCTURE_IN_PROSE`
  is a hard gate on every write, so the app renders exact set tables without parsing text.
- **Manual activities share the device write path.** A self-report (`log_activity`, or the
  dashboard's completed tick) is stored verbatim as `RawActivity(provider="manual")` and
  transformed through `traen/sync/manual.py`, the same tables and loop as a Garmin row, so
  `traen db retransform` replays manual rows identically. A later device sync supersedes the
  overlapping self-report, and deleting a self-report never touches a synced row. Never write a
  second, bespoke completion store.
- **The past/done guard** (`traen/coach/past_guard.py`) binds every session write (`put_sessions`,
  and `plan_revert`'s restore and whole-write undo): a change to a session dated before the
  athlete's today or already matched to an activity is refused. An activity's link names the
  session by its own id, so the rest of a done session's week stays writable.
  Only the test seeds pass `put_sessions`' `allow_past_or_done`; no command or tool can
  (`past-done-override`).

## Start here

- **`WORKLOG.md`**: the current state (now, next, what waits for the owner, parked) and the
  decisions, one row each.
- **The removed wiki** (D241, 2026-12-11). A comment or row that cites a wiki page
  (`wiki/<page>.md`, or a bare name such as `operations.md`), a decision `D2` to `D240` or an
  agent-design finding `E-A<n>` reads it with `git show 6627d08a6:wiki/<path>` (`decisions.md`,
  `agent-patterns.md`; `README.md` there decodes the other labels and short shas comments cite). Commit shas and `#n` numbers from before 2026-11-28 are in the private
  archive this repository was cleaned from: fetch one with
  `git fetch --depth=1 https://github.com/Juggler/TPAgentLabCC <full sha>`.
- **`science/`**: the sports science traen's rules rest on: checked claims (`evidence.md`, cited
  as `E-S01`) and a library of source notes.
- **The removed research lab** (D278, 2026-12-12). A row or note that cites `research/<path>`
  reads it with `git show fb8819742:research/<path>`.
- **`scripts/harness/`**: the single quality gate. `check_repo.py` is the entry (`--only <id>` runs
  one check, `--list` names each check's module); `gate.py` registers the check modules. A check's
  docstring, in its module, says what it enforces and why: read it rather than a page about it;
  the check wins over any prose.

## Core rules

- **No backward compatibility in code, but the schema is live.** Change interfaces directly, no
  shims. Schema changes are Alembic migrations kept equal to the ORM
  (`test_migrations_match_models` runs `alembic check`). Production has run every migration on
  `main`: **never edit an existing migration in place; always stack a new one** (an edit never
  runs in production: the 2026-07-10 outage, `alembic/versions/a3d47e9c51b0_*`). The deploy
  migrates before it rolls the container, so a column or table the running image names leaves in
  two releases: first the code stops naming it (the ORM's `exclude_properties`), then a later
  migration drops it (D105). An ORM model
  leaves with its migration and its `register_models` entry (`traen/db/session.py`). The RLS
  policies live in the migrations: bootstrap a database only with `traen coach upgrade`.
- **Never delete athlete-provided data**; deactivate, close or supersede. The Garmin mirror is a
  cache a resync rebuilds; what the athlete provides is canonical.
- **Pydantic at the boundaries:** command and tool inputs, a model call's structured output, the
  boundary schemas (`traen/schemas/`) and settings are Pydantic models, never `dataclasses`,
  `TypedDict` or raw dicts; inside a module a plain record (a frozen dataclass, a `NamedTuple`) is
  fine. Fetch current Pydantic docs (context7).
- **Tenancy is implicit.** Never write `WHERE athlete_id = …`; enter `use_athlete()` (in the app,
  the resolved subject) and let RLS scope every query.
- **A new invariant earns a harness check, or a test where a test can state it**, with a
  docstring. A guard's tests are one failing plant and one passing near-miss, more only for a cited
  incident. A seam another reader will need (a column, an enum, a guard) is said in that code's
  docstring.
- **A design change needs an argument.** A change to the plugin's tools, the authoring contract,
  an analytics, threshold or load rule, or a screen's design rests on agent architecture
  (current primary sources, cited in its decision row) or sports science (`science/`), with verified sources: nothing changes
  only because it can, and an earlier eval's verdict is evidence to weigh (the owner, 2026-09-26).

## Who decides what

The owner sets direction and reads no code. A change is sorted by the paths and actions it touches,
never by its size; in doubt, go up a tier.

- **Tier 3, ask the owner, one approval per action:** anything that deletes athlete-provided data;
  anything in the owner's claude.ai account or his notes document; a model run that spends beyond
  an agreed cap.
- **Do it when the work calls for it, then tell the owner what was done** (his word, 2026-11-21):
  a production data rewrite, retransform or recalculation that follows a change he approved
  (`traen db retransform`, a rescore, `traen flag`, `traen_prod.py --write`), run through the
  real write path after a dry run; a manual backup; a schema drop; a
  change under `infra/scaleway/` (its plan read before it applies). These limits stay: never touch
  the `traen-probe` container and never run `docker ... prune`; read his notes document for
  structure and counts only.
- **The connected traen plugin** (his word, 2026-11-22): a read tool whenever it is relevant; a
  write tool only with a really good reason, such as a test or migration work, and then tell him
  what was written. Never to coach: no real coaching happens in this project. The call record
  cannot tell this project's plugin calls from his Claude's (one client family and reference,
  D271), so a read of more than a few calls (an audit, research, a census) goes through `traen
  tool` or `traen db export-snapshot` on the read-only role from his PC, which record nothing; the
  plugin stays for what only it shows: the plan's text, and what his Claude reads after a release.
- **Tier 2, the owner's decisions first, an independent review, a read-back on production:**
  `alembic/versions/` and the ORM models; row-level security, grants and sign-in
  (`traen/db/readonly_grants.py`, `traen/db/tenancy.py`, `traen/app/mcp/oauth.py`); what the
  athlete's Claude reads (`plugins/traen/`, `docs/mcp/authoring-contract.md`, a published tool's
  docstring or schema, the published set in `traen/app/tools/__init__.py`); a sports-science rule
  (the scope in `.claude/agents/sport-science-reviewer.md`); behaviour on a screen the athlete will
  notice; a new model call; a new kind of stored athlete data.
- **Tier 1, proceed and report:** everything else: fixes, tests, refactors, the harness, the
  docs, a screen fix, a tool's internals with unchanged output.

A tier 2 change with no real choice for the owner proceeds and is reported; it keeps its review
and its read-back. An approved design is the alignment for its packages: they run as tier 1,
except that a tier 3 action still asks and a tier 2 package brings its decisions only.

The orchestrator decides architecture and records it as one row in `WORKLOG.md`, "Decisions":
what, why, how to reverse it.

## Production and athlete data

- Subagents write nothing to production. Production reads are the orchestrator's, on the
  read-only role; print counts and structure, never a connection string, a database exception's
  text, an email address or a secret's value. Never read `.env`.
- No athlete text in git: structure, ids and counts only. Raw text stays in local folders outside
  the repository, and a held-out evaluation set stays outside it too. The repository is public, so
  no personal details either: no names, local paths, production addresses, or real recorded values
  in tests (invent values that keep the relations; D189).
- The call record (`tool_calls`) never stores a call's arguments, results or text, and a refusal
  only as its code; a log carries an exception's type and a refusal's code, never its message
  (D126, D195). No athlete text goes to a model provider whose terms let it use the text: all
  three model calls run on Anthropic (D108, D199, D298).
- An agent of another vendor reads the repository itself, in its own clone (`CLAUDE.md`, the
  advisors), and gets structure-only material beside it, nothing else, except
  the owner's own training numbers that `traen db export-snapshot` writes (his word, 2026-12-02).

## Tech stack and development

- **Stack:** Python 3.12, Typer, FastAPI with the MCP SDK, SQLAlchemy 2.0 (**synchronous**) over
  psycopg 3, Alembic, Pydantic 2, httpx (Garmin's Personal API), fitparse, structlog, Svelte 5 on Vite; the
  model SDKs only inside `traen/llm/drivers/`. Why a pin: `pyproject.toml` and `Dockerfile` comments.
- `uv sync --locked --extra dev`, then `bash scripts/dev_postgres.sh` (the dev and test databases;
  re-run after a container restart; a claude.ai/code session has both, `scripts/cloud_bootstrap.sh`).
  A local `.env` may name a gone or remote database: override both `DATABASE_URL` and
  `APP_DATABASE_URL` (the app's falls back to the first). Two agents running the suite on one
  machine each set their own `TRAEN_TEST_DATABASE_URL`. On the owner's Windows PC Smart App
  Control blocks the `.venv` Python at times, so the gate runs there in a Docker mirror of CI: an
  Ubuntu 24.04 container with PostgreSQL 16 and libfaketime, one named container per session;
  commit, clone that commit inside it, `uv sync --locked --extra dev`, `bash
  scripts/dev_postgres.sh`, `npm --prefix web ci && npm --prefix web run build`, `python -m
  playwright install --with-deps chromium`, then the gate, reading its own exit code (never
  through a pipe). Under Git Bash set `PYTHONIOENCODING=utf-8`, and set `TZ` from PowerShell or in
  Python (Git Bash drops it before `python.exe` starts).
- **Run `python scripts/harness/check_repo.py`** (ruff, `pytest tests/traen`, the dashboard's
  vitest suite, the guards) before claiming work is complete; `--fast` is ruff and the guards.

## The CLI

`traen --help` and each command's `--help` are the map (`traen/cli.py` wires one thin module per
command in `traen/commands/`). What they do not say: no command writes the plan; the push key
`notify keygen` mints is never minted again (a new one orphans every device); `shoes
kind-corrections OUT` and `swim recorded-cases OUT` only read, and write their cases outside the
repository.
`scripts/prod/traen_prod.py --subject <email> [--write] -- <command>` runs one command against
production as one athlete, on the read-only role unless `--write`.

## Branch, PR and sync workflow

Many agents work here in parallel, so every task starts from the latest `origin/main`, ends
green, and leaves no branch behind. A merged branch is finished; follow-up work is a new branch.

- **Every change goes through a `claude/*` branch and a PR**, in a git worktree when it touches
  many files. `.githooks/pre-push` (armed by `git config core.hooksPath .githooks`) refuses a push
  to `main`; never skip it with `--no-verify`. CI gates every PR, drafts included. On a green gate
  `auto-merge.yml` squash-merges it and deletes the branch (never a draft), only at the commit that
  gate ran on and only when that commit contains `main`, so what lands is the tree the gate tested:
  a later push waits for its own run, and a green head behind `main` has `main` merged into it and
  its new run decides (pull before you push again). A red PR stays open as the one signal to fix.
  A green `main` deploys itself to Scaleway when a deploy-relevant path changed (`checks.yml`;
  rollback and restore: `infra/scaleway/README.md`).
- **Protect in-flight work.** Git holds code only; athlete data stays in Postgres. Commit early and
  often; never `git stash`; never `git checkout` / `restore` / `reset` files you did not change,
  since another agent may have uncommitted work there.

## Git safety

Beyond "Protect in-flight work" above:

- Stage explicit paths: `git add -A`, `git add .` and `git commit -a` sweep another agent's work
  into your commit.
- Run `git rebase` bare and check its exit code before any push; never pipe it or chain a push
  after it (a piped, conflicted rebase once force-pushed a base commit and auto-closed the PR).
- Brief every subagent you dispatch on these rules explicitly, and say where a baseline is
  tested: in a worktree of the base commit (subagents have reached for a stash to test one).
- **Pre-flight**: before branching, `git rev-list --count origin/main..HEAD` and `HEAD..origin/main`
  are both 0; `git branch --show-current` before each commit on a shared checkout; `git ls-tree
  origin/main -- <path>` before deleting something as obsolete.
- **Regroup** with `git reset --soft <the merge-base taken right after the rebase>`, never
  `origin/main`. A conflicted rebase leaves HEAD at the base's tip, and pushing that closes the PR:
  `git rebase --abort`, then `git push --force-with-lease=<branch>:<bad-sha> origin
  <old-sha>:refs/heads/<branch>`, then `gh pr reopen <n>`.
- **Merged or not**: a squash breaks ancestry, so ask GitHub (`gh pr list --head <branch> --state
  all`). Before pruning a worktree read its status and diff, and `git bundle create` an unmerged
  branch; deleting an unmerged remote branch is the owner's call.
- **CI**: a green run wakes nobody; watch it (`gh run watch <id> --exit-status`) and take the
  verdict from its log. A green PR stranded by a CI outage: `gh run rerun <id>`.
