# The response-time budget

The canonical budget per endpoint, in request telemetry `duration_ms` (ASGI request entry to response
headers). `check_request_budget.py` beside this file reads the table, and its `ROUTES` name the same
rows. A `deferred` cell (an owner ruling, 2026-09-06) is accepted, not met: the checker reports it
`DEFER`, the cold budget still gates, and deferring a new cell is the owner's decision (`DEFERRALS`).

**Capturing and checking a window.** From one deployed candidate, capture a cold load and the warm
traffic after it (`python scripts/ops/scw_logs.py --container --since 1h > raw.log`); record the
image, commit, UTC windows and whether the process was new. Split it into cold and warm windows,
run `sanitize_capture.py` on each (keep only sanitised output: raw lines carry client IPs), read its
missing-routes line before keeping a window (an absent sample is `FAIL n=0`), then
`check_request_budget.py --cold cold.jsonl --warm warm.jsonl` (`--route` scopes it, `--min-samples`
raises the floor). The browser's `/api/activity/{activity_key}` is the server's `/api/activity/{key}`.
On the one-vCPU threadpool a duration includes waiting on sibling requests.

| Endpoint | Warm ms | Cold ms |
|---|---|---|
| `GET /api/today` | 4000 | 8000 |
| `GET /api/snapshot` | deferred | 3000 |
| `GET /api/state` | 300 | 1000 |
| `POST /api/seen` | 300 | 500 |
| `GET /api/plan/sessions/{session_id}` | 1500 | 3000 |
| `GET /api/plan/weeks` | 10000 | 12000 |
| `GET /api/plan/grid` | 10000 | 12000 |
| `GET /api/activity/{key}` | 1500 | 3000 |
| `GET /api/plan` | 1500 | 3000 |
| `GET /api/memory` | 1500 | 3000 |
