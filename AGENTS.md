# Project guidelines — traen

The shared guide for every coding agent here; Claude Code reads it through `CLAUDE.md`. Every session
carries both, so they stay under 200 lines together: a rule for one part of the code goes in
`.claude/rules/`, which Claude Code loads with that part's files, and a procedure in a skill.

| Before you work on | Read |
|---|---|
| the plugin, the contract, a tool, the coach chat's texts | `.claude/rules/athlete-claude.md` |
| a migration, an ORM model, grants | `.claude/rules/database.md` |
| the dashboard (`web/`) or a screen's design | `.claude/rules/dashboard.md` |
| the gate on the owner's Windows PC | `.claude/skills/windows-gate/` |
| a failed rebase, a closed PR, a branch to prune | `.claude/skills/git-repair/` |
| a citation of `WORKLOG`, `wiki/`, `research/`, a decision `D<n>`, `E-A<n>` or an old sha | `.claude/skills/old-records/` |

## What traen is

An endurance-training app (triathlon, running, cycling) for a small, closed circle, not a commercial
product. One core, the `traen/` Python package (also a CLI), serves the web app (a Svelte SPA in
`web/` and its REST API), the hourly Garmin pipeline, the traen plugin (`plugins/traen/`, served at
`/mcp`: the athlete's own Claude reads the data and writes the plan) and the coach chat
(`traen/chat/`, the same tools in the app). Coaching happens in those last two and nowhere else. The
app makes six model calls (swim parse, shoe pick, coach chat, its subagent, its review's check, second
opinion). All state is in **one Postgres database**, athlete-scoped by **row-level security**. It runs on Scaleway.

Out of scope on the owner's word: a workout push to the watch (D39); coach buttons outside the Coach
screen, an admin page or health forms (D5, D298); an illness beyond the plan store's episode, so no
severity, symptoms or inferred illness (D221); a plan item measure outside its closed list, such as
ACWR, a ramp rate or a vendor score (D123). An athlete's Garmin Personal API key serves only that
athlete's own data (Garmin's terms, D219).

## Product invariants

- **Thresholds only via the pipeline.** `ThresholdAnchorCandidate` is read by
  `traen/analytics/threshold_state/` and, for metadata only, `traen/analytics/distribution.py`
  (`threshold-pipeline`). A threshold is never hand-computed: a declared value enters as a candidate,
  and readers call `get_threshold_state` / `select_authoritative`.
- **Structured Authoring Contract.** Every fixed quantitative fact in a session (rep count, per-rep
  distance or time, prescribed rest or intensity) lives in a structured field, never in a
  `description`. `STRUCTURE_IN_PROSE` is a hard gate on every write.
- **Manual activities share the device write path.** A self-report is stored verbatim as
  `RawActivity(provider="manual")` and transformed through `traen/sync/manual.py`, so `traen db
  retransform` replays it identically. A later device sync supersedes the overlapping self-report,
  and deleting a self-report never touches a synced row. Never write a second completion store.
- **The past/done guard** (`traen/coach/past_guard.py`) binds every session write: a change to a
  session dated before the athlete's today or already matched to an activity is refused. Only the
  test seeds pass `allow_past_or_done` (`past-done-override`).
- **Give Claude the right data at the right time** (the owner, 2026-11-29): a change to what the
  athlete's Claude reads is judged by what each tool requires and returns, how the tools work
  together, and which ones Claude actually calls.

## Start here

- **The current state** is `git log origin/main` and the open pull requests; no file tracks it.
- **`science/`**: the sports science traen's rules rest on: checked claims (`evidence.md`, cited as
  `E-S01`) and a library of source notes.
- **`scripts/harness/`**: the single quality gate. A check's docstring says what it enforces and why,
  and the check wins over any prose.
- **The CLI**: `traen --help` is the map. No command writes the plan. Never run `notify keygen` again:
  a new push key orphans every device. `scripts/prod/traen_prod.py --subject <email> [--write] --
  <command>` runs one command on production as one athlete, on the read-only role unless `--write`.

## Core rules

- **No backward compatibility in code, but the schema is live.** Change interfaces directly, no
  shims. **Never edit an existing migration; always stack a new one**: production has run every one
  on `main`, and an edit never runs there. A column the running image names leaves in two releases.
- **Never delete athlete-provided data**; deactivate, close or supersede. The Garmin mirror is a
  cache a resync rebuilds; what the athlete provides is canonical.
- **Pydantic at the boundaries:** command and tool inputs, a model call's structured output, the
  boundary schemas (`traen/schemas/`) and settings; inside a module a plain record is fine. Fetch
  current Pydantic docs (context7).
- **Tenancy is implicit.** Never write `WHERE athlete_id = …`; enter `use_athlete()` (in the app, the
  resolved subject) and let RLS scope every query.
- **A new invariant earns a harness check, or a test where a test can state it**, with a docstring:
  one failing plant and one passing near-miss, more only for a cited incident. A seam another reader
  will need is said in that code's docstring.
- **A design change needs an argument.** A change to the plugin's tools, the authoring contract, an
  analytics, threshold or load rule, or a screen's design rests on agent architecture (current
  primary sources, cited in its commit message) or sports science (`science/`): nothing changes only
  because it can, and an earlier eval's verdict is evidence to weigh.

## Who decides what

The owner sets direction and reads no code. A change is sorted by the paths and actions it touches,
never by its size; in doubt, go up a tier.

- **Tier 3, ask the owner, one approval per action:** anything that deletes athlete-provided data;
  anything in the owner's claude.ai account or his notes document; a model run that spends beyond an
  agreed cap.
- **Do it when the work calls for it, then tell the owner what was done:** a production data rewrite,
  retransform or recalculation that follows a change he approved, run through the real write path
  after a dry run; a manual backup; a schema drop; a change under `infra/scaleway/` (its plan read
  before it applies). These limits stay: never touch the `traen-probe` container and never run
  `docker ... prune`; delete no container, backup or local folder of his that you did not make; read
  his notes document for structure and counts only.
- **The connected traen plugin:** a read tool when relevant; a write tool only with a really good
  reason (a test, migration work, the weekly AI estimates he ordered, D318), and then tell him what
  was written. Never to coach. Any other read of more than a few calls goes through `traen tool` or
  `traen db export-snapshot` on the read-only role from his PC, uncounted as his Claude's (D271).
- **Tier 2, the owner's decisions first, an independent review, a read-back on production:**
  `alembic/versions/` and the ORM models; row-level security, grants and sign-in; what the athlete's
  Claude reads (`plugins/traen/`, the contract, a published tool's docstring or schema, the published
  set); a sports-science rule (the scope in `.claude/agents/sport-science-reviewer.md`); behaviour on
  a screen the athlete will notice; a new model call; a new kind of stored athlete data. One with no
  real choice for the owner proceeds and is reported, its review and read-back kept.
- **Tier 1, proceed and report:** everything else.

An approved design covers its packages: they run as tier 1, except that a tier 3 action still asks and
a tier 2 package brings its decisions only. The orchestrator decides architecture and records it in the
commit message, which the squash merge keeps: what, why, how to reverse it (`git log --grep` finds it).

## Production and athlete data

- Subagents write nothing to production. Production reads are the orchestrator's, on the read-only
  role; print counts and structure, never a connection string, a database exception's text, an email
  address or a secret's value. Never read `.env`.
- No athlete text in git: structure, ids and counts only. Raw text and a held-out evaluation set stay
  in local folders outside the repository, which is public: no names, local paths, production
  addresses, or real recorded values in tests (invent values that keep the relations; D189).
- The call record never stores a call's arguments, results or text; a log carries an exception's type
  and a refusal's code, never its message (D126, D195). No athlete text goes to a model provider whose
  terms let it use the text: all six model calls run on Anthropic.
- An agent of another vendor reads this repository and structure-only material, nothing else, except
  the owner's own training numbers that `traen db export-snapshot` writes (his word, 2026-12-02).

## Development

- SQLAlchemy is **synchronous** here, and the model SDKs live only inside `traen/llm/drivers/`. The
  stack and why each pin: `pyproject.toml` and `Dockerfile` comments.
- `uv sync --locked --extra dev`, then `bash scripts/dev_postgres.sh` (re-run after a container
  restart). A local `.env` may name a gone or remote database: override both `DATABASE_URL` and
  `APP_DATABASE_URL`. Two agents on one machine each set their own `TRAEN_TEST_DATABASE_URL`.
- **Run `python scripts/harness/check_repo.py`** before claiming work is complete; `--fast` is ruff
  and the guards.

## Branches, PRs and git safety

- **Every change goes through a `claude/*` branch and a PR** from the latest `origin/main`, in a git
  worktree when it touches many files; before branching, `git rev-list --count origin/main..HEAD` and
  `HEAD..origin/main` are both 0. Never skip `.githooks/pre-push` with `--no-verify`.
- **Merging is automatic.** CI gates every PR; on a green gate `auto-merge.yml` squash-merges it and
  deletes the branch (never a draft), and merges `main` into a green head that is behind, so pull
  before you push again. A red PR stays open to fix. A green `main` deploys itself when a
  deploy-relevant path changed (rollback and restore: `infra/scaleway/README.md`). A merged branch is
  finished: follow-up work is a new branch.
- **Many agents work here at once.** Commit early; never `git stash`; never `git checkout`, `restore`
  or `reset` files you did not change. Stage explicit paths, never `git add -A`, `git add .` or `git
  commit -a`. Check `git branch --show-current` before each commit on a shared checkout.
- **Run `git rebase` bare** and check its exit code before any push; never pipe it or chain a push.
- Brief every subagent on these rules, and have it test a baseline in a worktree of the base commit.
