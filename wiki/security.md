# Security

The enforcement lives in [`scripts/harness/check_repo.py`](../scripts/harness/check_repo.py),
the migrations (the RLS policies) and the Terraform in `infra/scaleway/`; this page is the map
and the accepted risks. The product's boundaries are in [purpose](purpose.md).

## Assets and sensitive data

| Asset | Where | Protection |
|---|---|---|
| Athlete training data, the plan, the athlete's reports, check-ins and comments | Postgres, athlete-scoped | Row-level security keyed on a per-transaction `app.athlete_id` |
| Garmin credentials, tokens and Personal API keys | Postgres (`garmin_credentials`) | Fernet-encrypted with `GARMIN_VAULT_KEY`; RLS-scoped; a key is never returned (D219) |
| Push subscriptions (each device's endpoint and keys) | Postgres (`push_subscriptions`) | RLS-scoped; revoked from the read-only role |
| The athlete's recorded sex (`athletes.sex`, the HR load's weighting) | Postgres `athletes`, beside `name` and `timezone` | **No RLS.** The app reads only the athlete's own row, but any session of the runtime role or of `claude_readonly` can read every athlete's value without a scope. The owner's placement (MCP pivot D2). |
| Session and OAuth secrets, provider keys, database URLs | Scaleway Secret Manager (`/traen`), never committed | An absent key is a boot failure, not a fallback |
| Terraform state | Bucket `traen-tfstate-8bbfed42` | Private, versioned, Object Lock: it can hold the container's secret values, so it is treated as a secret store |
| Model spend | `llm_cost_events` | One row per call and model, labelled by consumer, provider, model and athlete |
| Fenced data: the stored pages' content (`page_cache.payload`, a copy of what each page shows) and every table in `FENCED_TABLES`: the item store, `plan_items` and `plan_item_revisions` (what the planning AI keeps above a session; migration `9d27b4e0a6c1`) | Postgres, athlete-scoped | RLS forced. **Fenced from the read-only role** (principle 7): `page_cache` answers it by its other columns only (`SELECT count(*)` and the listed columns work, `payload` and `SELECT *` are refused with 42501), and a fenced table not at all (42501); every view that reads a fenced or column-fenced table must be on `COUNT_VIEWS`. The operator's read of the store is three views on it: the two counts views, `plan_item_counts` (`kind_group`, `is_open`, `overdue_weeks`, `items`, `content_bytes`) and `plan_item_revision_counts` (`kind_group`, `revisions`, `content_bytes`): owner semantics with `security_barrier`, aggregate-only, no athlete column, no id, no status (statuses have no allow-list yet), no single item's date, no text; and the week-roles view `plan_week_roles` (`week_key`, `role`; migration `c5a19e7f3b20`), one row per week item with status `set`, its `role` folded through the week roles' allow-list (step, hold, unload, taper, off; anything else, text included, reads NULL), built the same way; each pinned by its columns, its definition and its barrier (principle 7). `kind_group` names rule, gate, hypothesis, week, goal, phase and note and reads `other` for every other kind; episode, fact and review are health information in themselves, so they stay in `other`, whose open state and overdue bucket are NULL. The overdue bucket (`not_due`, `0_to_2`, `over_2` weeks past the due date) counts UTC's day, whatever TimeZone the reading session sets. **What the operator can learn, exactly:** for each athlete in turn (the role sets the athlete, as for every read today), the number, sizes and open-or-overdue state of items per kind group, and for the health-bearing kinds together only a count and a size; each set week's role by its ISO week; by reading the view day after day, the day an item of a named kind crosses a bucket edge, and so its due date to the day once it does; from the catalogue and from a query plan, row totals; from the data-version notification and the call record, when an athlete wrote; and the stored pages' other columns. No text from these reads. One route can carry some, accepted (decision triggers): a plan write's reason, which the writer is told to keep to ids. Per-kind counts of the folded kinds come from code inside the app, to the athlete's own Claude or his own command-line read, never to the read-only role. Outside the fence: the owner role, backups and restore copies, Scaleway's administrators, and the database's logs (below). A restore is fenced again only by running `bootstrap_db.py grants` from the current `main`. No model job's code reaches the store, by import or by SQL (`store-not-in-model-jobs`), nor a stored page, whose payload copies its text (`page-cache-not-in-model-jobs`); its one write path, with its checks and its undo, is `traen/coach/items/`, scoped by row-level security, so a ref to another athlete's item reads as unknown. The ways in and out are the athlete's own: `/mcp`'s tools (`put_plan_items` and `plan_revert` in; `plan_brief`, `plan_items` and `plan_history` out; of an illness episode only its id and counted days, never its text, in `wellness`, `week_review` and `query_training_data`, D221) and the stored pages. Beside them, outside the fence: an item id, never text, in a session revision's `reason_links`, and an item write's push and log row, whose body is the fixed "Plan updated" |
| Earlier check-in answers and the tool-call record (plan-store package 1) | Postgres (`answer_history`, `tool_calls`), athlete-scoped | RLS forced; readable by the read-only role, as `answers` is; append-only for the app role (principle 8). A call row holds the tool (a name from traen's own registry), time, duration, outcome, on a refusal which one by its code (`refusal_code`, never its message, which may quote the caller; what it may hold is `traen/db/tool_call_models.py`, which code a call gets `calls.refusal_code_of`), caller (`mcp` or `cli`), on `/mcp` the token's client reference (a hash of the client id, never the id) and a client family mapped from the User-Agent through a closed list: never an argument, a result, a text or a raw client string, and the User-Agent is neither stored nor logged. The call recorder (`traen/app/mcp/calls.py`) writes one row per call of a known tool, failing open (a failed insert logs its type and SQLSTATE only); a name traen does not have records nothing. Call rows are kept with no retention limit, and their times show when an athlete's assistant called traen. A changed check-in answer writes `answer_history` (the value it replaced), in the transaction that overwrites it |
| Heart-rate findings (WP47) | Postgres (`findings`), athlete-scoped | RLS forced. Computed inside the app; nothing of them leaves it, and no model reads them (the evaluation job was dropped with the corrections, D197; migration `8f11c162d9eb` dropped their `corrections` table) |
| The browser's own storage (`localStorage`) | The athlete's browser | Per-viewer conveniences only: the Stats layout, an unsent suggestion draft, and the Plan tab's flag kept with a digest of the account's email (never the email; removed on sign-out). No plan text, token or email. |

Athlete data is **never** committed to git; git holds code only.

## Trust boundaries

- **Browser → app.** Google OAuth 2.1 login, a signed session cookie, one origin. Closed circle:
  an unknown email is refused; users are provisioned with `traen users add`.
- **The athlete's own Claude → `/mcp`** (`traen/app/mcp/`): an internet-facing write surface.
  OAuth 2.1 with the app as its own authorization server; registration only for Claude's
  callback (`https://claude.ai/api/mcp/auth_callback`) and loopback addresses, so no other site
  can receive a code; PKCE S256; a consent page that cannot be framed (`frame-ancestors 'none'`),
  carries a CSRF token and escapes what it shows; tokens bound to the `/mcp` resource and to
  their client, signed with a key derived from `SESSION_SECRET` (rotating it ends every
  connection). The closed circle is checked at consent, at every token issue and on every
  request, so a deprovisioned user is cut off at once. Each call runs as the token's subject
  under RLS, as the `mcp` caller, with full authority but not past validation, the past/done
  guard or a stale revision. `sync_now` is the one call that leaves traen, for the athlete's own
  Garmin account. A database error reaches the caller only as its type and SQLSTATE. Text the
  athlete's Claude writes as a plan reason is shown on the session page in that athlete's own
  browser, as escaped text only, never markup. The query tool (`query_training_data`, D206) runs
  model-written SQL only over a SQLite copy of the caller's own rows, in a child process with no
  secret in its environment, killed at its time limit; the app log keeps its codes, never its text
  (`traen/analytics/training_query/`).
- **App → Postgres.** The runtime role `traen_app` is a non-superuser with `NOBYPASSRLS`; a
  superuser bypasses RLS even under `FORCE ROW LEVEL SECURITY`, so CI creates a non-superuser
  role to prove tenant isolation. `traen_owner` owns the schema and is used by migrations only.
  Every client requires TLS with SCRAM channel binding (`sslmode=require&channel_binding=require`
  in every URL Terraform composes); the public endpoint stays open to all addresses, because the
  Jobs have no fixed egress IP (accepted). The app container can also reach a private endpoint,
  inside the project's own VPC only (operations.md, "Data").
- **App → Garmin.** Operator-mediated credential sharing (an accepted non-goal). Token refresh
  runs through the Cloudflare freshener Worker, authenticated with `FRESHENER_KEY`. The official
  route (D219): the athlete's own Personal API key, pasted on Profile, exchanged at Garmin for a
  24-hour token on each pull; Garmin's terms keep a key to its owner's own use.
- **App → model provider.** Only through `traen/llm/drivers/*`; Responses calls pin `store=False`.
  Both model calls go to Anthropic. The swim parse sends the athlete's typed text and their CSS
  there (D199); until 2026-11-29 it went to Meta under the contributor tier, whose terms let Meta
  use it. No model ref names Meta now, so the meta-relay Worker carries nothing; its gate key
  (`META_RELAY_KEY`) still reaches the app until the Worker is removed (`WORKLOG.md`).
- **The shoe pick → Anthropic** (WP45, D108; `traen/llm/shoe_pick.py`). Each call sends one planned run:
  its title, workout type, effective intensity, purpose, description, a summary of its structure and
  targets, its duration and distance, with the table of kinds of run. Nothing about the athlete's
  shoes: no id, name, type, distance or limit. A title or description can carry the athlete's own
  words (a place, a race, "knee sore"), which is why the owner chose the provider: Anthropic does not
  use API inputs for training without permission. Retention is stated two ways (E-A50, its
  disagreement open): the platform page says content is not retained by default, the privacy article
  that inputs and outputs are deleted within 30 days, up to 2 years if flagged; traen reads it as up to
  30 days. The key is `ANTHROPIC_API_KEY`, which the app container already receives. WP46 changed the
  model's setting (adaptive thinking at `high`, E-A77) and added counts code takes from the same structure;
  what is sent is unchanged: no new field, and still nothing about the shoes. The thinking is not
  displayed, read or stored.
- **Scaleway IAM** is least-privilege per role and scoped to project `traen`: `traen-deployer`
  (CI), `traen-operator` (the owner's local key) and `traen-observer` (agents' read-only key); none
  holds an organisation-level permission, and every API key expires within a year.
- **GitHub Actions → Scaleway.** A deployer key builds and pushes the image, runs the `migrate`
  Job fail-closed, then rolls the container and the Job. Infrastructure changes go through
  `infra.yml`: `apply` on `main` (the key sits in the `production` environment, which only `main`
  may use, so no branch's workflow reads it), and a plan guard that fails any plan deleting or
  replacing a stateful resource (`scripts/infra/plan_guard.py`, whose docstring names them).
- **GitHub Actions → production, read-only (`tool-text.yml`, WORKLOG D204).** Two jobs on `main`
  only, through the `production` environment's key: the weekly call report reads `tool_calls` as
  `claude_readonly` (`scripts/perf/tool_call_census.py --from-secret`, through `scripts/census_db.py`)
  and prints counts only, never a call's time, an id or an email, since a public repository's job
  summary is public; the text quiz reads the app's `ANTHROPIC_API_KEY` from Secret Manager and sends
  the model repository text only (`scripts/eval/tool_text_quiz.py`). Neither prints a secret; the
  data quiz, which reads athlete data, never runs here (`scripts/eval/README.md`).
- **An agent → production.** Reads only, from a local session, as `claude_readonly`: SELECT-only,
  `NOBYPASSRLS`, with every table that holds a secret, every fenced table and the stored pages'
  content revoked ([`traen/db/readonly_grants.py`](../traen/db/readonly_grants.py); principle 7).
  A stored page is read back by building it read-only with the deployed code, never from the cache.
  Cloud sessions read no production data ([cloud sessions](cloud-sessions.md)). A PreToolUse hook
  (`scripts/infra_guard.py`, on Bash and PowerShell) refuses irreversible infrastructure commands
  (database, backup, snapshot, bucket, registry and secret deletes; `terraform destroy`, through
  `infra/scaleway/tf.sh` too), because the shared settings run sessions in `bypassPermissions` mode.
  - **The credential** is the Secret Manager secret `/traen/CLAUDE_READONLY_URL`, fetched per run
    with the operator's Scaleway key and never printed or written to disk.
    `scripts/prod/traen_prod.py --subject <email> -- <traen command>` runs one CLI command against
    production for one athlete this way (read-only unless `--write`, which the operator alone
    uses; `tool` is refused with it, since a plan read on the app's role would print fenced item
    text). A census connects through `scripts/census_db.py` (`TRAEN_CENSUS_DSN`).
  - **What the read-only role cannot run** (plan-store package 5): a read that touches the fenced
    item store. The Profile build (declared facts, episodes), the training forecast and Stats for
    an athlete with a commitment (the fact windows that close a sport) all do, and on the read-only
    role they fail on the grant. They are never built on the app role from a shell, since that
    prints fenced text: they are read back through the counts views and the deployed build's own
    tests. The illness readers (D221: `wellness`, `week_review`, `session_context`, the query
    snapshot, the dashboard's wellness reads) check the grant first and, without it, leave illness
    out and say so, so they run on the read-only role.
  - **Tenancy stays implicit.** `users` and `athletes` answer unscoped; every athlete-owned table
    answers only once the session names an athlete (`set_config('app.athlete_id', …)`), as the
    app does. A question across athletes loops over them. Exceptions print as principle 6 says.
  - **Where the data goes.** Everything a session reads lands in its transcript. Replaying an
    athlete's text through the live model sends it to Anthropic, as production already does with
    the same text.
  - **The owner's numbers to his outside advisors** (his word of 12-02, D208). `traen db
    export-snapshot` writes one athlete's `query_training_data` snapshot (numbers, no notes or
    comments, titles cut short, no illness: it never reads the item store) to a folder outside git; copied into the advisors' clone, it goes to
    OpenAI and Google when Astra and Neon read it, under the owner's own accounts and their terms.
    The owner's data only: another athlete's goes to them only on that athlete's own word.

## Security principles

1. **Safety lives in the core, never in a prompt.** Validation fail-closed, `STRUCTURE_IN_PROSE`,
   the past/done guard: all server-side. A prompt is never trusted to protect data, and the
   athlete's Claude carries no traen doctrine at all.
2. **Tenancy is implicit and database-enforced.** Never hand-write `WHERE athlete_id`; a
   forgotten filter must be impossible, not merely unlikely.
3. **Fail closed.** An unconfigured integration refuses rather than degrades; an absent provider
   key fails boot; a failed migration fails the deploy before anything rolls.
4. **Never delete athlete-provided data** (`AGENTS.md`, "Core rules"). The one scoped exception
   is WORKLOG D4: a dormant table is dropped only after a verified export and the owner's
   sign-off, table by table.
5. **Untrusted text never picks a file by itself.** A request path, a route or query parameter, a
   body's text and a tool argument reach the filesystem only through
   `traen.app.paths.contained_path`, which refuses an absolute path or a `..` segment before the
   filesystem is asked, and anything that resolves outside its root, symlinks included
   (`contained-paths`). The SPA's catch-all serves a file of the build or the shell, nothing else;
   it once joined the request path onto `web/dist` and read any file before login (fixed
   2026-10-03).
6. **Never print a database exception's text.** It can quote the connection string. Logs,
   tool errors and census scripts print the exception type and SQLSTATE only.
7. **What the operator must not read is fenced from the read-only role, and the fence is checked,
   not assumed.** One module names the fence and states how it is applied and checked:
   `traen/db/readonly_grants.py`, whose docstring is canonical. It names the secret tables, the
   fenced tables (athlete text; each model marked `__fenced__ = True`, held equal by
   `fenced-tables`) and the column-fenced tables; `traen coach upgrade` re-applies it after every
   migration in one transaction, and its fail-closed checks roll it back on any exposure.
   `traen doctor` runs the same checks read-only every 8 hours, `bootstrap_db.py grants` ends with
   them, and the restore drill compares them on its copy. The page-cache trigger function's
   EXECUTE is revoked from PUBLIC, so no role can attach it to a table of its own and make the
   owner bump another athlete's data version. What stays open: any role may still `pg_notify` on
   the `athlete_data_version` channel itself, which costs a queued rebuild of pages that are still
   current and reveals nothing (issue 829). Rules for every migration: it names no role and grants
   nothing to PUBLIC but on a routine (`migration-role-names`); it creates no `SECURITY DEFINER`
   routine but the trigger function, which revokes PUBLIC if created anew
   (`migration-no-definer`); and, as a review rule no check can judge, fenced text never
   becomes a column of a table the role can read (it is readable at once). **Never run a
   pre-fence image's `coach upgrade` or an older checkout's `bootstrap_db.py grants` against this
   database, and restore with the current `main` only**: the old block re-grants every table,
   silently.
8. **Append-only tables are append-only by privilege.** The app role `traen_app` holds no UPDATE,
   DELETE or TRUNCATE on `APPEND_ONLY_TABLES` (`answer_history`, `tool_calls`, `plan_item_revisions`) and no DELETE on
   `athletes`; the step that takes them away runs after every migration and in the restore
   runbook, and checks the result (column-level UPDATE included). It guards against a bug in the
   app, not against whoever holds the owner's address: the owner keeps every right, and a cascade
   runs with the owner's rights.

**Outside the fence**, accepted: the owner role (`traen_owner`), backups and restore copies, the
Scaleway organisation's administrators (decision triggers); row counts and sizes (the catalogue, a
query plan's "Rows Removed", relation sizes); when an athlete wrote (the `athlete_data_version`
notification any role may listen to, and the tool-call times); and **the database's logs**, which
keep no statement by its duration (slow-query logging is off, `log_min_duration_statement = -1`,
WORKLOG D133) but do quote a failed jsonb insert's text in their error context. So the plan writes
refuse, before any SQL, what jsonb would not take: a NUL, a lone surrogate and, in a session, a
number that is not finite, judged again after validation and derivation
(`traen/schemas/storable.py`, `traen/schemas/yaml_keys.py`, `coach/write/txn.py`,
`coach/write/validate.py`). Every tool's string arguments are held to `storable` at the boundary
(`app/mcp/toolspec.py`), and so is every dashboard REST write body (`StorableBody`, a 422), and no
engine serializes NaN or infinity (`db/session.py`).

**The app's log** takes no text from the MCP SDK: a malformed message made it log a call's arguments,
the brief token included, so each of its records keeps level, logger and exception type alone
(`traen/app/mcp/sdk_logging.py`).

## Decision triggers

Accepted risks are decisions, each with the condition that reopens it. Until the trigger fires,
re-litigating the risk is scope creep; when it fires, the revisit is mandatory.

| Accepted risk | Reopens when |
|---|---|
| Garmin credential sharing (operator-held, Fernet-encrypted) | The circle grows beyond a handful of personally trusted people. |
| No vulnerability-reporting process | Any user outside the operator's immediate trust, or any surface exposed beyond the circle. |
| The process-zone fallback (`Europe/Copenhagen`) for an athlete with no stored timezone | The first non-CET athlete: their zone must be set at onboarding (`traen athlete set-timezone`); a missed one is a correctness risk, not a convenience. |
| The shared Scaleway organisation: its Owner and Administrators reach project `traen`, and so can read athlete data | traen's organisation gains a member outside the owner's trust. |
| An item's words can leave the fence in a session write's reason: the writer sits beside the items, and that reason is stored in `plan_revisions`, which the read-only role reads, and is the push's and `notification_log`'s body, so also the lock screen's. Accepted 2026-11-22 with no change to the push: the reason's description says to cite ids and never quote an item. | A reason is found quoting an item, a second athlete's health items sit in the store, or the read-only role gains a reader outside the owner's trust. |
| No coach role or approval workflow | Someone actually coaches another athlete. |
| No safety or referral text in the product (WORKLOG D3) | The circle grows, or the owner reverses the choice. |
| The database's public endpoint (no fixed egress for the Jobs) | Scaleway Jobs can join a Private Network. |

**Review hook:** a change touching auth, RLS, credentials, secrets handling or a new inbound
channel (a new way athlete- or third-party-written text reaches traen or a model) gets a security
review; the injection posture is something every new channel must re-earn.

## Open residuals

- None open. The git-history scrub (#142 in the private archive, `README.md`) was settled by the
  move of 2026-11-28: this repository began from a cleaned tree, and the history stays private.
