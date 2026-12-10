# Purpose

The canonical statement of what traen is for and the principles that bind its design. It is
**normative**: it says what traen is trying to be, not what the code happens to be on a given
day. How far each function is built is in the [product wiki](product/README.md); the work to
close a gap is tracked in [`WORKLOG.md`](../WORKLOG.md).

## Problem

Endurance athletes (triathlon, running, cycling) collect a great deal of training data and have
few places that show it truthfully: what was planned, what was done, how the body answered, and
what the plan says next. Coaching itself now happens in a general-purpose assistant. That
assistant is only as good as the data it can read and the plan it can write safely.

traen is that place. It is three things:

- a **web app** that shows an athlete their training: the plan, sessions, activities, stats and
  thresholds, all computed from one database;
- the **Garmin data pipeline** that feeds it: sync, transform, store and analyse what the athlete
  actually did;
- the **traen plugin**, through which the athlete's own Claude reads that data and writes the
  plan, behind the same validation gates as every other writer.

All coaching decisions happen in the athlete's Claude, through the plugin. The app itself holds
only small, bounded uses of a model (today two, each a background job: parsing a swim report the
athlete typed, and naming which kind of run a planned run is for its shoe pick).

## Users and stakeholders

- **Athletes in a small, closed circle**: a few family members, close training partners
  and colleagues. Each is self-coached; there is no coach role and no approval workflow.
- **The operator**: one person, who runs the system, holds the Garmin credentials and is also an
  athlete.
- **Each athlete's own Claude**: a first-class consumer. Athletes connect their own Claude to
  traen through the plugin and pay for their own Claude access.

## Desired outcome

For the athlete: **they see their training truthfully, and their Claude can read and write it
reliably.** Every number on a screen or in a tool result comes from what was measured or
declared, says where it came from, and agrees with every other place that shows it.

For the system, the durable properties that outcome needs:

- Planned and done are kept apart and both kept: a session's plan, what was recorded, and the
  athlete's own words about it.
- Every write to the plan passes server-side gates, whoever calls, so a Claude without any traen
  doctrine cannot corrupt the data.
- The Garmin mirror stays fresh without anyone starting it, and a stale feed raises an alarm.

## Product principles

In priority order.

1. **One source of truth.** Data lives in exactly one place, one Postgres database. Every view
   is computed from it. A computed page may be kept (WORKLOG D47), but only as derived data that
   nothing reads as a source, served only while no write since has touched what it was computed
   from, and safe to delete at any time (`traen/pages/cache.py` holds the rule).
2. **One core, many adapters.** The plan write verbs, the validation gates, the load and zone
   math and the analytics are one callable core. The CLI, `/mcp` and the REST API are thin
   adapters over it, so every surface answers alike.
3. **Multi-tenant from the schema up.** Every athlete-owned row is athlete-scoped by row-level
   security; a user sees only their own data.
4. **Meet athletes in their own Claude.** The plugin distributes the tools, the authoring
   contract a plan write must follow, and two skills: `athlete-notes`, that says how the plan is
   kept in traen (what to read first and how a record is written, changed or closed), and
   `training-evidence`, the project's science reviews as graded findings to weigh (WORKLOG D238).
   Coaching decisions live in the athlete's Claude; traen ships no safety text (WORKLOG D120), and
   the write gates run in the core (principle 6).
5. **Low operations.** Managed services over self-hosted infrastructure; one container, one
   database, one scheduled sync.
6. **Safety lives in the core, never in a prompt.** Because a Claude with no traen doctrine can
   call write tools, every gate runs server-side and fails closed.
7. **Truthful data over clever data.** Every feature serves an athlete seeing their training
   truthfully, or their Claude reading and writing it reliably. An estimate names its basis; a
   missing reading is shown as missing, never as zero.
8. **Say each rule once, where it is canonical.** A rule restated in a second place drifts from
   the first. Code docstrings and harness checks are the canonical home of most rules; the wiki
   points to them.

## Boundaries

Explicit non-goals, still in force:

- **Not a commercial product, ever.** No billing, no teams or orgs, no marketing surface, no
  scale programme. This licenses simple, low-operations, trust-based choices.
- **No in-app coach and no self-hosted model.** Coaching is the athlete's own Claude, through the
  plugin. The app's model use stays small and bounded (the swim parse and the shoe pick).
- **No self-service Garmin onboarding.** Athletes share their Garmin credentials with the
  operator, who stores them encrypted. Knowingly accepted for a handful of trusted people; the
  first thing to revisit if the circle grows (see [security](security.md)).
- **No coach role.** Out of scope, though `users` and `athletes` stay separate tables so one
  could be added without reshaping the data.

## Watch signals

traen does not manage by numeric targets; a percentage invites gaming and explains nothing.
Each signal below has a defined reaction instead.

| Signal | Instrument | Reaction |
|---|---|---|
| The gate goes red on `main` | `check_repo.py`, CI, the `main-red` issue | Fixing it outranks feature work; a red trunk stalls every agent. |
| A Garmin feed goes stale | `traen doctor` in every `mirror-sync` run (fails the Job on a CRITICAL finding) | Investigate the athlete's sync before the next slot; a muted alarm is a decision, not a fix. |
| App requests exceed the responsiveness budget | Request telemetry and `scripts/perf/check_request_budget.py`; the [budget](operations.md#app-responsiveness) | Investigate the measured request and its work and query counts before more feature work. |
| A model call's cost (the swim parse, the shoe pick) steps away from its reference | `llm_cost_events` by consumer, provider and model | Explain the step or revert the change that caused it. |
