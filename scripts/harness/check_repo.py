"""The repository's single quality gate: ruff, the test suites and the architecture guards.

`python scripts/harness/check_repo.py --help` prints the flags (`gate._parser`, the one usage text).
The full tier (CI's `repo harness` job, the only job that runs the suite) adds the pytest
suite against Postgres, the dashboard's vitest suite (`web-tests`) and `terraform-valid` to
what `--fast` runs; `.githooks/pre-push` runs `--fast` before a push to `main`. The merge
gate in `auto-merge.yml` runs `--only alembic-single-head`, with nothing but `alembic`
installed, so every import at module level in `scripts/harness/` is from the standard library.

The cheap checks run first and the full tier last, and each verdict prints as its check
finishes (`[PASS] id (0.4s)`); the closing summary names the failures again and the slowest
checks. One job can run `--skip pytest` while others run `--only pytest`.

This file is only the entry point. The checks live in the modules beside it, each imported as
`scripts.harness.<module>`. A check is a `check_<name>() -> CheckResult` function, in the
module its subject belongs to, whose docstring says the rule as the code enforces it, why, how
to fix a failure and at most one dated incident. Register it in `gate.REGISTRY` (tier `full`
only when it needs Postgres, Node or the network). Its tests are one plant it fails and one
near-miss it passes, more only for a cited incident: in a `tmp_path` tree when the check takes a
`root`, else in the `scratch_tree` copy (`tests/traen/conftest.py`). The gate runs every check on
the real tree, so no test does. A rule a plain test can state (a table held to an enum) is a test.
"""

import sys
from pathlib import Path

# Python puts this file's folder first on sys.path; a module beside it must never load
# under a bare name as well, so the folder goes and the repository root comes first.
_HERE = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
sys.path.insert(0, str(_HERE.parents[1]))

from scripts.harness.gate import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
