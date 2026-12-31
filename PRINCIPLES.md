# Architecture and development principles

How traen's code is built, and the questions a feature answers before it is built or reviewed. Each
principle names where its rule is held: a harness check, a module's docstring or `AGENTS.md`. That
place is canonical and wins over this page. Written 2026-12-18 from an outside architecture review
(three reviewers on `f19b0e3`) after its gaps were fixed (decisions D292 to D296).

## The shape

- **One package, one database, one container.** `traen/` serves the dashboard, `/mcp` and the CLI.
  Seven layers import only downward (`layer-order`), so an analytics module cannot start a plan
  write or a model call. Postgres holds every piece of state of record.
- **One container by design.** Some state lives in the process: OAuth authorization codes are spent
  in the process that issued them, the swim parses keep a job registry, the page rebuilder listens
  for data changes, and the training-query snapshot is cached per athlete. So the app runs as exactly
  one instance (`infra/scaleway/app.tf`). Move the OAuth codes to Postgres before a second instance or
  a multi-worker server.

## Principles to keep

1. **Tenancy is entered, never written.** The athlete's scope is entered once, before any session
   opens, and row-level security scopes every query. A missing scope errors; it never reads another
   athlete (`AGENTS.md`, Core rules).
2. **The harness is the architecture document.** A rule worth keeping earns a check with one
   failing plant and one passing near-miss, and its known blind spots are written in its docstring
   (`scripts/harness/`).
3. **One home per quantity.** Thresholds (`threshold-pipeline`), the ISO week (`iso-week-home`), the
   athlete's day (`traen.timezone`), the sport vocabulary and completion (`traen.plan.completion`)
   each have one home. Re-deriving one is a defect.
4. **Every plan write is one guarded transaction.** Parse, validate fail-closed, then one
   transaction takes the locks and re-checks the brief token, each base revision and the past/done
   guard before it writes (`traen.coach.write`). A lock wait ends as a coded `BUSY` or a 503, never
   a hang. The athlete's own write of a goal rests on the goal as their screen showed it, where a
   coach's rests on the brief (`traen.coach.items.goal_edit`).
5. **The MCP surface is derived from the callable, and it is a budget.** The docstring is the
   definition, one `extra="forbid"` model validates it, and the published set has its caps
   (`mcp-tool-budget`, `.claude/rules/athlete-claude.md`).
6. **Fail closed on data, fail open on telemetry.** Model calls are detached, queued, accounted jobs
   (`detached-model-calls`, `llm-accounting-chokepoint`). The call record keeps a refusal's code
   only, and logs carry ids, exception types and SQLSTATEs, never athlete text or a login
   (`log-no-athlete-text`, `no-db-exception-text`).
7. **Every cache states its validity model.** There are four: the request memo (one computation),
   the page cache (a data version, stale-safe by default: `page-cache-reads`), the query snapshot
   (one committed instant), and the dashboard's read generations (a late answer never overwrites a
   newer one).
8. **Cooperation by injection, not by import.** The session write receives its readers (anchors,
   executed, brief check) from the adapter, and they are required, not optional
   (`commitment-authorship`).
9. **Source identity survives every rebuild.** Device recordings and self-reports share one raw
   table and one replayable transform. What the athlete provides attaches to the raw row or a
   natural key, and removal detaches or supersedes (`AGENTS.md`, Product invariants).
10. **Authored, derived and predicted values update differently.** Re-derivation refreshes a future
    session without a new revision or a push. A past or done session keeps its values, and an undo
    is a new write.
11. **Time is a domain input.** Instants are stored in UTC (`UTCDateTime`), a training day is the
    athlete's calendar day (`athlete-calendar`), the plan groups by ISO week, and a historical
    calculation sees only its evidence horizon (`scoring_horizon`).
12. **Structured data earns its place.** A fixed quantity lives in a structured field, never in prose
    (`STRUCTURE_IN_PROSE`). A typed field names the code that reads it (`typed-field-readers`).
13. **The schema is live.** Stack a new migration, never edit an old one, set `lock_timeout`, and
    drop a column over two releases (D105).

## Principles added on 2026-12-18

14. **Required reads fail closed; enrichments say they failed.** Sort each dependency of an
    operation into one of three kinds. A required read (the past/done guard's) never takes a failure
    for nothing: it refuses, or reads the rows as stored by the same rule. An enrichment returns a visible flag, such as
    `anchor_read_failed`. A diagnostic carries on (`traen.analytics.executed_sessions`, D292).
15. **One transaction, one connection.** A reader called inside a transaction takes the caller's
    session. The domain core opens no engine of its own (`core-purity`). No row or transaction lock
    is held across a Garmin call (`traen.db.locks`).
16. **One written lock order.** Every lock family, its scope and its place in the order is in
    `traen.db.locks`. Heavy reads run before a lock and are re-checked under it, as the item write's
    stamps are. A queued job's claimant owns its row by a claim token that every claim advances, apart from the
    retry counter (`job-claim-writes`, D293).
17. **Each composite read names its consistency.** It is one of three kinds: one committed instant
    (the query snapshot), a projection that may change while it is built (a page), or a comparison
    against a stated baseline (the draft against the write).
18. **Test the meaning where one fact is read twice.** When a fact reaches the write's answer, the
    draft, the brief, the reads, the query snapshot and the pages, one test reads all of them on one
    case, with missing evidence and a day boundary (`tests/traen/app/test_one_meaning_*`).
19. **A new field is a lifecycle change.** A migration and a column are the start. Decide each of
    these: RLS, the read-only fence or grants, page-cache coverage (`UNREAD_TABLES`), revision
    history, retransform and replay, exports and model inputs, what a withdrawal does, and how the
    running image reads the table during a deploy.
20. **One entry per tool.** Every tool enters through `traen.app.tools.entry`: the athlete's scope,
    then its read's memo, then the session. No other module there names those primitives
    (`confined-names`, D294).
21. **Refusals are coded domain errors.** A deliberate refusal is a `traen.refusal.Refused` with a
    stable code. Only `traen.app.refusals` maps a code to an HTTP status. A REST refusal answers
    `{"detail", "code"}`, and the dashboard reads the code, not the words (`refusal-codes`, D295).

## Before you build or review a feature

1. Which authority owns the fact: an athlete statement, a device observation, an authored plan, a
   derived value or a prediction? Its storage, identity and updates follow (9, 10).
2. Where does the athlete's scope begin? At the entry, before any session (1, 20).
3. Which transaction, which locks, in which order? Does any read in it open its own connection?
   What happens on retry, undo and restore (4, 15, 16)?
4. Which day and which evidence may the calculation see (11)?
5. Does it reuse the one home for each quantity (3)?
6. If a dependency fails, does the operation refuse, flag or carry on, and is that right (14)?
7. A new table or column: its lifecycle (13, 19)?
8. A new or changed tool: definition, budget, coded refusals, tier 2 review (5, 21)?
9. Is every reader of the changed meaning tested together (18)?
10. Is the gate green, and does a new rule have its check (2)?
