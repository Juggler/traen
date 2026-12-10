# Project wiki — traen

The durable project documentation for traen: what it is for, how it is built, how it is run,
and the rules a change must keep. It describes the system, not the work in progress; the product
wiki also states, per function, what the owner intends and how far it is built.

**traen** is a web app that shows an athlete their training (sessions, activities, stats,
thresholds), fed by the Garmin data pipeline, plus the **traen plugin** through which the
athlete's own Claude reads that data and writes the plan. All coaching happens in Claude; the
app keeps only small, bounded model use (the swim-report parse and the shoe pick). It runs on
Scaleway.

**The working document is [`WORKLOG.md`](../WORKLOG.md)** at the repository root: goals,
unfinished work and open owner decisions live there, not here; the decisions made, which code
cites as `WORKLOG D<n>`, are the rows of [Decisions](decisions.md). There are no runbooks,
progress files or milestone folders in this wiki.

**The private archive.** Until 2026-11-28 traen was built in a private repository,
`Juggler/TPAgentLabCC`, now archived; this repository began as one commit of its cleaned `main`.
Every commit sha, and every `#n` issue or pull request number, cited in code or pages from before
then is that repository's, and readable only with access to it.

**Deleted pages live in the archive.** The last full wiki tree is at commit `b5ff3d60`
(`b5ff3d607d77efb4c675b195f0187a8b2d4ee1bb`): the milestones (m001–m008), the history (the v2
architecture record, the 2026 improvement pipeline and its `CROSS_GAP_NOTES.md`, the design
specs), and the programme records (agent design, session stimulus, MCP pivot, bug hunt, toolkit
evaluation, app performance). Read one with `git show b5ff3d60:wiki/<path>`. What still binds from
them has been moved into the pages below.

Code comments and pages cite those records by label. Under `wiki/` at that commit, unless a row
names another place:

| Label | Where |
|---|---|
| gap *N*, the cross-gap notes | `history/improvement-pipeline/` (`gapNN_*.md`, `CROSS_GAP_NOTES.md`) |
| audit §*n*, audit *n.n* (the agent data pipeline audit, 2026-09-02) | `overall-project/agent-data-pipeline-audit.md` |
| session stimulus, its D3, D4, D6, W1a–W4d, Phase *n* review, P*n*-*nn* | `overall-project/session-stimulus/` (the reviews in `implementation/phase-n-review.md`) |
| the agent design, G*n*, card *n* | `overall-project/agent-design/` |
| the MCP pivot, its tool review, its WP0–WP7, its D1–D9 | `overall-project/mcp-pivot/` |
| bug hunt, its WP1–WP10, BH-*n*, OD-*n*, R*n* | `overall-project/bughunt-2026-10/` |
| the toolkit evaluation, TK-A–TK-D | `overall-project/toolkit-eval-2026-10/` |
| app performance, root cause A–D | `overall-project/app-performance.md` |
| m002 and its TASK-, ARCH-, SEC-, TEST-, DEV-, D- ids; other milestones | `milestones/m00n-*/` |
| WORKLOG D*n*, the worklog's WP*n* (from 2026-10-28) | [Decisions](decisions.md), which keeps a row for every decision still cited; the decisions D1–D53 and the work packages up to WP24 in full at `git show 2167f0f35:WORKLOG.md`, D54–D125 at `git show b64f59e30:WORKLOG.md`, which also names the commits that keep each earlier package's record (WP25–WP48) |
| E-S*nn* | [`science/evidence.md`](../science/evidence.md) at the root |
| E-A*nn* | [Agent patterns](agent-patterns.md) |
| the technology stack page (deleted 2026-11-13) | `git show 623036db5:wiki/overall-project/project-framework/tech-stack.md`; why each pin exists is in the `pyproject.toml` and `Dockerfile` comments |

The coaching content (the skills, the procedures, the coaching identity) is at the same commit,
under `.claude/skills/`, `.claude/commands/` and `docs/mcp/`.

**Reading an archived commit.** It is not in this repository: fetch it from the archive by its
full sha (a short sha does not resolve), then read it by either:
`git fetch --depth=1 https://github.com/Juggler/TPAgentLabCC b5ff3d607d77efb4c675b195f0187a8b2d4ee1bb`
(`--depth=2` for a `<sha>^`). A cloud session needs the archive among its repositories. The archived commits code
and pages cite:

| Short sha | Full sha | What it keeps |
|---|---|---|
| `b5ff3d60` | `b5ff3d607d77efb4c675b195f0187a8b2d4ee1bb` | The last full wiki tree, and the coaching content |
| `2167f0f35` | `2167f0f3509b03c58f81cef33725a77588d77a1f` | `WORKLOG.md` with D1–D53 and the work packages up to WP24 |
| `b64f59e30` | `b64f59e3067e95dcba12847ca22ca9072079844b` | `WORKLOG.md` with D54–D125 and the commits of WP25–WP48 |
| `623036db5` | `623036db5a9c2d6f610eba79d9574d923c48e92e` | The technology stack page |
| `d5f370f5b` | `d5f370f5b758980db1df0f83a314803465a5b862` | The image library's old pictures (`design-direction/`) |
| `7add7cbe` | `7add7cbead4cd38c8a824640c02a30fa9c5bb32b` | The coaching skills under `.claude/skills/`, and `traen.agents` |
| `9ff22be18` | `9ff22be1864dc9a620223809e98ba963fe4c8768` | The Fly secrets copy script |
| `4027e4955` | `4027e49552a786ef67265c36cffcfbf2d1648397` | The 2026 gap pipeline's close-out (its scripts at `4027e4955^`) |
| `eeb8e17da` | `eeb8e17da13af675106d3944c802dc5aa6871b5f` | The capability ledger's removal (its code at `eeb8e17da^`) |

## Pages

- [Purpose](purpose.md): the problem, the users, the outcome, the
  product principles, the boundaries and the watch signals.
- [Decisions](decisions.md): one row per decision code or docs cite as `WORKLOG D<n>`.
- [Product wiki](product/README.md): traen's functions as a tree of short pages (Data, Plugin,
  UI, Plan): what each should do, how far it is built, what verifies it. Its
  [guide](product/GUIDE.md) says how to write a page.
- Project framework, the norms a change is held to:
  - [Architecture](architecture.md): the system map, the
    plugin and `/mcp`, the package map, the dependency direction, and where to add a change.
  - [Data pipeline](data-pipeline.md): Garmin → sync →
    transform → store → analytics → tools, with the rules each stage must keep, the manual path,
    wellness, thresholds, the swim parse, the plan store, and the repair and census runbook.
  - [Operations](operations.md): Scaleway deploy, container and Jobs, the uptime
    alert, secrets, backups and restore, the response-time budget, incident lessons.
  - [Security](security.md): assets, trust boundaries,
    principles and the decision triggers on accepted risks.
  - [Testing](testing.md): the gate, how CI runs it, the
    time-travel canary, test clocks, and the test norms.
  - [Cloud sessions](cloud-sessions.md): what a
    claude.ai/code session of this repository has and lacks on purpose.
  - [Workflow](workflow.md): git, pull requests, CI events and orchestrating agents: the tells
    and recoveries behind the git rules in `AGENTS.md`.
  - [Agent patterns](agent-patterns.md): dated findings from
    current sources on how agents are built and used here. The sports science lives in
    [`science/`](../science/README.md) at the repository root.
  - [UI/UX](ui-ux.md): the design language, tokens, copy,
    charts, accessibility and responsive floor, and how a screen is validated. The direction for
    every screen is [`DESIGN.md`](../DESIGN.md) at the repository root.
  - [Design log](design-log.md): the redesign's rounds, what each changed, what its critic found,
    and what is still open.
  - [Design direction](design-direction/README.md): the
    approved brief, the image library, the UX requirements and the feature inventory.

## Where a rule is enforced

Most of the framework is machine-checked. Before changing one of these, read the check's
docstring in [`scripts/harness/`](../scripts/harness/) (`python scripts/harness/check_repo.py
--list` names each check's module); the docstring wins over any page.

| Rule | Enforced by |
|---|---|
| Dependency direction (the layers); `schemas` at the bottom | `layer-order`, `schemas-at-the-bottom` |
| Threshold values read only through the selection pipeline | `threshold-pipeline` |
| Stored streams decoded in one place | `stream-read-chokepoint` |
| One resolver for the athlete's effort (RPE) | `rpe-resolution` |
| A stored instant's day and clock go through `traen.timezone` | `athlete-calendar` |
| ISO-week and Monday math lives in `traen/plan/dates.py` | `iso-week-home` |
| One transform result per raw activity; a completion is claimed, not checked for | `one-result-per-raw`, `completion-claim` |
| Analytic purity: environment, the domain core | `environment-purity`, `core-purity` |
| The overview brief (`athlete_overview`) reads measured data only | `overview-measured-only` |
| The served authoring examples pass the write gates | `authoring-contract-examples` |
| `/mcp` publishes the registry and nothing else, within its definition budget | `mcp-surface`, `mcp-tool-budget` |
| The served contract, the plugin's skills and the tool definitions name only published tools | `prompt-tool-refs` |
| Each plugin skill keeps the published frontmatter, its caps and its files; each evidence finding is graded and cited, never prescribed | `plugin-skill` |
| The query tool's data dictionary describes exactly its snapshot's columns, each named for its unit | `query-dictionary` |
| Every model call goes through the cost ledger; no request handler awaits one (the swim parse is a server job) | `llm-accounting-chokepoint`, `detached-model-calls` |
| Untrusted text reaches the filesystem only through `contained_path` | `contained-paths` |
| A production census connects read-only | `census-read-only` |
| The Scaleway Job slots, `cron/run.sh` and the Garmin freshener's grants agree | `job-schedule-lockstep` |
| Runtime content actually redeploys; the auto-merge gate follows CI | `deploy-filter-lockstep`, `automerge-gate-lockstep` |
| The image ships the dependencies it declares | `lockfile-covers-deps` |
| One Alembic head; migrations import cleanly | `alembic-single-head`, `migration-imports` |
| Design tokens, contrast, image budgets and UI copy counts | `ui-colour-literals`, `ui-token-contrast`, `ui-image-budget`, `ui-copy-plurals` |
| Every test-shaped file has a runner; fixtures do not rot by calendar | `test-discovery`, `dated-fixture-clocks` |
| The product wiki's page format, IDs, links and caps | `product-map` |
| `WORKLOG.md` and the agent-patterns page stay within their size caps | `worklog-size`, `agent-patterns-size` |

## What deliberately lives outside this wiki

| Location | What it is | Why it stays there |
|---|---|---|
| [`README.md`](../README.md) | Why traen exists and its target architecture, on one page (100-line cap) | GitHub shows it first; it summarises and points here, so the canon stays in this wiki. |
| [`WORKLOG.md`](../WORKLOG.md) | The one working document | Work in progress and open items change daily; the wiki changes when the system does. |
| [`CLAUDE.md`](../CLAUDE.md), [`AGENTS.md`](../AGENTS.md) | The development guides for agents | Tools read them from the repository root; they point into this wiki. |
| [`scripts/harness/`](../scripts/harness/) | The single quality gate (`check_repo.py` its entry point) | Executable truth: each check's docstring beats any prose about it. |
| [`docs/mcp/authoring-contract.md`](../docs/mcp/authoring-contract.md) | The Structured Authoring Contract `/mcp` serves | Runtime product, copied into the image and read by path. |
| `traen/**/README.md` | Package-internal docs | They live with the code they describe. |
| [`infra/scaleway/README.md`](../infra/scaleway/README.md) | The Scaleway resource map, bootstrap and Terraform runbook | It sits beside the Terraform it documents. |

## Conventions

- Say each rule once, where it is canonical ([purpose](purpose.md), principle 8): a pointer to a
  docstring or a check, not a restatement.
- An undecided topic says so and names the owner; it never presents an assumption as policy.
- A change that leaves a seam another reader will need (a column, an enum, a guard) records it
  in the code's own docstring.
- This wiki never holds athlete data; that lives in Postgres and is never committed.
