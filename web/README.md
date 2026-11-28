# web — the traen app

The athlete's mobile-first app. Its navigation reaches **Today**, **Calendar**, **Plan**, **Stats**
and **Profile** (`src/lib/routes.js`), and from them **Session**, **Activity** and the activity list.
A Svelte 5 SPA (`web/src`) built by Vite to `web/dist` and served **single-origin by the traen app**
itself (`traen serve`, the FastAPI host), not a separate deploy. Its data comes from the REST API
(`/api/today`, `/api/snapshot`, `/api/state`, `/api/activities`, …); the app stores each page until
its data changes and rebuilds it when the data arrives (`traen/pages/cache.py`,
`traen/pages/rebuild.py`, and `wiki/architecture.md`). Login is **Google OAuth** (a signed session
cookie), limited to the closed circle of provisioned users, and each read is scoped to the athlete by
row-level security.

The same host serves `/mcp`, the traen plugin's server for the athlete's own Claude
(`traen/app/mcp/`); the SPA never calls it. What the athlete's Claude writes (a plan change, a
check-in) shows up here on the next read, and a push notification can announce it.

## Data freshness

The SPA re-reads the database through one central path (`src/lib/refresh.svelte.js`, fetches
injected by `App.svelte`): the phone's pull-to-refresh, returning to the app (visibility, focus,
bfcache restore, back online, behind a 60 s staleness gate), the midnight date rollover, a
completion toggle and the header sync control all trigger the same re-read. The sync control is
the only trigger that also pulls Garmin (`POST /api/sync`); a plain refresh never does.

## Build

Rebuild the SPA whenever `web/src` changes; the app serves the built output:

```bash
npm --prefix web ci             # once
npm --prefix web run build      # -> web/dist
```

`traen serve` mounts `web/dist` at `/` (with the SPA-route fallback) beside the REST API at
`/api/*`. Without `web/dist` (dev) the API and the login still work; only the SPA is missing.

## Run locally

```bash
npm --prefix web run build      # produce web/dist
traen serve                     # the SPA + /api on one origin, http://127.0.0.1:8000
```

In dev (`AUTH_MODE=dev`) the caller resolves from `DEV_SUBJECT`, so the dashboard works without
the Google handshake. In production (`AUTH_MODE=oauth`) set `GOOGLE_CLIENT_ID` /
`GOOGLE_CLIENT_SECRET`, `APP_BASE_URL` (HTTPS) and a real `SESSION_SECRET`; provision the allowed
emails with `traen users add <email>`. For a live-reload loop, `npm --prefix web run dev` serves
the SPA from Vite and proxies `/api`, `/me` and the login routes to `traen serve` on :8000
(`VITE_API_TARGET` overrides it).

## Tests

```bash
npm --prefix web test           # vitest: the unit suite, then the browser-compiled suite (jsdom)
```

The repository's gate (`python scripts/harness/check_repo.py`) runs this as `web-tests`. The
browser smoke in `tests/traen/e2e/` (pytest driving Playwright's chromium against a real app)
serves the **built** `web/dist`, so build first; the screen gallery is
`python -m pytest tests/traen/e2e -m gallery`. How a screen is designed and validated:
`wiki/ui-ux.md` and `testing.md` beside it.
