---
name: windows-gate
description: Run the test gate on the owner's Windows PC, in a Docker mirror of CI. Use when Smart App Control blocks the repository's Python there, or a test run on that PC is needed.
---

Smart App Control blocks the `.venv` Python on that PC at times, so the gate runs in an Ubuntu 24.04 container with
PostgreSQL 16 and libfaketime, one named container per session. Never touch the `traen-probe` container and never
run `docker ... prune`.

1. Commit, then clone that commit inside the container.
2. `uv sync --locked --extra dev`, then `bash scripts/dev_postgres.sh`.
3. `npm --prefix web ci && npm --prefix web run build`, then `python -m playwright install --with-deps chromium`.
4. Run the gate and read its own exit code, never through a pipe.

Under Git Bash set `PYTHONIOENCODING=utf-8`, and set `TZ` from PowerShell or in Python: Git Bash drops it before
`python.exe` starts.
