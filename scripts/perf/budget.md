# The response-time budget

The canonical budget per endpoint, in request telemetry `duration_ms` (ASGI request entry to response
headers). `check_request_budget.py` beside this file reads the table; what the cells mean, `deferred`
included, and how to capture and check a window: [operations](../../wiki/operations.md#app-responsiveness).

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
