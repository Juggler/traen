# traen

An endurance-training app (triathlon, running, cycling) for a small, closed circle of athletes,
not a commercial product. This page says why traen exists and what it is built to look like.

## Why traen exists

Endurance athletes collect a great deal of training data and have few places that show it
truthfully: what was planned, what was done, how the body answered and what comes next.
Coaching now happens in a general-purpose assistant, which is only as good as the data it can
read and the plan it can write safely. traen is that place, in three parts:

- a **web app** that shows the athlete their plan, sessions, activities, stats and thresholds;
- the **Garmin data pipeline** that feeds it what the athlete actually did;
- the **traen plugin**, through which the athlete's own Claude reads that data and writes the
  plan, behind the same server-side gates as every other writer.

**For whom, to what end.** A handful of self-coached athletes, each with their own Claude, and
one operator who runs the system and trains too. Each sees their training truthfully, and their
Claude reads and writes it reliably: every number comes from what was measured or declared, says
where it came from, and agrees with every other place that shows it.

**What traen is not.** A commercial product (no billing, teams or scale programme); an in-app
coach or a self-hosted model; a tool with a coach role. Each athlete connects their own Garmin
account with a Garmin Personal API key they create and paste on Profile, stored encrypted.

## Target architecture

The final design the owner fixed on 2026-10-28. Each pipeline stage's rules are in its module's
docstring (`traen/sync/`, `traen/transformers/`, `traen/analytics/`).

```text
 Athlete's browser ──► Svelte SPA ─────────────┐  Google login
 Athlete's Claude ──► traen plugin ──► /mcp ───┤  the app's own OAuth
                                               ▼
   ┌────────── one FastAPI app: `traen serve`, one Scaleway container ────────────┐
   │  /api/*  the dashboard's views          /mcp  the published tools            │
   │  TRAEN CORE: plan verbs and gates, load, zone and threshold math, analytics  │
   │  /api/coach  the coach chat: one endless thread, the published tools in-app  │
   │  three model calls: the swim-report parse, the shoe pick, the coach chat     │
   │    └──► all three ──► Anthropic                                              │
   └───────────────────────────────────────────┬──────────────────────────────────┘
                                               ▼
                      one Postgres database (row-level security, Alembic)
                                               ▲
          Job `migrate`, before each deploy: `traen coach upgrade` (Alembic to head)
          scheduled Job `mirror-sync`: `traen sync --all`, then `traen doctor --all`
                                               ▲
                     Garmin Connect, through each athlete's Personal API key
```

**One core, many adapters.** The plan write verbs, the validation gates, the load, zone and
threshold math and the analytics form one callable core in the `traen/` Python package. The
CLI, the `/mcp` tools and the REST API are thin adapters over it, so every surface answers
alike. Logic never lives in a route or a tool decorator.

**Safety lives in the core, never in a prompt.** A Claude with no traen doctrine can call the
write tools, so validation, the past/done guard and the stale-revision check run server-side
and fail closed, whoever calls.

**Coaching lives in the athlete's Claude.** The plugin is a manifest, one server URL and two
skills: `athlete-notes`, which says how the plan is kept in traen, and `training-evidence`, the
graded sports science. `/mcp`
publishes the tool registry and one document, the Structured Authoring Contract
([`docs/mcp/authoring-contract.md`](docs/mcp/authoring-contract.md)). Push notifications tell
the athlete's phone when their Claude adds a check-in or changes the plan.

**One source of truth.** All state is in one Postgres database, athlete-scoped by row-level
security, its schema owned by Alembic; every page is built from it and stored until its data
changes. It holds three kinds of data, and the line between them matters for backups, repairs
and what a resync may destroy:

- *cache*: the Garmin mirror (activities, streams, wellness), which a resync rebuilds;
- *canonical*: what cannot be rebuilt (the plan and its revisions, the season plan, threshold
  declarations, reports, check-ins and comments, manual activities); athlete-provided data is
  closed or superseded, never deleted;
- *derived*: stored dashboard pages, served until a write touches their inputs; safe to delete.

**Low operations.** Managed services over self-hosting: one container, one database and one
scheduled sync on Scaleway, defined in Terraform ([`infra/scaleway/`](infra/scaleway/README.md)).
`traen doctor` fails the sync Job on a dead Garmin feed, unless that athlete's alarm is muted.

**Dependency direction.** Imports flow down through six layers, never back up: `layer-order` holds
every module to `LAYERS` in [`scripts/harness/architecture.py`](scripts/harness/architecture.py).

**The invariants every change keeps** are said once in [`AGENTS.md`](AGENTS.md) and enforced
in the core or by [`check_repo.py`](scripts/harness/check_repo.py): thresholds only through the
selection pipeline, every quantitative session fact in a structured field, manual activities on
the device write path, and the past/done guard on every session write.

## Read next

- [`AGENTS.md`](AGENTS.md) and [`CLAUDE.md`](CLAUDE.md): how to develop here.
- [`WORKLOG.md`](WORKLOG.md): goals, open work and the decisions.
