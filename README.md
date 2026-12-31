# traen

An endurance-training app (triathlon, running, cycling) for a small, closed circle of athletes. It
shows the athlete their training truthfully, and gives the Claude that coaches them the data to read
and a plan it can write safely.

> [!IMPORTANT]
> **Contributions are not accepted.** traen is a personal project, public to read. Please do not open
> pull requests or issues: they will not be taken up. The one exception is a security problem,
> reported privately as [`SECURITY.md`](SECURITY.md) says. There is no open-source licence; all
> rights are reserved.

## Why traen exists

Endurance athletes collect a great deal of training data and have few places that show it
truthfully: what was planned, what was done, how the body answered and what comes next. A model can
coach well, but only as well as the data it can read and the plan it can write. traen is that place,
in four parts:

- **The web app**: Today, Calendar, Plan, Stats and Profile, with a page for each session and
  activity. It runs on a phone's home screen and on a desktop, and sends push notifications.
- **The Garmin pipeline**: an hourly sync of what the athlete actually did and how they slept and
  recovered, turned into load, zones, laps, efforts and thresholds.
- **The traen plugin**: the athlete's own Claude reads that data and writes the plan through its tools.
- **The coach chat**: the app's Coach screen, where a coach on Claude uses the same tools, so an
  athlete needs no Claude subscription of their own. One endless conversation, with a monthly
  spending cap and, where it is switched on, a weekly review.

**For whom, to what end.** A handful of self-coached athletes, and one operator who runs the system
and trains too. Every number comes from what was measured or declared, says where it came from, and
agrees with every other place that shows it.

**What traen is not.** A commercial product: no billing, teams or scale programme. There is no public
sign-up either: only an athlete the operator has added can sign in.

## How it is built

```text
 Athlete's browser ──► Svelte SPA ─────────────┐  Google login
 Athlete's Claude ──► traen plugin ──► /mcp ───┤  the app's own OAuth
                                               ▼
   ┌────────── one FastAPI app: `traen serve`, one Scaleway container ────────────┐
   │  /api/*  the dashboard's views          /mcp  the published tools            │
   │  /api/coach  the coach chat: one endless thread, the published tools in-app  │
   │  TRAEN CORE: plan verbs and gates, load, zone and threshold math, analytics  │
   │  six model calls: the swim-report parse, the shoe pick, the coach chat, the  │
   │  subagent it hands research to, the check of its weekly review and the       │
   │  second opinion on a training decision                                       │
   │    └──► all six ──► Anthropic                                                │
   └───────────────────────────────────────────┬──────────────────────────────────┘
                                               ▼
                      one Postgres database (row-level security, Alembic)
                                               ▲
          Job `migrate`, before each deploy: `traen coach upgrade` (Alembic to head)
          Job `mirror-sync`, every hour: `traen sync --all`, then `traen doctor --all`
          Job `evening-push`, at 20:00: `traen notify remind --all`
                                               ▲
                     Garmin Connect, through each athlete's Personal API key
```

**One core, many adapters.** The plan write verbs, the validation gates, the load, zone and
threshold math and the analytics form one callable core in the `traen/` Python package. The
CLI, the `/mcp` tools, the coach chat and the REST API are thin adapters over it, so every surface
answers alike. Logic never lives in a route or a tool decorator.

**Safety lives in the core, never in a prompt.** Any Claude can call the write tools, so validation,
the past/done guard and the stale-revision check run server-side and fail closed, whoever calls.

**Coaching lives in two places, on one plan.** They are the athlete's own Claude, through the plugin,
and the coach chat; no other code coaches, and each write says which of the two made it. The plugin is
a manifest, one server URL and two skills: `athlete-notes`, which says how the plan is kept in traen,
and `training-evidence`, the graded sports science. `/mcp` publishes the tool registry and one
document, the Structured Authoring Contract
([`docs/mcp/authoring-contract.md`](docs/mcp/authoring-contract.md)). Push notifications tell the
athlete's phone when their Claude adds a check-in or changes the plan, when the app's coach, looking at
something between two weekly reviews, changed the plan, has a question or had promised to look, and in
the evening when a check-in is still unanswered.

**One source of truth.** All state is in one Postgres database, athlete-scoped by row-level
security, its schema owned by Alembic; every page is built from it and stored until its data
changes. It holds three kinds of data, and the line between them matters for backups, repairs
and what a resync may destroy:

- *cache*: the Garmin mirror (activities, streams, wellness), which a resync rebuilds;
- *canonical*: what cannot be rebuilt (the plan and its revisions, threshold declarations, reports,
  check-ins and comments, manual activities, the coach conversation); athlete-provided data is
  closed or superseded, never deleted;
- *derived*: stored dashboard pages, served until a write touches their inputs; safe to delete.

**Garmin through its official door.** Each athlete connects their own account with a Garmin Personal
API key they create and paste on Profile, stored encrypted and used for that athlete's data only.

**Low operations.** Managed services over self-hosting: one container, one database and a few
scheduled Jobs on Scaleway, defined in Terraform ([`infra/scaleway/`](infra/scaleway/README.md)).
`traen doctor` fails the sync Job on a dead Garmin feed, unless that athlete's alarm is muted. A
green `main` deploys itself.

**Dependency direction.** Imports flow down through the layers, never back up: `layer-order` holds every
module to `LAYERS` in [`scripts/harness/architecture.py`](scripts/harness/architecture.py).

**The invariants every change keeps** are said once in [`AGENTS.md`](AGENTS.md) and enforced
in the core or by [`check_repo.py`](scripts/harness/check_repo.py): thresholds only through the
selection pipeline, every quantitative session fact in a structured field, manual activities on
the device write path, and the past/done guard on every session write.

## What is where

| Folder | Holds |
|---|---|
| `traen/` | The Python package: the core, the web and tool host, the coach chat, the sync and the CLI |
| `web/` | The dashboard, a Svelte app |
| `plugins/traen/` | The Claude plugin: its manifest and two skills |
| `alembic/` | The database's migrations |
| `infra/scaleway/`, `cron/` | The Terraform, and what each scheduled Job runs |
| `science/` | The sports science the rules rest on: checked claims and their sources |
| `scripts/`, `tests/` | The quality gate and the operator's scripts; the test suite |

## Read next

- [`PRINCIPLES.md`](PRINCIPLES.md): the architecture and development principles.
- [`DESIGN.md`](DESIGN.md): how the screens look and behave.
- [`AGENTS.md`](AGENTS.md) and [`CLAUDE.md`](CLAUDE.md): the rules the coding agents that build traen
  work by, and how to set it up and run it; `.claude/rules/` holds the rules for one part of the code.
