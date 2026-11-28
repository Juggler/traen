# infra/scaleway — traen on Scaleway

Everything traen runs on Scaleway lives in project **`traen`**
(`8bbfed42-eb37-41d2-af07-db1b19f73542`), region `fr-par`; the two Cloudflare Workers beside it
(`infra/garmin-token-freshener/`, `infra/meta-relay/`) are not Terraform's. The organisation is
shared with other projects. How production runs (deploy and rollback, the Jobs,
backups, the restore-after-loss steps, failure behaviour, secrets) is
[`wiki/operations.md`](../../wiki/operations.md);
the migration that brought traen here (milestone m002, cutover 2026-10-04/06) is in git at
`b5ff3d60`.

| File | Holds |
|---|---|
| `versions.tf`, `backend.tf`, `providers.tf` | Terraform ≥ 1.10, the `scaleway/scaleway` provider, the S3 state backend with `use_lockfile` |
| `variables.tf` | The settings, each with its reason |
| `registry.tf` | The private image registry |
| `secrets.tf` | One Secret Manager secret per sensitive variable, and **the secret table** (`runtime_secrets`): which runtime receives which |
| `network.tf` | The VPC `traen` and its two Private Networks, `traen-app` (the container) and `traen-db` (the database's private endpoint) |
| `database.tf` | Managed PostgreSQL 17, its two endpoints (public and private), its ACL, generated passwords, the database-URL secrets |
| `app.tf` | The always-warm app container (one instance) on the `traen-app` network, and its custom domain `traen.org` |
| `jobs.tf` | **The slot table**: one Job per `cron/run.sh` slot (only `mirror-sync`, every 8 hours), plus `migrate`, the deploy's migration gate and the vehicle for the one-off commands its secrets cover |
| `meta_relay.tf` | The generated gate key between the app and the meta-relay Worker (`infra/meta-relay/`) |
| `cockpit.tf` | Preconfigured alerts emailed to the owner |
| `outputs.tf` | The ids the deploy pipeline and operators need (`job_definition_ids`, the endpoints) |
| `moved.tf` | The infra tidy's state moves (2026-11-27), applied 2026-11-28; it goes in a later change whose plan is read |
| `tests/` | `terraform test` runs, planned on a mock provider by `terraform-valid`: what each runtime receives |
| `tf.sh` | Runs Terraform with credentials from the environment or the `scw` profile, never printed |

## Bootstrap state outside Terraform

Created by CLI on 2026-10-02/03. CI's key holds no organisation-level rights, so CI can't
manage these, and that's by design.

- **Project** `traen`, in the shared organisation.
- **IAM applications**, each with one policy scoped to project `traen` only. Every key has an
  expiry of at most one year, and each is minted only when its consumer exists:

  | Application | Policy | Key |
  |---|---|---|
  | `traen-deployer` (`73541b5b-…`) | `AllProductsFullAccess` | CI's, in GitHub secrets; minted and rotated by `scripts/infra/rotate_deployer_key.py` |
  | `traen-operator` (`54a1a33e-…`) | `AllProductsFullAccess` | Local `scw` profile `traen` (active), expires 2027-09-27 |
  | `traen-observer` (`4a95c51d-…`) | `AllProductsReadOnly` | For the cloud environment ([`cloud-sessions.md`](../../wiki/cloud-sessions.md)) |
- **State bucket** `traen-tfstate-8bbfed42`: private and versioned. Object Lock was added on
  2026-10-03 with a GOVERNANCE default retention of 30 days (SEC-008). Each state version is
  then kept for 30 days. Terraform's lock file still works under it: a release writes a
  delete marker.
- **The database and its roles.** `scripts/infra/bootstrap_db.py` creates the `traen` database
  and `traen_app` as `traen_owner` (`init`), re-grants after a restore (`grants`, which also runs
  `scripts/prod_readonly_role.sql` for `claude_readonly`) and prints every role's attributes
  (`posture`).
- **Secrets Terraform let go of** (2026-11-27, `moved.tf`): `REHEARSAL_DATABASE_URL` and
  `REHEARSAL_APP_DATABASE_URL` (the `traen_rehearsal` copy's) and `GITHUB_REPO` and
  `GITHUB_TOKEN`, read by nothing. They stay in Secret Manager, protected; deleting them
  (unprotect, then delete) is the owner's console click.

## Settings

Every setting is a variable in `variables.tf`, with its reason. Two to know:

- `app_image` is the image a resource is created with; after that the deploy pipeline owns
  every image (`ignore_changes`).
- `app_database_endpoint` (`private`) is the one switch: which database endpoint the app
  uses. The way back is `operations.md`, "Data".

## Running Terraform

```bash
bash infra/scaleway/tf.sh init
bash infra/scaleway/tf.sh plan
```

- **Credentials.** Locally, the active `scw` profile is `traen`, the operator key. In CI,
  `SCW_ACCESS_KEY` and `SCW_SECRET_KEY`, secrets of the `production` environment, hold the
  deployer key.
- **CI applies.** `infra.yml` plans and applies on `main` only (the deployer key is in the
  `production` environment, `main`'s alone); a PR is formatted, validated and tested by the merge
  gate's `terraform-valid` check; a nightly plan reports drift (`operations.md`, "Deploy and
  rollback"). The apply job runs only on a push, so when a merge's apply run fails, fix the cause
  and re-run that failed `infra` run: nothing else retries it.
- **`moved.tf` has done its work**: its apply ran on 2026-11-28, so its blocks change nothing
  now. It goes in the next change whose plan is read before it applies.
- **Plan guard.** CI runs `scripts/infra/plan_guard.py` on every plan before applying. It
  refuses any delete or replace of the database, registry, secrets or buckets. Those
  resources also carry `prevent_destroy`.
- **Plans contain secrets in cleartext.** Never upload or paste one. To read what a plan does
  without its values, keep only its address lines (the nightly drift job's summary does the
  same): `... tf.sh plan -no-color | grep -E '^ {1,2}# |^Plan:|^No changes'`.

## Runbooks

- **Restore after database loss**, the monthly restore drill and the failure behaviour:
  `operations.md` ("Data", "Failure behaviour").
- **The database's two endpoints**, moving the app to the private one in two stages, and the
  way back (a revert of the switch): `operations.md` ("Data").
- **The rehearsal and the cutover** from Fly.io and Neon (done 2026-10-04/06):
  `git show b5ff3d60:infra/scaleway/README.md`. Fly.io and Neon are retired and their code is
  gone; what is left of them is the owner's to remove
  ([`WORKLOG.md`](../../WORKLOG.md)).
