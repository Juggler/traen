# Testing

Canonical source: [`scripts/harness/`](../scripts/harness/): `check_repo.py` is the entry
point, `gate.py` the registry of every check, and each check lives in the module its subject
belongs to, with a docstring saying what it enforces and why. Read the check rather than a page
about it. CI wiring is [`.github/workflows/checks.yml`](../.github/workflows/checks.yml),
whose comments are canonical for how a run decides what to do.

## Test strategy

- **One gate, not a pyramid of conventions.** `check_repo.py` is the single quality gate: ruff and
  the architectural, purity, vocabulary and lockstep guards first, then `pytest tests/traen`, the
  dashboard's vitest suite and `terraform-valid` (`check_repo.py --list` prints the order).
- **Guards encode invariants tests cannot**: import-graph purity, value-selection chokepoints
  (thresholds, streams, the effort resolver), the cost-ledger chokepoint, lockstep between files
  that must agree, and Alembic's single head. **A new invariant belongs there, as a check with a
  docstring**, not in a separate linter or a review comment.
- **The suite runs against a real Postgres, as a non-superuser**, because a superuser bypasses
  RLS even under `FORCE ROW LEVEL SECURITY` and would never prove tenant isolation.
- **Migrations are drift-guarded**: `test_migrations_match_models` runs `alembic check`, and
  `tests/traen/db/test_head_schema.py` holds the migrated schema to what `alembic check` cannot see:
  the models' CHECKs, index definitions, defaults and enum labels, and every athlete table under
  forced row-level security with the tenant policy.
- **A migration's own test lives until production has run it.** A new migration ships with a test
  proving its step (the rows it moves, its way back) on a database of its own built to the revision
  below. Once it is deployed, a later cleanup retires that test; what stays are the tests of the
  schema at head (`test_head_schema.py`, `test_reset_cascade.py`,
  `tests/traen/pages/test_page_cache_schema.py`, the grant tests), each stating its rule once over
  every table.
- **Golden tests** pin stable outputs (`tests/traen/golden/`).
- **Live model tests are opt-in.** A test that calls a real model is marked `live` and excluded
  by default (`addopts = "-m 'not live and not gallery'"`): it costs money and needs a key. Run it
  with `-m live` when the swim-parse schema or prompt changes. The screen gallery (`-m gallery`)
  is evidence, not a gate.

## Required commands

```bash
python scripts/harness/check_repo.py
```

That is the command to run before claiming work is complete.

| Command | Use |
|---|---|
| `python scripts/harness/check_repo.py` | The full gate (needs Postgres, Node and the browser). |
| `python scripts/harness/check_repo.py --fast` | ruff and the guards, no pytest, no Postgres (about 20 s). What the `pre-push` hook runs when pushing `main`. |
| `python scripts/harness/check_repo.py --only <id>` | One check alone, by the id it prints (`--only pytest` is the suite); repeat it for more. `--help` names every flag, and an unknown one runs nothing. |
| `python scripts/harness/check_repo.py --skip <id>` | Every check but that one (repeatable; CI's guards job runs `--skip pytest`). |
| `python scripts/harness/check_repo.py --list` | Every check in run order: id, tier (`both` or `full`) and module. |
| `python -m pytest tests/traen -q` | The suite alone. Add `-n auto` for the parallel run the harness does (needs CREATEDB). |
| `ruff check traen tests/traen scripts` | Lint; `scripts` is included so the harness lints itself. |
| `bash scripts/dev_postgres.sh` | Bring up the dev and test databases; re-run after a container restart. |
| `npm --prefix web run test` | The dashboard's unit tests (vitest), run by the full gate as `web-tests`; needs `npm --prefix web ci` once. |
| `npm --prefix web run build` | Rebuild the SPA; **required whenever `web/src` changes**. |

Node absent or `web/node_modules` missing is a **failure**, not a skip, the same contract pytest
has with Postgres: a skip is how a suite goes stranded.

**Read the exit code of the command itself.** `cmd | tail` reports tail's status and
`cmd; echo done` the echo's, so a red run reads green. Capture the output to a file, read `$?`
straight after the command, and grep the log for `[FAIL]`.

**The browser smoke** (`tests/traen/e2e/`) drives real chromium against a real `build_app()` over
loopback, serving the **built** `web/dist`: login → Today → the week → opening a session, a 375 px
keyboard and responsive pass, and the signed-out and empty states. It runs inside
`pytest tests/traen`; CI adds `npm --prefix web run build` and
`python -m playwright install --with-deps chromium`. An absent browser or an unbuilt SPA is a
failed test naming the command that fixes it. Failure artifacts (screenshot, DOM, console, failed
requests, the app server's log) land in `.smoke-artifacts/<test>/`. Each browser test must justify
its seconds, so the coverage stays deliberately thin.

- **The browser context is module-scoped and the app server is a subprocess, deliberately.**
  Playwright's sync API keeps an event loop running on the main thread while it is open, so a
  session-scoped browser breaks every later test that calls `asyncio.run` (it once failed 104
  unrelated tests on Linux while green on Windows). A module-scoped tripwire
  (`_no_loop_left_running`) asserts `asyncio.run` still works when a module ends. Nothing may leave
  an event loop running in the pytest process.
- **A test that only reads seeds through `shared_seed`** (`tests/traen/conftest.py`), so a run of
  tests on one athlete seeds it once: the rows stay until anything writes, the app server included
  (it logs each transaction that changed a row to `db_write_log`). Keep a module's tests on one
  athlete together; the gallery athlete's seed takes 3-6 s, the browser work after it often less.
- The synthetic login stubs exactly one call (`web_login._google_userinfo`), so the closed-circle
  refusal, the signed cookie, `/me` and every cookie-gated read are real. Still unproven, and
  needing a real OAuth check: the Google client registration, the discovery document, the
  `redirect_uri`, the code exchange and the `state` round-trip.
- **An optimistic control proves nothing by its own state.** `web/src/lib/interactions.svelte.js`
  flips a completion, a comment or a strength save before the write answers, reverts on a refusal
  and keeps a mark until a page read issued after its answer lands, so `aria-pressed` alone says
  nothing: wrap the action in
  `page.expect_response(...)`, assert `.ok`, then `page.reload()` to see what the server stored.
- **Release a held request before `page.unroute`.** In Playwright 1.62, unrouting lets the held
  routes go itself, and a later `continue_()` raises "Route is already handled!"
  (`test_screen_floor.py::_enter_marks_it_completed` keeps the order).
- **A date-dependent browser test is found only by moving three clocks**, because the time-travel
  canary skips `tests/traen/e2e`. The repository ships neither piece below; write them for the
  occasion. The pytest process and its `_serve` child move through a `sitecustomize.py` on
  `PYTHONPATH` that starts `time_machine.travel(<target>, tick=True)`
  (`TRAEN_TEST_CLOCK_OFFSET_SECONDS` moves the pytest process only), and the browser through a
  pytest plugin that gives each new context `timezone_id="UTC"` and `context.clock.install(...)`.
  The SPA judges today by the day each page states (the server's), but its midnight refetch, the
  no-plan fallback and the stamps read the browser's clock, so a probe without it can still report
  false reds. Run Python under `TZ=UTC`, as CI does.

## How CI runs the gate

- **One verdict, `repo harness`**, skipping draft PRs: green when `harness guards`
  (`check_repo.py --skip pytest`: ruff, the guards, the web tests, terraform) and the four `pytest
  I/4` jobs (`--only pytest`, each a shard of the suite's files, `tests/traen/shards.py`) passed.
  They run side by side. A green push to `main` that changes a deploy-relevant path then deploys
  to Scaleway ([operations](operations.md#deploy-and-rollback)). The harness holds the couplings
  (`automerge-gate-lockstep`, `deploy-filter-lockstep`, `gate-filter-polarity`).
- **Two tiers.** A change that touches only the inert prose paths the `gate` filter in
  `checks.yml` lists (default-deny; `tests/traen/scripts/test_ci_gate_filter.py` holds what they
  mean) runs ruff and the guards, no pytest and no web tests.
  So the suite reads nothing there; data a test reads lives beside its script (the response-time
  budget in `scripts/perf/budget.md`, the image catalog in `scripts/images/catalog.json`).
- **A branch need not be up to date with `main` to merge**: the owner chose not to require it
  (2026-08-13), and `main` has no branch protection. A PR's green run may sit on a stale base, so
  `auto-merge.yml` merges one PR at a time and first merges the gated commit into the current
  `main` (`scripts/ci/merge_into_main.sh`), then refuses on two Alembic heads or on lint failing in
  that tree (a name another PR removed meanwhile). When `main` has since changed a path the suite
  reads, it does not merge on that run: it merges `main` into the branch, whose new run tests the
  merged code first ([workflow](workflow.md#ci-events)).
- **Locked dependencies.** CI installs `uv sync --locked --extra dev`, the same lock the image
  installs; a new version arrives only through a `uv lock` in a PR.
- **A throwaway Postgres, fsync off** (`fsync`, `synchronous_commit` and `full_page_writes` off).
  Worth doing on your own throwaway cluster; never on a database you want to keep.
- **A cheap per-test reset.** `_pg_clean` (`tests/traen/conftest.py`) resets only after a write:
  `DELETE FROM athletes` (every table's `athlete_id` cascades from it, and a cascade ignores RLS),
  one `setval` over every sequence, and a reseed. `tests/traen/db/test_reset_cascade.py` fails a
  table that would escape it; a table built with `athlete_id_column()` complies. Because a reset is
  a DELETE, heap order is not insertion order: a test that reads rows by position must `ORDER BY`,
  and **an order that ends on a timestamp is not enough** (rows written in one clock tick share
  it). End the order on a unique key (`unordered-positional-reads`).
- **A parallel suite.** `pytest -n auto --timeout=300`: one worker per CPU, each on its own
  database (`traen_test_gw0`, …, so the `traen` role holds CREATEDB), capped by the server's free
  connections (`_CONNECTIONS_PER_WORKER`: the measured peak per worker and a margin). **No test
  writes into the source tree** (`tests/traen/conftest.py` says why and where a plant goes
  instead). CI mounts the source directories read-only for the suite (the list is in
  `checks.yml`), so a write there fails with EROFS at its own line; **a local run has no such
  tripwire**.
- **No re-test of a tested tree.** A push to `main` whose tree is byte-identical to the one its
  PR's green run tested runs ruff and the guards only, then deploys (`scripts/ci/pr_tested_tree.sh`).
  Any doubt runs the full suite.
- **A job summary**: the verdict, each failed check's detail, pytest's tally and its 25 slowest
  tests, in `$GITHUB_STEP_SUMMARY`; a test stuck for 10 minutes dumps every thread's stack.
- **Shard weights.** `tests/traen/shard_weights.json` holds each test file's seconds, so the
  shards finish together; refresh it when they drift apart (`tests/traen/shards.py` says how). A
  stale file costs minutes, never a test.
- **A nightly full run at 23:15 UTC** on `main`, never deploying: from 23:00 to 24:00 UTC the UTC
  date and the Copenhagen date differ all year, which is where a test pairing a UTC clock with the
  athlete's calendar goes red.
- **The `main-red` and `deploy-red` issues.** The `main health` job follows every non-PR run on
  `main`: a red gate opens or comments on one `main-red` issue and the next green gate closes it;
  a failed deploy does the same to one `deploy-red` issue, which only a deploy that rolled closes
  (`scripts/ci/main_health.sh`; `scripts/ci/track_issue.sh`, one open issue per label).

## The time-travel canary

`.github/workflows/time-travel.yml` runs the suite with both clocks set to a future day at
23:15 UTC: Postgres under libfaketime, Python under time-machine (`pytest_configure` in
`tests/traen/conftest.py`, keyed on `TRAEN_TEST_CLOCK_OFFSET_SECONDS`). A test that fails there
will fail on `main` by itself when that date comes.

| Schedule (UTC) | Clocks set to | What it is for | Issue label |
|---|---|---|---|
| Every day, 03:30 | today + 7 days | every calendar day is probed once, a week before it arrives | `time-bomb-7d` |
| Mondays, 02:30 | today + 45 days | a test that stays red once a date has passed, named six weeks ahead | `time-bomb` |

Each probe keeps one open issue under its own label and closes it once its suite is green; the
labels must differ, or one probe's green run would close the other's issue.
`tests/traen/scripts/test_ci_time_travel.py` runs the schedule-to-horizon step for every schedule.
A run whose suite never started because an earlier step failed files its probe's issue red too
(only a cancelled run gives no verdict). The job is pinned to `ubuntu-24.04`, whose image ships
the PostgreSQL 16 it starts; `ubuntu-latest` (26.04) has none.
Dispatch the workflow with a `days` input to look anywhere else.

What it cannot see: the browser smoke (the browser's clock is its own), a child process (the
real clock), a window that closes within a week of the commit that opens it, and a failure that
lasts only part of a day. **Postgres's own timeouts never fire under libfaketime** (it intercepts
`timer_settime`), so every test that waits for a Postgres-side timer is deselected there, and
`tests/traen/scripts/test_ci_time_travel_timers.py` keeps that list complete. Python is deliberately not
under libfaketime (it breaks Python 3.12's `time.sleep`); time-machine moves only the wall clock.

**Running it locally** needs Linux with PostgreSQL 16 from apt (a cloud session, or an
`ubuntu:24.04` container with `postgresql-16` and `faketime`):

```bash
DAYS=7   # the daily probe; 45 for the Monday one
OFFSET=$(( $(date -u -d "$(date -u -d "+$DAYS days" +%F) 23:15:00 UTC" +%s) - $(date -u +%s) ))
sudo pg_ctlcluster 16 main stop
sudo -u postgres env LD_PRELOAD=/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1 \
  FAKETIME="+$OFFSET" FAKETIME_DONT_FAKE_MONOTONIC=1 \
  /usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/postgresql/16/main -w -t 60 -l /tmp/postgres.log \
  -o "-c config_file=/etc/postgresql/16/main/postgresql.conf -c fsync=off -c synchronous_commit=off -c full_page_writes=off" \
  start
psql postgresql://traen:traen@localhost:5432/traen_test -c 'SELECT now()'   # shows the future
# plus every --deselect the workflow's pytest step lists (the Postgres-timer tests)
TRAEN_TEST_CLOCK_OFFSET_SECONDS=$OFFSET python -m pytest tests/traen -q -p no:cacheprovider --ignore=tests/traen/e2e \
  --deselect tests/traen/db/test_locks.py::test_second_holder_times_out_loudly -n auto
# put the normal cluster back
sudo -u postgres /usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/postgresql/16/main -w stop
sudo pg_ctlcluster 16 main start
```

## Test clocks

- **Pin or float by what the date means.** A fixture describing a specific calendar (an audited
  week, a block) pins: `time_machine.travel(<that instant>, tick=False)` around the call only, at
  midday UTC, never midnight. A date that only has to be recent floats: compute it from today in a
  function-scoped fixture, **never at import** (collection can come before a midnight the test runs
  after). Float only what a read judges against today.
- **A column Postgres stamps itself** (`server_default=func.now()`) is fixed by reading the stamp
  back and dating the fixture from it, not by pinning the process clock: time-machine never reaches
  the server. The `dated-fixture-clocks` docstring has the worked fixes.
- A fixed UTC hour on today (03:00Z) is a future write for the first hours of every UTC day; use
  yesterday.
- **Zone tests** travel to a `ZoneInfo` destination (a naive or fixed-offset one keeps CI's
  `TZ=UTC`, where a naive `.astimezone()` passes on the bug). Pin the athlete with
  `use_athlete_zone`, pin the process zone to UTC, and use far offsets where the two calendars
  disagree (recipe: `tests/traen/test_athlete_calendar_residual.py`). Day-boundary tests run at
  23:30 UTC on a +02:00 athlete. Postgres session-zone tests use POSIX zone specs, because the local
  test server has no tzdata.
- Without Postgres under libfaketime (always on Windows), `TRAEN_TEST_CLOCK_OFFSET_SECONDS` moves
  only Python's clock, so a `server_default=now()` column ages by the whole offset and invents
  failures. Never judge a fix on a one-clock run.
- **Defusing a time bomb**: a fixture can have several failure dates with different messages.
  Verify a defusal 15 minutes either side of each old detonation instant and at +365 and +730
  days, under `TZ=UTC` and `Etc/GMT-2`, with both clocks moved.
- **Reading a time bomb** by how it presents:
  - red on every branch with no relevant diff, naming a date or an age: a fixture's hard-coded
    date crossed a horizon;
  - red only from 22:00 to 24:00 UTC, or all day on a machine east of UTC and green in CI: a test
    pairs a UTC clock or literal with the athlete's calendar. Re-run it under `TZ=UTC`; if it
    flips, that is the class;
  - red only from 23:30 UTC: a frozen Python clock is compared with a stamp the real Postgres
    clock wrote;
  - a window that opens and closes within weeks (a fixture against a race calendar) shows only to
    +7, +21 and +45 day probes; a +365 probe finds only what stays red once a date has passed.
- Under libfaketime a past instant is `FAKETIME=-N`, never `+-N`, and one cluster can be restarted
  at a new fake clock as often as needed.

## Pipeline and plan-write tests

- A parser is tested through real fitparse on an encoded file
  (`transformers/fixtures/zwift_app_authored.fit`, written in Zwift's layout by
  `make_zwift_fixture.py`, or `fit_factory.py`), never on hand-built parser output. An encoded
  file only holds what its author expected, so copy a real app's layout into it, not a recording:
  a recording is athlete data and stays out of git.
- A column with two producers needs fixtures in both forms
  (`test_planned_session_link_resolution.py`).
- Races need real threads and a barrier (`test_manual_completion_concurrency.py`,
  `test_transform_serialization.py`).
- Replay a detector over the archive before trusting it, and before calling a transitive guard
  blind, prove the planted offender is inside its closure.
- A test that needs a prediction record on imported content cuts one more revision, never an
  UPDATE (`tests/traen/prediction_fixtures.issue_predictions`). A test on a frozen clock dates its
  anchors against that clock.
- When mutation-checking a guard, commit or back up your own edit first: `git checkout -- <file>`
  to undo the mutation wipes it too.

## CLI and route tests

- Typer draws its own usage errors (a missing option, a bad argument) in a coloured panel on
  GitHub's runner (`GITHUB_ACTIONS` forces the terminal), and the colour codes split the text a
  test matches. Strip `\x1b\[[0-9;]*m` first (`tests/traen/test_activity_flag.py`);
  `GITHUB_ACTIONS=true` reproduces it locally. Text the command echoes itself stays plain.
- A route test that needs literal dot segments cannot use `TestClient`, whose client removes them:
  send a raw ASGI scope through `client.portal.call(client.app, scope, receive, send)`
  (`tests/traen/app/test_spa_serving.py`).

## Where a test goes

- A test lives in `tests/traen/<package>/` for the `traen/<package>` whose behaviour it asserts (the
  function under test, not the fixtures it needs).
- A harness check's test lives in [`tests/traen/harness/`](../tests/traen/harness/).
- A test of a script, a hook or a workflow lives in [`tests/traen/scripts/`](../tests/traen/scripts/)
  (`scripts/`, `.githooks/`, `.github/workflows/`).
- A CLI command's test (one that drives `traen <command>`) lives in
  [`tests/traen/commands/`](../tests/traen/commands/).
- The root of `tests/traen/` holds `conftest.py`, the shared helper modules (`activity_fixtures.py`,
  `candidate_fixtures.py`, `mcp_calls.py`, `plan_seed.py`, `shoe_fixtures.py`, `tree_copy.py`, …) and the tests not yet sorted into a package;
  a test written today goes to its folder. Every folder holding test modules has an `__init__.py`,
  since basenames repeat across folders: without one, a second `test_x.py` breaks collection
  (pytest's "import file mismatch").

## Shared fixtures and helpers

- **An activity a test needs on the store comes from `tests/traen/activity_fixtures.py`**:
  `add_activity` (the raw row and its result, a finished Garmin sync's shape unless a keyword says
  otherwise) and `add_raw`; `garmin_listing` and `sync_listing` put a device row through the real
  sync. It is no write path: a test of one goes through it. Its docstring says which defaults a
  reader reads.
- **A threshold anchor in force comes from `tests/traen/candidate_fixtures.py`**: `add_candidate`
  (a protocol test that selection takes as it stands; a test of selection names the column it
  varies) and `seed_candidate` (committed in a session of its own). The activities that are
  threshold evidence (steady-HR sessions, a CSS swim, a CP battery, a planned protocol test) are in
  `tests/traen/analytics/threshold_state/evidence_fixtures.py`.
- **A tool call as `/mcp` makes it goes through `tests/traen/mcp_calls.py`**: `mcp_call` (the JSON,
  a refusal raised as `ToolError`) and `mcp_result` (the handler's answer, refused or not), with an
  optional frozen `clock` and a current brief added to a gated write unless `fill_brief=False`.
  A call with a real OAuth token signs in through `tests/traen/app/oauth_sign_in.py`.
- **A Copenhagen athlete at midday on Wednesday 2026-10-14** is the `copenhagen_midday` fixture
  (`tests/traen/conftest.py`): `pytestmark = pytest.mark.usefixtures("copenhagen_midday")`.
- **A helper a second module needs goes in a helper module or a conftest**, never in a test
  module another imports: `shoe_fixtures.py`, `swim_report_fixtures.py`, `threshold_fixtures.py`,
  and beside their tests `app/plan_tool_calls.py`, `app/tool_sets.py`, `plan_items/item_writes.py`,
  `plan_items/measure_rows.py`, `analytics/execution_week.py`, `pages/dashboard/week_fixtures.py`,
  `pages/dashboard/stats_card_rows.py` and `e2e/page_checks.py`. `tests/traen/app/conftest.py`
  holds the app's `client` and the sign-ins two modules share; a module that needs another client
  defines its own. About 30 imports of one test module's helpers from another remain, most of them
  a helper's only importer; a helper that moves takes its importers with it.
- **Tests that can reach the server run fail-closed, as production runs it**: under `app/`,
  `commands/`, `e2e/` and `garmin/`, or marked `fail_closed`, a test, and every fixture its setup
  builds, has no implicit athlete (`pytest_runtest_setup`, `tests/traen/conftest.py`), so its own
  seeding and reads name theirs with `use_athlete` (`DEFAULT_ATHLETE_ID` is the athlete
  `cli_subject` signs in as). Elsewhere, `fail-closed-tests` asks for the mark on a test that
  imports the host (`traen.app`, but its tool functions and definition readers), `/mcp`'s handler
  or a job the server runs, itself or through a helper, another test module or a conftest; its
  docstring says exactly what it holds. `sync`, `doctor`, the `db` replays and `tool` set the mode
  themselves.
- **Make a request outside `use_athlete`**: `TestClient` carries the test's context into the app,
  so a request made inside the test's scope runs as that athlete and hides a route that lost its
  own. Seed and read back inside the scope; request outside it.

## Test-shaped files

Every tracked test-shaped file maps to the runner that executes it, or to the reason it does not
run; `test-discovery` keeps the mapping true from the git index.

| Tracked files | How it runs |
|---|---|
| `tests/traen/**/test_*.py`, `conftest.py` | `pytest tests/traen` inside `check_repo.py`; modules import as `tests.traen.…` (every folder has an `__init__.py`, above). |
| `tests/traen/**` helper modules and fixture data | Imported or read by the tests beside them; a helper never defines a `test_*` function. |
| `web/src/**/*.test.js` | `npm --prefix web run test` as the `web-tests` check. |
| `tests/traen/transformers/fixtures/run_classification/**` | **Data, not tests**: the labelled run-intent set read by `tests/traen/transformers/test_session_intent_labeled_set.py`. |
| `traen/plan/test_protocols.py` | **Not a test**: the registry of physiological test-protocol ids, exempted by name and re-checked by AST. |
| `tests/traen/swim_parse/corpus/*.json` | The corpus of the billable live swim-parse eval (`scripts/eval/swim_parse.py`); `tests/traen/llm/test_swim_parse.py` covers the plumbing offline. |
| `tests/traen/llm/test_swim_schema_contract.py` (`live`) | Deliberately excluded by `addopts`; run with `-m live`. |

Only `tests/traen/` (and `tests/__init__.py`) is tracked; other `tests/*` directories in a working
copy are untracked leftovers run by nothing.

## Test data and environments

- **Postgres, not SQLite.** `scripts/dev_postgres.sh` sets up `traen` (dev) and `traen_test`. A
  claude.ai/code session starts with both ([cloud sessions](cloud-sessions.md)).
- **Parallel agents need their own `TRAEN_TEST_DATABASE_URL`**; under xdist each worker appends its
  id to that database's name.
- **A local `.env` may name a gone or remote database.** Override it for every local run; a bare `traen` or
  `alembic` invocation will otherwise aim at it. Override both `DATABASE_URL` (Alembic's) and
  `APP_DATABASE_URL` (the app's engine, which falls back to the first): one alone points the
  migration and the app at different databases.
- **Even a test that opens no database needs Postgres up**: `_pg_schema`
  (`tests/traen/conftest.py`) is a session-scoped autouse fixture.
- **On Windows, set `PYTHONIOENCODING=utf-8`.**
- **On Windows, Git Bash drops `TZ` before it starts `python.exe`**, so `TZ=Europe/Copenhagen traen …`
  silently runs in Windows' fixed offset: set `os.environ["TZ"]` inside Python, or run from PowerShell.
- **The browser smoke needs a built SPA and a browser**: `npm --prefix web run build` (again
  whenever `web/src` changes) and `python -m playwright install chromium`.
- The full harness can also run in a Linux container mirroring CI (Ubuntu, Postgres 16,
  libfaketime): commit first, clone the commit inside the container, `uv sync --locked --extra
  dev`, `bash scripts/dev_postgres.sh`, build the SPA and install chromium, then run the harness
  and search its log for `[FAIL]`.

## Norms

1. **Every bug fix lands with the regression test that would have caught it.**
2. **Every new invariant lands as a harness check** with a docstring saying what it enforces and
   why: a `check_<name>()` in the `scripts/harness/` module its subject belongs to
   (`architecture`, `domain_rules`, `data_kept`, `served_text`, `ci_infra`, `suite_checks`,
   `web_ui`, `product_map`), one line in `gate.REGISTRY`, and a test that plants an offender in `scratch_tree`.
   Harness modules import only the standard library at module level and read paths as
   `_paths.ROOT` (`scripts/harness/paths.py`); tests import them as `scripts.harness.<module>`.
3. **No numeric coverage target, deliberately.** Coverage measures execution, not assertion; this
   repository's risk lives in cross-cutting invariants (tenancy, purity, chokepoints), which the
   guards cover far better than a percentage.
4. **Date-sensitive fixtures follow the test-clock rules above**; a hard-coded horizon rots and
   turns `main` red on an unrelated PR.
5. **A clean gate is not a correct outcome: read the stored rows.** A write that passed every gate
   can still have stored the wrong thing; verify a data change by reading what was stored, and a
   pipeline change by a census or a dry run on real data.
6. **Never weaken a test or a guard to get green.** A test or guard whose subject is deleted goes
   with its subject, and the change says so.
7. **A conditional is verified only when both branches are seen.** For a path filter, a flag, a
   cache hit and miss or a retry, name the branch not yet exercised and exercise it (a throwaway
   probe, reverted). A fail-safe failure, where everything quietly takes the slow path, shows on
   nothing but a measurement. Read a dependency's semantics in its code at the pinned version, not
   its README (`checks.yml` says why its filter needs `predicate-quantifier: every`).
8. **A guard that reads text for something that must never appear models the refusal too**: code
   that handles a thing talks about it in order to refuse it. In source, leave prose out by
   structure, comments from `tokenize` and docstrings from the AST (a string statement), never by
   dropping every string literal, since the SQL or phrase hunted is usually a literal passed as an
   argument. Match on word boundaries, never substrings; give the guard an absolve list of
   negations (*not*, *no sign of*, *rule out*); print every match, not a count; and pin each false
   positive with a test when you fix it.

## Quality expectations

- **The gates are the verification.** `plan_audit` and the fail-closed writes are the real
  checks; a generic "double-check" step buys nothing.
- **Green before claiming done**, on fresh runs against the current candidate, never remembered
  results.
- **All tests erroring at setup** usually means a double Alembic head on `main`, or Postgres is
  down: diagnose with `ScriptDirectory.get_heads()`, fix with an empty merge migration. The
  `alembic-single-head` check runs before pytest for this reason.
