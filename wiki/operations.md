# Operations

How traen is run: deploy, runtime, scheduled work, the uptime alert, data, secrets, cost, the
response-time budget and the incident lessons worth keeping. "Low operations" is a product
principle: managed services, one container, one scheduled sync, no babysitting. Production runs
on **Scaleway**, project `traen` in `fr-par`, since the 2026-10-04/06 cutover; everything is Terraform in
[`infra/scaleway/`](../infra/scaleway/), whose README holds the resource map, the bootstrap
state outside Terraform (the IAM applications, the state bucket) and how to run Terraform. Fly.io
and Neon are closed (2026-11-01) and their code is gone from the repository.

## Deploy and rollback

- **A green push to `main` deploys itself.** `checks.yml` runs the harness (ruff and the guards
  only when the push's tree was already tested green on its PR, [testing](testing.md)); on green, and
  only when a **deploy-relevant path** changed since the commit production runs (the one rolled
  last; so a push that replaced a pending run, or followed a failed deploy, ships what was skipped;
  `scripts/ci/last_deployed_sha.sh`, falling back to the push's own diff), the `deploy to
  scaleway` job runs (one at a time, concurrency group `scaleway-deploy`). The path filter is held
  in lockstep with the `Dockerfile` `COPY` lines (`deploy-filter-lockstep`), so runtime content can
  never merge green and silently not ship. A manual dispatch of `checks` deploys `main`'s head the
  same way, and rolls nothing if `main` has moved on by the time its deploy starts
  (`scripts/ci/deploy_current.sh`). A failed deploy opens one `deploy-red` issue, which only a
  deploy that rolled closes ([testing](testing.md)).
- **The steps.** The job builds the image once, tagged with the commit SHA, and pushes it to the
  Scaleway registry (`checks.yml`); then `scripts/infra/deploy_scaleway.py` points the
  **`migrate` Job** at it and runs it
  (`traen db wait-idle --max-minutes 50 && traen coach upgrade`: wait until no CLI sync is in
  flight, then Alembic to head with the RLS policies, then the runtime role's RLS check, then the
  role privileges in two transactions, both always attempted: the read-only role's fence, then the
  app role's append-only tables, each where its role exists and each ending in its own checks
  ([security](security.md), principles 7 and 8); it seeds no athlete); point the scheduled Job
  (`mirror-sync`) at the image; roll the container and wait until it is ready on that image;
  smoke-test `GET https://traen.org/health`, which must answer `ok` from the image's own commit
  (`deploy_scaleway.py`). Any migrate outcome but success stops the deploy with
  nothing rolled (a run that never started is retried once: the migration is idempotent).
- **Reading a deploy back.** `curl -s https://traen.org/health` answers
  `{"status": "ok", "commit": "<sha>"}`: the commit production runs, and that its connection pool
  reaches the database (`traen/app/health.py`). Scaleway's side of the same: the container's image
  tag (the commit SHA, `checks.yml`) with the container `ready`.
- **Rollback** is redeploying the previous image (re-run that commit's push run, which always
  rolls, or revert the commit and let CI redeploy; a dispatch deploys only `main`'s head). A
  re-run holds only until the next push to `main`, which deploys `main` again: the deploy base
  is the commit whose roll completed last, so only a revert keeps the bad commit out. Schema goes forward only: a bad migration is fixed by **stacking a
  new one**, never by editing or downgrading; production has already run everything on `main`.
  **Never redeploy an image from before the fence** (the grant step of plan-store package 2):
  its `coach upgrade` re-grants the read-only role every table and every column, silently, and
  its doctor has no privilege check to notice.
- **A column or table the running image still names leaves in two releases.** The deploy migrates
  before it rolls the container, so the old image runs against the new schema for about 45 to 50
  seconds. First ship the code that stops naming it (the ORM's `exclude_properties` keeps
  `alembic check` clean), then, in a later release, the drop (#768, then #767; WORKLOG D105).
- **Infrastructure changes go through CI** (`infra.yml`): `apply` on `main` in its own
  concurrency group, behind a plan guard (`scripts/infra/plan_guard.py`) that fails a plan
  deleting or replacing a stateful resource, and a nightly `plan -detailed-exitcode` that opens or
  updates one issue on drift, or when the plan cannot run. A PR does not plan, since the deployer
  key is `main`'s alone ("Secrets and keys"); the merge gate's `terraform-valid` check formats,
  validates and tests it (`infra/scaleway/tests/`, on a mock provider), and the guarded apply on
  `main` is the hard stop (it plans, refuses, applies nothing and shows a red run).
  Terraform owns every resource's existence and settings, the secrets' existence and the alerts;
  the deploy job owns image tags; the owner owns secret values and IAM (bootstrap state, never
  managed from CI).
- **Infrastructure a release needs lands first, in a PR of its own.** One merge's apply and its
  deploy start together and run in no set order, so the deploy can roll an image that reads a
  secret, a variable or a Job the apply has not made yet (and both update the container). Merge
  the `infra/scaleway/` change, wait for its `infra` run to go green, then merge the code.
- **Needs the owner's explicit go at the time**: a DNS change, a production secret change, and
  every decommission step. Never run `terraform destroy` against production.
- **Not Scaleway Serverless SQL Database**: it cannot create roles, keeps settings only per
  transaction and does not guarantee advisory locks.

## Runtime

| Resource | Settings |
|---|---|
| Container `traen-app` (`traen serve`) | 1000 mvCPU, 1024 MB, **one instance** (`min_scale = max_scale = 1`), timeout 3600 s, port 8080, HTTPS only; startup and liveness probes on `GET /me` (DB-free); joins the `traen-app` Private Network, its path to the database's private endpoint (internet traffic keeps its public path); plain environment `AUTH_MODE=oauth`, `TZ=Europe/Copenhagen`, `APP_BASE_URL`, `META_BASE_URL` (the meta-relay Worker); secrets from Secret Manager |
| Address | `https://traen.org`: at Cloudflare a DNS-only CNAME at the apex to the container's hostname, a Let's Encrypt certificate on the binding. `app.traen.org`, the old address, is gone: the owner deleted its DNS record at Cloudflare (WORKLOG D106; read on 2026-11-16: no such domain) |
| Database | Scaleway Managed PostgreSQL 17 (below) |
| Jobs | `mirror-sync`, `evening-push` and `migrate` (below) |
| Secrets | Scaleway Secret Manager, path `/traen` (below) |
| Logs, metrics, alerts | Scaleway Cockpit: stdout lands in Loki. Preconfigured alerts to the owner's email for PostgreSQL (high CPU, high storage, too many connections) and the Serverless Jobs (a failed run, high CPU, high memory). Scaleway offers no container alert: a check from outside asks whether the app answers ("The uptime alert"), and container errors are read from the logs (a read-only Loki sweep; a custom log alert rule is a possible follow-up) |

- **The request path**: browser → Cloudflare DNS → Scaleway edge (TLS) → container → Postgres as
  `traen_app`, through the endpoint `app_database_endpoint` names ("Data").
- **One instance.** The MCP sign-in needs it: an OAuth code is spent once in the process that
  issued it (`traen/app/mcp/oauth.py`), so a second instance could redeem one twice. The swim-parse
  jobs are safe across instances (exactly-once claims; either side's sweeper adopts what the other
  drops), at the price of a rare duplicate parse. The DB-free `/me` probe cannot see a dead connection
  pool; `/health` can, and stays off the probes (`traen/app/health.py` says why).
- **Observability** is request telemetry plus Cockpit. One structlog line per request (route
  template, status, duration), 5xx at ERROR, and an `x-request-id` on every response bound into
  every downstream log line, so a screenshot of a failure is enough to find the whole story. Pure
  ASGI middleware, deliberately not `BaseHTTPMiddleware`. Read the logs with
  `python scripts/ops/scw_logs.py --container --since 2h` (a Job's runs: `--job mirror-sync`);
  raw lines carry client IPs and request paths, so keep only what `sanitize_capture.py` keeps.
- **Boot is fail-closed**: the preflight demands a key for every provider a configured model ref
  names (`traen/app/server.py`: the swim parse's two refs and the shoe pick's, so
  `ANTHROPIC_API_KEY` alone by default); an unset key is a boot failure, not a fallback.

## Scheduled work

| Job | Cron | Runs | Timeout | Retries |
|---|---|---|---|---|
| `mirror-sync` | `20 */8 * * *` UTC | `sh /app/cron/run.sh sync`: `traen sync --all`, then `traen doctor --all` | 7 h 30 min | 0 |
| `evening-push` | `0 20 * * *` Europe/Copenhagen | `sh /app/cron/run.sh evening`: `traen notify remind --all` | 10 min | 0 |
| `migrate` | none (CI starts it) | `traen db wait-idle --max-minutes 50 && traen coach upgrade` | 1 h | 0 |

- The Jobs use the app's image, 1000 mvCPU, 1024 MB and 2000 MiB local storage, and take their
  own secrets as Secret Manager references ("Secrets and keys"). Each Job's timeout sits above
  its slot's worst case in `cron/run.sh` (every `timeout` and its kill grace summed), so
  `run.sh`'s own kill lands first; `job-schedule-lockstep` recomputes that and keeps each sync
  20 minutes clear of the freshener.
- **Retries are 0**: a retry repeats a deterministic failure (a doctor CRITICAL) in full, and the
  next fire, eight hours on, pulls whatever a failed one missed. A failed run raises the
  failed-run alert.
- **The evening push** (WORKLOG D216) runs on Copenhagen's wall clock, which the platform's cron
  keeps across daylight saving, so it fires at 20:00 there all year (19:00 UTC in winter, 18:00 in
  summer). It pushes once to each athlete whose check-in on Today is still unanswered
  (`traen/notifications/evening.py`), at most once an evening, and fails the slot only when push is
  not configured or an athlete's read raised; a device that refused a push shows on the profile
  card. `traen notify remind --athlete <subject> --dry-run` counts without sending.
- **The doctor fails the slot on CRITICAL findings, and on a check it could not run.** An athlete
  whose check raises is named by the error's type ("the check raised …"), the others are still
  checked, and the slot fails (exit 2; `traen/commands/doctor.py`). An athlete whose feed is expected to
  be silent (they no longer wear the watch) is muted with `traen users pause` (WORKLOG D7); the
  doctor names them "(feed alarm muted — not failing)". Its `privileges:` block runs the grant
  step's checks read-only, once per run and never muted: a `PRIVILEGE_EXPOSED` line (a grant made
  between deploys, by the console or by hand) fails the slot until `traen coach upgrade` runs
  again (the `migrate` Job by hand, or the next deploy).
- **The Garmin freshener** (a Cloudflare Worker, `infra/garmin-token-freshener/`) grants fresh
  tokens at `0 */8 * * *` UTC through `https://traen.org/internal/garmin/*`, authenticated with
  `FRESHENER_KEY`; only that egress can refresh a Garmin token. No CI deploys it: a change there
  is live once the owner runs `wrangler deploy` in that folder.
- A one-off operator command runs as a contextual run of a Job, with its own startup command,
  on the Job whose secrets cover it: `migrate` for `traen notify test <subject>` and
  `traen users add`, `mirror-sync` for a one-off sync (`traen sync --athlete <subject>`).

## Failure behaviour

- **A deploy during a request**: the new revision serves new requests within seconds; the old
  instance receives SIGTERM and uvicorn finishes the open requests (a trial drained a 524 s stream
  with no forced kill). A running Job keeps the image it started with, and `wait-idle` keeps a
  schema change from landing under a running sync.
- **A failed migration**: the deploy stops before any roll; the container and the Job keep the
  previous image.
- **A Job that fails to start** (`technical_error`): the failed-run alert fires; the next fire
  runs eight hours later, or start the Job by hand.
- **Overlapping fires**: Scaleway does not document skip-if-running. The advisory locks
  (`traen/db/locks.py`) keep a second fire harmless.
- **Region outage**: out of scope; the data lives in one region.

## The uptime alert

- **What asks.** `.github/workflows/uptime.yml`, on GitHub's runners, every 10 minutes and on a
  dispatch: `GET https://traen.org/health`, 200 only when the app's own pool runs a query within
  seconds, 503 otherwise, with no reason given (`traen/app/health.py`). A run tries for about 3
  minutes before it calls the app down (`scripts/ci/uptime_check.sh`), so a roll or a restart does
  not alarm.
- **How it reaches the owner.** One open `app-down` issue: the first run that finds the app down
  opens it with an @-mention of his GitHub login, and GitHub emails him for it (his notification
  settings must email @-mentions); while the app stays down, each run rewrites only the issue's
  last line, which emails no one; the first run that answers ok closes it with a comment, the
  "up again" email. The run stays green while the app is down; a red run means the alarm could not
  read or write the issue.
- **Reading it back.** The open `app-down` issue and its last line; the runs (`gh run list
  --workflow uptime.yml`); `curl -s https://traen.org/health`. Then the container's logs
  (`python scripts/ops/scw_logs.py --container --since 2h`): `health.unavailable` names the
  failure's type and SQLSTATE, `request.server_error` the 503s.
- **For planned downtime**, `gh workflow disable uptime.yml`, and `enable` after.
- **Its limits** (the workflow's header): GitHub runs a schedule late or drops it when Actions is
  busy, disables a public repository's schedules after 60 days without activity, and the check
  stops, silently, whenever Actions stops.

## Data

- **One Scaleway Managed PostgreSQL 17 instance** (DB-DEV-S on `sbs_5k`), encryption at rest,
  `prevent_destroy`. Database `traen`, three login roles: `traen_owner` (owns the schema;
  migrations only), `traen_app` (`NOBYPASSRLS`; the runtime role; no UPDATE or DELETE on the
  append-only tables, no DELETE on `athletes`) and `claude_readonly` (SELECT only, for agents'
  local reads; `scripts/prod_readonly_role.sql`).
- **What `claude_readonly` cannot read**: the secret tables, every fenced table, and the stored
  pages' content (`page_cache.payload`; its other columns and `count(*)` answer). A page's
  read-back builds it read-only with the deployed code instead, never from the cache (as on
  2026-11-19). No command run on that role (`traen tool`, `traen doctor`, `traen_prod.py` without
  `--write`) reads `payload`, `BUILD_COMMIT` set or not: only the web app's `serve_page` does
  (`test_readonly_grants`). The role's fence is
  `traen/db/readonly_grants.py` ([security](security.md), principle 7).
- **Two endpoints, one server; every URL requires TLS with channel binding on both.** The
  **public** endpoint is Scaleway's load balancer, open to all addresses: the Jobs and every
  operator tool use it, since Serverless Jobs have no fixed egress IP and cannot join a Private
  Network. The **private** endpoint sits on the `traen-db` Private Network and only the app
  container reaches it, from its own `traen-app` network in the same VPC
  (`infra/scaleway/network.tf` says why two networks). A query executes in about 0.1 ms but costs
  the app 5–6 ms, and most of that is the one-vCPU container's own CPU, not the round trip (the
  2026-11-05 profile and WP20, WORKLOG D49). A larger container is the open lever; it waits for the
  owner.
- **Which endpoint the app uses** is the Terraform switch `app_database_endpoint`: the
  container's `APP_DATABASE_URL` names that endpoint and its `DB_PROBE_URL` the other. Once per
  boot the app times both and logs a `db_probe` line for each: `role` (serving or probe),
  `network` (private or public), `ok`, `attempts`, `connect_ms`, `median_ms` and `max_ms` of 20
  `select 1`, `tls`, or the error's type and SQLSTATE (`traen/app/db_probe.py`). Read them with
  `python scripts/ops/scw_logs.py --container --since 1h` and look for `db_probe`.
- **The app uses the private endpoint** (the switch's default is `private`). The way back is one
  line: set the default to `public`, and the next apply puts `APP_DATABASE_URL` back on the public
  endpoint. Leaving the network too needs a `removed` block that forgets
  `PRIVATE_APP_DATABASE_URL`'s secret and version first (secrets are never deleted; the plan
  guard refuses it). A fresh instance retries its first connection for up to three minutes,
  inside the 300 s startup probe, because Scaleway documents that a new fr-par container may not
  reach a Private Network resource at once; a boot that never connects still refuses to serve.
- **Backups every 6 hours, kept 14 days.** Scaleway keeps them as volume snapshots of the whole
  instance (`traen-db_autobackup`, 56 at a time), not as logical backups: the instance's backup
  list held none (read through the API on 2026-11-19). **A monthly restore drill**
  (`.github/workflows/restore-drill.yml`, `scripts/infra/restore_drill.py`) takes a logical backup
  of its own, restores it into a `restore_drill` database, compares row counts with the live
  database through a rolled-back `NO FORCE` transaction, runs the grant step's checks read-only on
  both (what privileges the backup carried in: the copy fails when it exposes a fenced object or
  differs from the live database; the drill grants nothing to the two roles on its copy), reports,
  and removes the drill database.
  So the drill proves that a logical backup restores. **A snapshot drill**, on demand only
  (`.github/workflows/snapshot-drill.yml`, `scripts/infra/snapshot_drill.py`), proves the path a real
  loss takes: it restores the newest scheduled snapshot as a new instance, fences that copy's endpoint
  to the runner, compares its shape and counts with the live database, and deletes the copy. Its one
  run (2026-11-29, the owner's yes) was green: a 0.9-hour-old snapshot was readable as a copy 4.1
  minutes after the restore began, with all 45 tables, the same RLS flags, policies, Alembic head and
  privileges, and only the rows written since the snapshot missing.
- **A manual backup before a migration** is a logical backup of the `traen` database, as the
  drill's (the Managed Database API's `backups`, or `scw rdb backup create`): a production write,
  taken on the owner's yes each time (WORKLOG D126). Check that it ends `ready` and that its size
  fits the database's (172 MB for 270 MB on 2026-11-19).
- **Restoring after database loss or corruption**: up to 6 hours of data are lost; there is no
  point-in-time recovery.
  1. Restore the latest backup. A logical one, if a recent one exists (a manual backup, the
     drill's): `scw rdb backup restore`, then steps 2 to 4. Otherwise the newest scheduled snapshot
     (`scw rdb snapshot restore`), which comes back as a new instance, not into a database, and
     carries every role, password, grant and the read-only fence with it, so steps 2 and 3 are not
     needed (the snapshot drill). Not yet run here: making that instance production's. It is
     outside Terraform's state and has only a public endpoint, so the private endpoint, the open
     ACL the Jobs need and the URL secrets Terraform derives from the instance follow from moving
     `scaleway_rdb_instance.traen` to it (`terraform state rm` the old address, `import` the new
     id, read the plan; never a destroy).
  2. `scw rdb privilege set` so `traen_owner` can connect: a restored database belongs to
     `_rdb_superadmin`.
  3. Re-grant `traen_app` and `claude_readonly` with `python scripts/infra/bootstrap_db.py grants`,
     **from the current `main` only** (an older checkout's block re-opens the fence). It applies
     the app role's DML and takes the append-only tables back in one transaction, then the
     read-only role's fence in another, then runs every check read-only and exits 1 on any
     exposure: until it exits 0, the restored database is not fenced. If the read-only step fails
     because objects belong to another role (a restored database belongs to `_rdb_superadmin`),
     fix their ownership first; that path has not been run here.
  4. Repoint the database-URL secrets (a new version of each), then apply Terraform so the
     container takes the new values (it receives secret values through Terraform data sources;
     the Jobs read theirs at run time).
- **Three kinds of data**: the Garmin-sourced cache a resync rebuilds, the canonical rest, and
  the derived pages a rebuild restores. See [architecture](architecture.md).
- **Bootstrap only through `traen coach upgrade`**: a bare `create_all` skips the RLS policies
  that live in the migrations.
- **Never delete athlete-provided data** (`AGENTS.md`, "Core rules"). It binds operators as much
  as agents. The one scoped exception is WORKLOG D4 (a dormant table is dropped only after a
  verified export and the owner's sign-off).

## Secrets and keys

- **Every secret the app or a Job reads is one Secret Manager secret** under `/traen`, never
  committed: `SESSION_SECRET`, `FRESHENER_KEY`, `GARMIN_VAULT_KEY`, the Google OAuth pair,
  the VAPID pair (`VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`) and `ANTHROPIC_API_KEY` (both model
  calls'; the boot preflight demands it). Terraform generates the
  four database URLs (`DATABASE_URL`, the owner role's; `APP_DATABASE_URL`;
  `PRIVATE_APP_DATABASE_URL`, for the app container alone; `CLAUDE_READONLY_URL`, for agents,
  never a runtime) and `META_RELAY_KEY` (the meta-relay Worker holds a copy as its `RELAY_KEY`;
  rotating means a new version here and the same put there). Secret Manager also keeps
  `OPENAI_API_KEY` (WORKLOG D24) and `MODEL_API_KEY` (Meta's, WORKLOG D199), which no runtime
  receives while no call runs on OpenAI or Meta. Every
  secret is protected and `prevent_destroy`; the ones Terraform let go of are in the Terraform
  README's bootstrap state.
- **Each runtime receives only the secrets its code reads**: the secret table in
  `infra/scaleway/secrets.tf` (`runtime_secrets`, held by `runtime-secrets`) says which, and why.
  `DATABASE_URL` reaches the `migrate` Job alone, which runs the migrations; the app and
  `mirror-sync` connect as `traen_app` only, the Jobs on the public endpoint ("Data").
- **GitHub holds only what the workflows read**: `AUTOMERGE_TOKEN` as a repository secret, and
  the `SCW_*` keys (the deployer key) in the `production` environment, whose deployment branches
  are `main` alone. The deploy, `infra.yml`'s two jobs and the two drills (restore and snapshot) name
  that environment; a workflow run from any other branch, an edited one included, cannot read the key.
  Open secret work is in `WORKLOG.md`.
- **Never re-mint the VAPID key** (`traen notify keygen`): rotating it orphans every enabled
  device. A malformed key fails boot.
- **Cloud Claude Code sessions hold none of these** ([cloud sessions](cloud-sessions.md)).
- **After rotating a key, verify spend, not health**: the app once served traffic on a zero-credit
  provider key while its health endpoint stayed 200 (`/health` asks only the database). The probe
  is a real model call or a fresh `llm_cost_events` row.
- Garmin credentials are Fernet-encrypted per athlete in Postgres; their tokens refresh through
  the freshener Worker.

## Cost

- **Every server-side model call is in the ledger** (`llm_cost_events`, labelled by consumer,
  provider and model), harness-enforced, so the cost is a query, not an estimate. Two consumers:
  `swim:parse` and `shoe:pick` (the sweep in the app, every 10 minutes; a call only for a planned
  run that is new or changed, or asked again after a prompt revision; Claude Haiku 5.5 with adaptive
  thinking at `high` since WP46, about 0.0002 USD a planned run, E-A77).
- A cost step after a prompt or model change is a regression to explain (the watch signals in
  [purpose](purpose.md#watch-signals)).

## App responsiveness

The canonical operational budget is the table in
[`scripts/perf/budget.md`](../scripts/perf/budget.md), warm and cold milliseconds per endpoint. The
measure is request telemetry `duration_ms`, from ASGI request entry to response headers. Machine
boot, browser network time and rendering are additional user-visible costs. The table sits beside
`scripts/perf/check_request_budget.py`, which reads it and whose `ROUTES` must name the same rows: a
row leaves the table in the same change that removes its route (`/api/system-report` left with the
Admin page).

Compare first opens and revisits, with and without overlapping foreground work, and measure the
same sessions and activities before and after.

**One warm cell reads `deferred`, by owner ruling on 2026-09-06**
(#293 in the private archive). A deferred cell means the measured
cost is **accepted, not met**: the checker reports it `DEFER`, never `PASS`. Deferred is not "no
longer watched": the cold budget still gates, the route is still measured, and its `DEFER` line
prints its sample count and worst sample. Deferring a **new** cell is an owner decision: the
checker carries the closed list (`DEFERRALS`) and refuses a deferral no recorded ruling covers.
Re-instating a budget needs only a number back in the table.

**Capturing and checking.** After a runtime change, capture a cold load and the warm traffic
after it from the same deployed candidate and data scale with
`python scripts/ops/scw_logs.py --container --since 1h > raw.log`. Record the image and commit,
the UTC windows and whether the process was new; do not label a warm memo hit cold. Split the
capture into distinct cold and warm windows, then sanitise each and check:

```text
python scripts/perf/sanitize_capture.py cold-raw.log > cold.jsonl
python scripts/perf/sanitize_capture.py warm-raw.log > warm.jsonl
python scripts/perf/check_request_budget.py --cold cold.jsonl --warm warm.jsonl
```

- **Retain only sanitised measurements**: raw logs carry a client IP on every request line. The
  sanitiser rebuilds each row from the checker's own validated sample, so a field nobody listed
  cannot ride along, and it names on stderr the budgeted routes the window does **not** cover.
  **Check that coverage before you keep a window**: an absent sample is a `FAIL n=0`,
  indistinguishable afterwards from a route never exercised.
- The checker reads console lines and JSON lines (Cockpit's envelope included) and fails on
  missing endpoints, malformed telemetry, non-2xx responses or any measured exceedance;
  `--route '/api/plan/sessions/{session_id}'` limits a check to one route and prints `SCOPED
  CHECK`; `--min-samples 5` requires a larger sample. It never calls an endpoint. Cold or warm and
  deployment identity are the operator's to verify: a duration cannot establish them, and a pass
  covers only the captured samples.
- Responses expose `Server-Timing` for `app`, `db` and the measured build phases (`today_build`,
  `session_build`, `calendar_build`, `snapshot_build`, `activity_build`, `plan_build`) beside `x-request-id`.
  Build durations are inclusive wall time, not CPU time. Request logs keep fixed `<phase>_ms` /
  `<phase>_count` fields and `response_bytes` (after compression). The six pages' lines carry
  `cache=hit|miss|wait` (`wait`: the request waited for another thread's build of the same page,
  usually the rebuild its own write set off); each rebuild outside a request, in the app or the
  `mirror-sync` Job, logs `page_rebuild` with `page`, `trigger`, `outcome` and `duration_ms`
  (`traen/pages/rebuild.py`), and the app's listener logs `page_listener.failed` and
  `page_listener.reconnected` on its connection. Network delay and
  click-to-render remain browser measurements. The server's activity route template is
  `/api/activity/{key}`; the browser names it `/api/activity/{activity_key}`, so normalise it when
  comparing, and correlate requests by `x-request-id`, never by a concrete key.
- **A served number is not the route's own cost.** The SPA reads only what the visible route
  needs, in order (`web/src/lib/pages.js::loadInOrder`: Today reads `/api/today`, then
  `/api/state`; Stats and Profile read the snapshot first; a wake re-reads only the visible route),
  but requests still overlap (the seen beacon, navigation, a second device). FastAPI runs a `def`
  endpoint in a threadpool and the container has one vCPU, so a `duration_ms` can include time
  spent waiting for siblings. Compare a route against itself in
  comparable company; an isolated serial probe is a floor, never the served number.
- On an exceedance, inspect the request count, `db_queries`, `db_ms`, CPU and process state, and
  profile the work before choosing a fix. `db_ms` covers cursor execution, not connection waits,
  commit or row materialisation. Wall-clock budgets belong to this production check, not to the
  test gate.

## Incident lessons

Kept short; each earned its line:

- **An external scheduler is a dependency you can be frozen out of.** A GitHub billing freeze
  (2026-08-20, again 08-22) killed the crons and the deploy path; the schedule now runs on
  infrastructure we operate (the Scaleway Jobs).
- **During a CI outage, green PRs strand**: auto-merge's `workflow_run` trigger is consumed.
  Checks green and the base unmoved: hand-merge with `gh pr merge --squash --delete-branch`, as
  auto-merge would. Green but the base moved: `gh run rerun <id>`, so auto-merge's own merge-ref
  gate stays in the loop. A dropped `synchronize` needs a new push. A run stuck `queued` with zero
  jobs never starts: fire a fresh event (close and reopen the PR, or push), after resolving any
  conflict, since a conflicted PR gets no `pull_request` run.
- **A run with zero-step jobs is a billing refusal; a run with zero jobs titled by file path is
  an invalid workflow file** (guarded by `workflows-parse`).
- **In-place edits to deployed migrations pass CI and never run in production**: the 2026-07-10
  dashboard outage. The rule (stack, never edit) exists because of it.
- **Meta withholds Muse Spark from Scaleway's network for hours at a time**, so a Meta call goes
  through the meta-relay Worker (`infra/meta-relay/`): a relay 403 means the Worker's `RELAY_KEY`
  differs from Secret Manager's `META_RELAY_KEY`, a 502 `relay_upstream_unreachable` that it cannot
  reach Meta, a 404 that a driver path is missing from its `PATHS`. No surface names a Meta model
  since the swim parse moved to Anthropic (WORKLOG D199).
