"""The repository paths every check reads, in one module.

`ROOT` is the checkout; the others are derived from it. Every harness module imports this
one as `from scripts.harness import paths as _paths` (several checks name a local `paths`)
and reads `_paths.ROOT` at call time, never `from scripts.harness.paths import ROOT`, so the
`scratch_tree` fixture (`tests/traen/conftest.py`) points every check at a private copy by
rebasing this one module.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRAEN = ROOT / "traen"


#: The Scaleway Terraform: the app, the Jobs and the secrets each receives.
SCALEWAY = ROOT / "infra" / "scaleway"
#: The Scaleway Jobs that run cron/run.sh's slots (m002, ARCH-003): the slot table lives in
#: the ``scheduled_jobs`` local, one row per Job, each key a literal (``job-schedule-lockstep``).
JOBS_TF = SCALEWAY / "jobs.tf"
#: Which runtime receives which Secret Manager secret: the ``runtime_secrets`` local, one row
#: per runtime, in a shape the `runtime-secrets` check reads.
SECRETS_TF = SCALEWAY / "secrets.tf"


#: The product wiki: a tree of page folders, each holding README.md (`scripts/productmap`).
PRODUCT_WIKI = ROOT / "wiki" / "product"


#: The Cloudflare Worker that rotates every athlete's Garmin token, on UTC crons.
FRESHENER_WRANGLER = ROOT / "infra" / "garmin-token-freshener" / "wrangler.jsonc"


#: The dated findings on how agents are built and used here (`research-scout` returns its entries).
AGENT_PATTERNS = ROOT / "wiki" / "agent-patterns.md"


#: The working document every session reads at start (`AGENTS.md`, "Start here").
WORKLOG = ROOT / "WORKLOG.md"
