# Architecture

The top-level map of the system: where code belongs, which boundaries matter, and the shape a
change must preserve. The data's own path, from Garmin to a tool result, is
[data pipeline](data-pipeline.md); how it is deployed and run is [operations](operations.md).

## System context

What traen is, its three parts and its one database: `AGENTS.md`, "What traen is", and
[purpose](purpose.md). How they connect:

```
 Athlete's browser ──► Svelte SPA (web/dist) ──┐  session cookie
 Athlete's Claude ──► traen plugin ──► /mcp ───┤  OAuth bearer
 Cloudflare freshener ──► /internal/garmin/* ──┤  FRESHENER_KEY
                                               ▼
   ┌──────────── ONE app: FastAPI `traen serve` (Scaleway container `traen-app`) ──────┐
   │  /api/*   the SPA's views; its six pages stored until a write (traen/pages/)      │
   │  /mcp     the published tools and nothing else, behind the app's own OAuth       │
   │  TRAEN CORE: plan verbs + validation gates, load and zone math, the analytics     │
   │  swim-parse jobs ──► Anthropic Claude Sonnet 5.5                                  │
   │  shoe-pick sweep ──► Anthropic Claude Haiku 5.5                                   │
   └───────────────────────────────────────────┬───────────────────────────────────────┘
                                               ▼
                         Scaleway Managed PostgreSQL 17 (RLS, Alembic)
                                               ▲
   Scaleway Job `mirror-sync`, every 8 h: `traen sync --all`, then `traen doctor --all`
   (and Job `evening-push`, 20:00 Copenhagen: the push for an unanswered check-in)
                                               ▲
                                        Garmin Connect
```

**One core, many adapters.** The plan write verbs, the validation gates, the load, zone and
threshold math and the analytics form one callable core that does not know how it is called. The
CLI, the `/mcp` tools and the REST layer are thin adapters over it, so every surface answers
alike. Logic lives in the core, never in a tool decorator or a route.

**The gates live in the core, whoever calls.** Every tool call names its calling surface (`mcp`
or the CLI); a call that names none is refused. Validation, the past/done guard and a stale
revision run inside the core, server-side and fail-closed, never in a prompt. The one document
`/mcp` serves is the authoring contract (`read_authoring_contract`); nothing else of traen's
reaches the athlete's Claude as text.

**Two presentations of one result.** A core read returns a rich domain result. The tools and
the CLI's `--json` serialise a compact view of it for a model; the REST layer shapes its own
view for the SPA. Shared compute; the tool path is never degraded to serve the UI.

**Three kinds of data, one database.** The Garmin-sourced rows (activities, streams, wellness) are
a cache a resync can rebuild. Everything else is canonical and cannot be rebuilt: the plan and
its revisions, the old season row (dormant since plan-store package 5), threshold declarations, the athlete's own reports, check-ins and
comments, and the manual activities (`provider="manual"`), which share the mirror's tables but
come from the athlete, not from Garmin. The line matters for backups, repairs and what a resync
may destroy; athlete-provided data is never deleted. Beside both sits derived data, the stored
pages, the data versions and when each page was last served (`page_cache`, `athlete_data_versions`,
`page_views`): deleting any of it costs only a rebuild.

## The traen plugin and /mcp

The athlete's own Claude (claude.ai, Desktop, Cowork, Claude Code) reaches traen's published
tools through one plugin, by the owner's decision of 16 October 2026 ("all the traen tools and
nothing else").

- **What Claude installs.** This repository is the marketplace
  (`.claude-plugin/marketplace.json`, one plugin) and `plugins/traen/` is the plugin: its
  manifest, a `.mcp.json` naming one `http` server, `https://traen.org/mcp`, and two skills:
  `skills/athlete-notes/` (`SKILL.md` and `assets/project-instructions.md`, the Project block it
  hands the athlete) and `skills/training-evidence/` (`SKILL.md` and one graded evidence file per
  theme under `references/`, WORKLOG D238). No other skill, and no commands, agents or hooks
  (`mcp-surface`). `athlete-notes` says how the plan is kept in traen (the opening reads, plan
  items, records), with no safety text (WORKLOG D120); `training-evidence` carries the science
  reviews' findings, each graded and cited, never a rule. Frontmatter, caps and the evidence rules
  are `plugin-skill`'s. A release raises `version` in both files; Claude reads `plugin.json`'s.
- **What `/mcp` serves** (`traen/app/mcp/server.py`): the MCP SDK's low-level server over
  stateless Streamable HTTP, answering in JSON. `tools/list` is exactly `ALL_TOOLS` in
  `traen/app/tools/__init__.py`, the core 32; the 9 `OPTIONAL_TOOLS` are implemented, tested
  and never served. Each definition is the tool's whole docstring and its schema, plus a title
  and behaviour hints (`tools.tool_annotations`: reads run unprompted, a destructive write
  always asks, `sync_now` is the one open-world tool). No prompts, resources or instructions.
- **Who it acts as.** Every call runs as the athlete the token names, inside the RLS scope, as
  the `mcp` caller (`MCP_CALLER`), which writes authored `"mcp"` and holds full authority by the
  owner's decision. What binds every writer binds it too: validation, the past/done guard and a
  stale `base_revision` (`plan/revision.py`). A database error reaches the caller as its type
  and SQLSTATE only (`toolspec.tool_error_text`), never its text, which can quote the
  connection string; any other error whose message quotes one reaches it as its type.
- **Read before write.** `put_sessions` and `put_plan_items` take the `brief_token` of `plan_brief`
  (`traen/app/tools/plan_gate.py`): none is `NO_BRIEF`; a stale, expired, forged or another
  athlete's is `STALE_BRIEF`; both name `plan_brief` and write nothing. The gate is the adapters'.
  Both compare the token's two marks, the item stamp and the athlete's input in the app
  (`interactions/input_log.py`, D200), under the athlete's item lock, in the write's own transaction
  (`item-write-stamp` holds every caller of both core writes to it, `athlete-input-noted` every writer
  of that input to noting it; the session write's comparison is handed in, since `coach/write/` may
  not import the item write). Lock order: the item lock, then
  the week rows; a plan write's wait past 10 s (`db/scoped.py`, `LOCK_WAIT`, `plan_revert` included) is `BUSY`, a
  named retry. An item write returns a fresh token only after a change; `plan_revert` is not gated
  and hands out none. Both writes' YAML takes no anchor, alias or merge key (`schemas/yaml_keys.py`).
- **Every call is recorded.** The handler every call passes through (`toolspec._make_handler`,
  for `/mcp` and `traen tool`) writes one `tool_calls` row per call of a known tool once the tool
  has finished, in its own session, failing open (`traen/app/mcp/calls.py`): the tool, outcome
  (`ok`, `refused`, `refused_no_brief`, `refused_stale_brief`, `error`, by the rule in `calls.outcome_of`), on a
  refusal its code (`calls.refusal_code_of`: `BUSY`, `STALE_BASE_REVISION`, `STRUCTURE_IN_PROSE`, `INVALID_ARGUMENTS`, …;
  never its message), duration, caller, and on `/mcp`
  the token's client reference and a client family from the User-Agent. A stateless call carries
  no `initialize`, so the User-Agent is the only client hint (`_meta` would carry a self-reported
  `clientInfo` if a client sent one; none is read). A record is one connection from a small pool
  of its own (`session.get_side_engine`: its checkout and connect bounded at two seconds, so a
  full shared pool never queues it) and one transaction: the engine's tenant stamp, the record's own two-second statement and lock
  timeouts, the subject's athlete resolved and stamped in one statement
  (`tenancy.scope_transaction_to_subject`), the insert. A call whose tool could not reach the
  database is not recorded, so its answer never waits twice.
- **The sign-in** (`traen/app/mcp/oauth.py`). The app is its own OAuth 2.1 authorization
  server: protected-resource metadata naming exactly `<APP_BASE_URL>/mcp`, authorization-server
  metadata at the root issuer, dynamic registration limited to Claude's callback and loopback
  addresses, PKCE S256, and a consent page that signs the athlete in with Google first through
  the dashboard's own `/login` and `/auth/callback`. Every artifact is a payload signed with a key
  derived from `SESSION_SECRET`, so nothing is stored and a redeploy signs no one out. The price
  is that a token cannot be revoked on its own (an hour for access, 30 days for refresh), so the
  closed circle is checked at consent, at every token issue and on every request.
- **Installing it** is the athlete's: Claude → Customize → Plugins → Add marketplace
  `Juggler/traen` (a public repository, so no GitHub access is needed), install `traen`, then Connect it and sign in. On a Team or Enterprise account an Owner adds the
  connector.

**Tool rules.**

- **Dates.** Tools take and return ISO dates; storage keeps `(iso_week, day)` (`plan/dates.py`).
  A stored `day` is never rewritten, so a faithful resubmission is no change (`plan/dates.py`). Compute an athlete's day
  inside `athlete_context()` / `use_athlete()`; outside it, `athlete_today()` is the process
  zone. Instants (`created_at`, sync windows, `generated_at`) stay UTC.
- **Registering a tool.** Put it in `ALL_TOOLS` or `OPTIONAL_TOOLS` (`tests/traen/app/test_tool_seam.py`
  holds both to the names in `tests/traen/app/tool_sets.py`, and pins every tool's hints). A read joins `_READ_ONLY`. A write is destructive
  unless it is in `_ADDITIVE_WRITES`, idempotent only in `_IDEMPOTENT_WRITES`, open-world only
  in `_OPEN_WORLD`. Publishing an optional tool means moving that tool alone into `ALL_TOOLS`,
  within its cap, with text that names only published tools (`prompt-tool-refs`).
- **One contract per tool.** Each tool's annotated signature renders into one Pydantic model
  (`toolspec.input_model_for`) that both publishes the schema and validates the incoming JSON
  before the callable runs (`tests/traen/app/test_tool_contract.py`). Nested inputs are typed
  models (`SessionReportPatch`, `list[StrengthSetActual]`); only the toolkit's statistics stay
  text (`StatText`), validated by pattern.
- **The definitions are a budget** (`AGENTS.md`, "The MCP surface"; `mcp-tool-budget`). A
  description is one paragraph: what it returns, when to use it, what to call next. A nested
  model's docstring is sent again as its schema description inside every tool that takes it, so
  keep it to one line. A description carries no history, issue number or rationale: those go in a
  code comment above the function.
- **Results** are JSON text (`toolspec`'s handler serialises the return value); a read that could
  run long says how to narrow it. Results describe the numbers, never the athlete's state.

**The MCP pivot's owner decisions (2026-10-16/17) still in force** carry that programme's label
(`MCP pivot D<n>`, decoded in the [wiki index](README.md)), not a row of `decisions.md`, and are
stated where each applies: MCP pivot D1 (the commute as a standing commitment) in
[data pipeline](data-pipeline.md), D2 (`athletes.sex`) in [security](security.md), D3 (the
past/done guard) and D6 (the core tools; an optional one is published when needed) in `AGENTS.md`.
D9 (Garmin's race mark as capability evidence) left with the capability ledger (WORKLOG D56); the
overview still reads the mark (`analytics/overview/collect.py`). Two more:

| # | Decision |
|---|---|
| MCP pivot D4 | `plan_audit` keeps the numbers; of the doctrine-threshold flags only `LONG_RUN_SPIKE` stays, advisory and never a gate (its published flags are `LONG_RUN_SPIKE`, `WORKOUT_TYPE_MISMATCH`, `HR_TARGET_UNSUITABLE` and `STALE_ANCHOR_TARGETS`, `audit/models.FlagCode`). |
| MCP pivot D5 | The server-side swim parse stays: one bounded call, not an agent. |

**Push notifications** (`traen/notifications/`) tell the athlete's phone, with the app closed,
that their Claude added a check-in or changed the plan (WORKLOG D5). The producers are five
published tools. `create_check_in` sends "New check-in" when it creates a check-in asked for
today (a tap opens Today), and `update_check_in` "Check-in changed" when it moves one onto
today; `put_sessions` and `plan_revert` send "Training updated", with
Claude's reason as the text, only when the write changed something (a tap opens the week; a
burst of writes coalesces into one buzz). A plan-item write that changed something
(`put_plan_items`, `plan_revert`'s item forms) sends the same kind with the fixed body "Plan
updated", stored as such, and a tap opens the Plan screen: `notify_plan_items_change` takes no
text, because the items are fenced from the read-only role and the push log is not. Each pushes after its commit, on one background worker
thread, as the resolved athlete (`dispatch.notify_later`), so the athlete's Claude never waits
on a push service. The athlete sees two switches, Check-ins and Plan changes, on the profile
card. `dispatch.py` reads the switches and devices in one transaction, sends with
none open, records in a second, and never raises: a failed push must not fail the write that
caused it. The kinds and the per-athlete switch columns are one list (`SWITCHABLE_KINDS` ↔
`NotificationPreference`, `tests/traen/notifications/test_kinds.py`): a kind is the enum, its
`KIND_COPY` and a stacked migration together. A push only points at what the dashboard already
shows; there is no badge, quiet hours or arbitrary send. iOS 18.4+ Home Screen web apps take the
declarative path (no service worker), other browsers the same payload through `web/public/sw.js`;
404 and 410 from a push service drop the device.

## Repository layout

| Area | Responsibility |
|---|---|
| `traen/` | The product (see the package map). |
| `alembic/` | The one schema authority: stacked migrations that build every table and install the RLS policies, kept equal to the ORM (`AGENTS.md`, "Core rules"). |
| `web/` | The SPA (Svelte 5, `web/src` → `web/dist`), served single-origin by the app. No Python imports `web/`. |
| `tests/traen/` | The test suite. Only `tests/traen/` (and `tests/__init__.py`) is tracked. |
| `.claude-plugin/`, `plugins/traen/` | The marketplace and the plugin: a manifest, one server URL and the `athlete-notes` skill. |
| `docs/mcp/authoring-contract.md` | The Structured Authoring Contract `/mcp` serves, copied into the image. |
| `infra/` | `scaleway/` (Terraform for every runtime resource), `meta-relay/` (the Cloudflare Worker Meta calls go through), `garmin-token-freshener/` (the Worker that refreshes Garmin tokens). |
| `cron/run.sh` | The scheduled slot runner a Scaleway Job starts (`sync`). |
| `scripts/harness/` | The single quality gate: `check_repo.py` (the entry point), `gate.py` (the registry), the check modules, `paths.py` and `common.py`. |
| `scripts/` (other) | Operator tools: `infra/` (deploy, restore drill, plan guard), `ops/scw_logs.py` (Cockpit logs), `perf/` (the response-time budget), `prod/traen_prod.py` (one CLI command against production), `images/renditions.py`, the census scripts. |
| `wiki/` | Project documentation. |

## Package map (`traen/`)

| Module | Responsibility |
|---|---|
| `cli.py`, `commands/` | The Typer app and one thin module per command; commands parse arguments and render, domain work is delegated downward. Every command takes `--help`; most commands take `--json`; `traen tool NAME` prints what the tool returns. |
| `garmin/`, `sync/` | The Garmin pull: per-athlete encrypted logins (`garmin/vault.py`), the token freshener's endpoints, `SyncService` (list → fetch → raw rows → transform: the orchestrator, each step a module of `sync/`: `fetch.py`, `transform.py`, `plan_match.py`, `strength_capture.py`, `supersede.py`, `session_reports.py`), the wellness sync, the manual path (`sync/manual.py`) and supersession. See [data pipeline](data-pipeline.md). |
| `transformers/` | Pure transforms over raw Garmin and FIT data: parsing, laps and splits, bouts, the session label (`domain_classifier.py`), loads. |
| `analytics/` | Everything computed from the stored rows: load (CTL/ATL/TSB), zones and distribution, wellness, execution and adherence, the threshold **selection pipeline** (`threshold_state/`, the only sanctioned way to read a threshold), the session toolkit (`session_analysis/`), the dated plan audit (`audit/`), forecast, prescription, expected response and the prediction record, the overview brief, race demands, environment, sync health, and the words every read says a flagged recording in (`flagged_recording.py`). |
| `plan/` | The plan's data model, its write gate and its stores' reads: schema (`extra="forbid"`), the date boundary (`dates.py`), the loader (`loader.py`, rows to `WeekFile`), the sessions' compact and full reads (`session_read.py`), the items' (`items_read.py`) and the standing commitments' (`commitment_read.py`), the revision tokens (`revision.py`), a week's drift (`drift.py`), a write's change kind (`session_change.py`), the overlaid plan's types (`overlay.py`), the YAML interchange (`file_io.py`), validation (`validation.py`, the `STRUCTURE_IN_PROSE` gate among it), prescriptions, commitments, test protocols (the season model left in plan-store package 5). |
| `coach/` | The plan write path over Postgres: `write/` (validate fail-closed, then rows and revisions, a module per step: `validate`, `txn`, `revisions`, and one per verb; `put_sessions` writes dated sessions in one transaction), `past_guard.py`, `draft.py` (a draft laid over the stored plan as a write would leave it), `audit_read.py` and `forecast_read.py` (`plan_audit`'s and `training_forecast`'s reads of it), `derived.py` (derived values are no change), the item store's write (`items/`) and the standing commitments' writer (`commitments.py`). |
| `interactions/` | The athlete's own input: check-ins and comments (`store.py`), the post-session record (`session_report_write.py`, its one upsert, and `session_report.py`, its reads), the input reads (`athlete_input.py`), and the swim-parse job registry (`swim_jobs.py`; the claim, hand-back and orphans it shares with the shoe pick are `traen/job_queue.py`). |
| `shoes/` | Running shoes (WP45): `rules.py` (pure: the order of shoe types per kind of run, the tie, the warning sentence) and `store.py` (each recorded run's derived shoe, each shoe's distance, the athlete's writes) and `pick_job.py` (the background sweep that puts a shoe on each planned run of the coming 7 days, through the shoe-pick call); the tables are `db/shoe_models.py`. |
| `hr_quality/` | Heart-rate findings (WP47): the detector, pure code (`series.py`, `detector.py`, constants in `config.py`), and the findings' store, the transform's write and the operator's scan (`service.py`); the table is `db/hr_quality_models.py`. See [data pipeline](data-pipeline.md). |
| `llm/` | The model path: the two calls, `swim_parse.py` and `shoe_pick.py`, the structured drivers (`drivers/openai.py` speaks the Responses dialect for OpenAI and Meta; `drivers/anthropic.py`), `accounting.tracked_message` (every call's spend in `llm_cost_events`), `models.py` (provider-qualified refs and their permitted efforts) and `pricing.py`. Only `traen/llm/drivers/` may import a vendor SDK (`llm-accounting-chokepoint`). |
| `notifications/`, `integrations/` | Push (above); the outbound transport that knows nothing about athletes: `webpush.py`. |
| `pages/` | The dashboard's six pages (Today, Week, Session, Activity, Plan, Stats/Profile): the payload builders (`dashboard/`), `build.py` assembles each, `cache.py` keeps it per athlete until a write to what it reads moves the athlete's data version (the rule is that module's docstring). |
| `app/` | The FastAPI host: the REST layer (`rest.py`, `interactions_api.py`, `notifications_api.py`, `feedback_api.py`, `shoes_api.py`), Google login, `/mcp`, its OAuth and the tool contract it publishes (`app/mcp/`; `toolspec.py` renders each definition and validates each call), the tools (`app/tools/`), request telemetry, and the SPA. Text a request or a tool call carries becomes a filesystem path only through `paths.contained_path` (`contained-paths`). |
| `db/` | SQLAlchemy 2.0 (synchronous) over one Postgres: the ORM models, `identity.py` (users and athletes, their timezone and sex, in tables without RLS), `session.py` (stamps `app.athlete_id` per transaction so RLS scopes every query; `register_models` lists every model module), `context.use_athlete`, `tenancy.py` (an authenticated subject resolved to its athlete: `athlete_context`, `resolve_athlete_id`, `provision_user`; the app adds which surface made a call, `app/surface.py`), advisory locks (`locks.py`), `UTCDateTime`. `coach.migrate_to_head` bootstraps a database (Alembic to head, then a refusal of a runtime role that bypasses RLS; it seeds no athlete), and `coach.seed_athlete` seeds one (`provision_user`). |
| `schemas/` | Pydantic boundary models shared across the package. |
| `config.py` | `TraenSettings` (pydantic-settings): every setting, validated at construction. |
| `timezone.py`, `enums.py`, `zone_defaults.py`, `intensity_domains.py`, `intensity_resolver.py`, `rpe.py`, `memo.py`, `output.py`, `clock_text.py`, `tss.py` | Leaves: the athlete calendar (the one definition of "which day"), shared enums, the default zone sets, the one intensity-domain table per sport, the intensity resolver (a relative target resolved against the athlete's anchors), the one RPE module, the per-request read memo, CLI output helpers, the one pace and clock text writer and reader, the one TSS formula. |

## Dependency direction

Imports flow **down** through six layers; within a layer they are free, and nothing flows back up:

```
entry (cli, commands) → host (app) → pages → services (coach, sync, garmin, shoes, llm, …)
  → analytics → base (schemas, db, transformers, plan, interactions, config, the leaves)
```

`layer-order` holds every module under `traen/` to it, function-local imports included. Which
package sits in which layer, and the few modules placed apart from their package with the reason
for each, is `LAYERS` in `scripts/harness/architecture.py`. The read a lower layer needs moves down
(the plan's store reads sit in `plan/`, below the analytics); code that composes two layers moves up
(the draft's reads, which parse a draft with the write path and hand it to the analytics, are
`coach/audit_read.py` and `coach/forecast_read.py`). Tenancy, which every adapter needs, is `db/tenancy.py`.

- `db/` imports only `config`, `enums` and the leaves `timezone` and `memo`.
- `schemas/` sits lowest in base: what it may import is `SCHEMAS_MAY_IMPORT`
  (`schemas-at-the-bottom`), and a model a schema needs from above moves down, leaving no
  re-export behind.
- Threshold values are read only through the selection pipeline: `AGENTS.md`, "Product
  invariants".

## Principles

The product invariants (thresholds, the authoring contract, manual activities on the device
write path, the past/done guard) and the core rules (no backward compatibility but a live schema,
Pydantic at the boundaries, implicit tenancy, a check per invariant, the seam in the docstring) are
in `AGENTS.md`.
Two more:

1. **Never cache athlete-scoped state in a global**: a cache is per request and tenant-keyed
   (`traen/memo.py`), or the page store, which is a table under the same RLS
   (`traen/pages/cache.py`).
2. **Model choice is a provider-qualified setting**, not a constant (`swim_parse_model`,
   `swim_parse_escalation_model`, `shoe_pick_model`), validated at settings construction; the boot preflight demands
   a key for every provider a configured ref names.

## Where to add common changes

| Change | Start here |
|---|---|
| A CLI command | `traen/commands/<name>.py`, registered in `traen/cli.py`; tests in `tests/traen/`. |
| An analytics metric | `traen/analytics/`; read it from a tool or a dashboard builder, never compute it in a route. |
| Threshold logic | `traen/analytics/threshold_state/`; never query `ThresholdAnchorCandidate` from outside it. |
| A boundary schema | `traen/schemas/`, Pydantic 2. |
| A transform or classifier change | `traen/transformers/`. Stored rows change only by `traen db retransform` ([data pipeline](data-pipeline.md#repairs-and-censuses)). |
| A tool | `traen/app/tools/`: register it (above), classify it, keep its definition within its cap. |
| A dashboard view | A builder in `traen/pages/dashboard/`, a route in `traen/app/rest.py`, the screen in `web/src`; a new request joins the [budget table](operations.md#app-responsiveness). |
| A notification kind | `traen/notifications/kinds.py` (the enum and its copy) and a stacked migration adding its switch to `notification_preferences`; then the producer calls a `notify_<kind>` one-liner in `dispatch.py`. |
| A harness check | A `check_<name>()` in the `scripts/harness/` module its subject belongs to, one line in `gate.REGISTRY`, a failing fixture in its test (`testing.md`). |
| A package under `traen/` | Its layer in `LAYERS` (`scripts/harness/architecture.py`); `layer-order` fails a package in none. |

## The bar for new work

- **A new table** is a stacked Alembic migration with its RLS policy, athlete-scoped unless it
  argues otherwise, with `athlete_id` built by `athlete_id_column()` (so the test reset's cascade
  reaches it), and green under the drift guard. A table holding a secret joins `SECRET_TABLES`,
  one holding athlete text the operator must not read joins `FENCED_TABLES` with its model marked
  `__fenced__ = True`, both in `traen/db/readonly_grants.py` and in the same change; fenced text is
  never a new column of a table the read-only role reads ([security](security.md), principle 7).
- **A new model call** goes through `accounting.tracked_message` with its own consumer label, runs
  as a job the server owns (never awaited by a request handler: `detached-model-calls`), and its
  model ref joins the boot preflight. The bar is high: coaching belongs in the athlete's Claude.
- **A removal or a rename** lists every consumer with file:line before it starts: grep the name
  across `traen/`, `tests/`, `scripts/`, `web/src`, `alembic/`, `docs/`, `wiki/`, `infra/` and
  `.github/`, and say which hits stay untouched on purpose. The consumers missed before: the
  request schema, a third boundary beside the ORM and the response
  (`model_dump(exclude_none=True)` drops what it does not name); the migrations; the seeds and
  fixtures (`tests/traen/plan_seed.py`, `tests/traen/e2e/gallery_seed.py`,
  `tests/traen/e2e/synthetic_athlete.py`); serialisers that handle named keys only; the harness's
  lists; and comments and docstrings that still call it live (a removed tool's name in another
  definition fails `prompt-tool-refs`).
- **A new dependency** justifies itself in a `pyproject.toml` comment, lands through `uv.lock`,
  and gets an upper bound wherever its behaviour was verified per major (raising one means
  re-verifying it). Vendor model SDKs stay
  importable only from `traen/llm/drivers/`.

## Known limitations

- **The process zone is the calendar's fallback.** Every day is resolved through
  `traen/timezone.py` in the athlete's stored zone (`athletes.timezone`); an athlete with no
  stored zone, and work outside an athlete scope, falls back to the pinned process zone
  (`TZ=Europe/Copenhagen` on the container and the Job). A bare `date.today()` is banned across
  `traen/` (ruff `TID251`), with no waiver.
- **Garmin credential sharing** is the knowingly accepted weak point; see
  [security](security.md).
- **One container instance** (`min_scale = max_scale = 1`): an OAuth code is spent once in the
  process that issued it (`traen/app/mcp/oauth.py`), so a second instance could redeem one twice.
  The swim-parse jobs run in-process too but are safe across instances
  (exactly-once claims, and either instance's sweeper adopts what the other drops), at the price of
  a rare duplicate parse. A deploy has a short window where the old instance drains.
