// Garmin token freshener — the routine, multi-user refresh of every athlete's
// Garmin OAuth token (step 6c).
//
// Cron (00/08/16 UTC): GET the refresh set from the traen app
// (/internal/garmin/refresh-set), run the diauth refresh grant from Cloudflare
// egress for each athlete (Garmin's token endpoint answers Cloudflare's network
// but not a datacenter IP — checked 2026-07-03 by the garmin-egress-probe spike, since retired — `git show
// c5fd76d8`), and POST the rotated tokens back.
// The app owns Postgres + the Fernet encryption; this Worker is a stateless
// egress relay — it holds no DB credential and no encryption key. R2 is retired.
//
// The ~yearly interactive re-mint per user still happens via `traen garmin
// onboard <subject>` (MFA + residential IP), which writes the fresh token into
// Postgres; the next cron fire continues that lineage.
//
// Env: APP_URL (traen app base), FRESHENER_KEY (shared Bearer secret, presented
// to the app AND required on this Worker's own /status,/refresh routes).
//
// Routes (Bearer FRESHENER_KEY):
//   GET  /status            last-run summary (never token material)
//   POST /refresh           run a refresh cycle now

const DI_TOKEN_URL = "https://diauth.garmin.com/di-oauth2-service/oauth/token";

// garminconnect's _native_headers() at the version uv.lock pins, verbatim, so the Worker's
// requests are byte-identical to what the app sends (tests/traen/scripts/test_freshener_worker.py
// holds the two equal).
const NATIVE_HEADERS = {
  "User-Agent": "GCM-Android-5.23",
  "X-Garmin-User-Agent":
    "com.garmin.android.apps.connectmobile/5.23; ; Google/sdk_gphone64_arm64/google; Android/33; Dalvik/2.1.0",
  "X-Garmin-Paired-App-Version": "10861",
  "X-Garmin-Client-Platform": "Android",
  "X-App-Ver": "10861",
  "X-Lang": "en",
  "X-GCExperience": "GC5",
  "Accept-Language": "en-US,en;q=0.9",
};

const jwtClaims = (token) => {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(payload));
  } catch {
    return {};
  }
};

const timingSafeEqual = (a, b) => {
  const enc = new TextEncoder();
  const ab = enc.encode(a);
  const bb = enc.encode(b);
  if (ab.byteLength !== bb.byteLength) return false;
  return crypto.subtle.timingSafeEqual(ab, bb);
};

const refreshGrant = (clientId, refreshToken) =>
  fetch(DI_TOKEN_URL, {
    method: "POST",
    headers: {
      ...NATIVE_HEADERS,
      Authorization: "Basic " + btoa(`${clientId}:`),
      Accept: "application/json",
      "Content-Type": "application/x-www-form-urlencoded",
      "Cache-Control": "no-cache",
    },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      client_id: clientId,
      refresh_token: refreshToken,
    }),
    signal: AbortSignal.timeout(15000),
  });

// The write-back's waits before each attempt. It carries refresh tokens Garmin has already
// rotated, so a write-back lost leaves every athlete's stored one dead until they onboard again:
// a network error or a 5xx (the app's container rolling in a deploy) is asked again, and the
// app's apply is idempotent. A 4xx would answer the same again.
const APPLY_WAITS_MS = [0, 15000, 45000, 90000];

// Refresh one athlete's token via the diauth grant. Returns the rotated item, or
// an {athlete_id, error} on failure (one bad lineage must not sink the batch: the app takes
// the rotated set as one list, each item four strings, so one item missing a token would
// refuse them all).
async function refreshOne(item) {
  let r;
  try {
    r = await refreshGrant(item.di_client_id, item.di_refresh_token);
  } catch (e) {
    return { athlete_id: item.athlete_id, error: `network: ${e.name}` };
  }
  if (!r.ok) {
    const body = (await r.text()).slice(0, 200);
    const dead = r.status === 400 && body.includes("invalid_grant");
    return { athlete_id: item.athlete_id, error: dead ? "invalid_grant" : `http_${r.status}` };
  }
  let data;
  try {
    data = await r.json();
  } catch (e) {
    return { athlete_id: item.athlete_id, error: `bad_response: ${e}` };
  }
  const fresh = data?.refresh_token ?? item.di_refresh_token;
  if (typeof data?.access_token !== "string" || typeof fresh !== "string") {
    return { athlete_id: item.athlete_id, error: "bad_response: no access or refresh token" };
  }
  const claimed = jwtClaims(data.access_token).client_id;
  return {
    athlete_id: item.athlete_id,
    di_token: data.access_token,
    di_refresh_token: fresh,
    di_client_id: typeof claimed === "string" ? claimed : item.di_client_id,
  };
}

// POST the rotated set back, asking again as APPLY_WAITS_MS says. Returns null once the app
// took it, else the last failure.
async function applyRotated(env, auth, rotated) {
  let last = null;
  for (const wait of APPLY_WAITS_MS) {
    if (wait) await new Promise((resolve) => setTimeout(resolve, wait));
    try {
      const res = await fetch(`${env.APP_URL}/internal/garmin/refresh-set`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify(rotated),
        signal: AbortSignal.timeout(30000),
      });
      if (res.ok) return null;
      last = `apply POST http_${res.status}`;
      if (res.status < 500) return last;
    } catch (e) {
      last = `apply POST ${e.name}`;
    }
  }
  return last;
}

// One full cycle: pull the set from the app, refresh each, push the rotated set
// back. Never throws; returns a summary.
async function runRefresh(env, { trigger }) {
  const now = new Date().toISOString();
  const summary = { trigger, updated_at: now, total: 0, refreshed: 0, errors: [] };
  const auth = { Authorization: `Bearer ${env.FRESHENER_KEY}` };

  let items;
  try {
    const res = await fetch(`${env.APP_URL}/internal/garmin/refresh-set`, { headers: auth });
    if (!res.ok) {
      summary.errors.push(`refresh-set GET http_${res.status}`);
      console.log(JSON.stringify({ evt: "freshener", ...summary }));
      return summary;
    }
    items = (await res.json()).items ?? [];
  } catch (e) {
    summary.errors.push(`refresh-set GET ${e.name}`);
    console.log(JSON.stringify({ evt: "freshener", ...summary }));
    return summary;
  }

  summary.total = items.length;
  const rotated = [];
  for (const item of items) {
    const out = await refreshOne(item);
    if (out.error) summary.errors.push(`${out.athlete_id}: ${out.error}`);
    else rotated.push(out);
  }
  summary.refreshed = rotated.length;

  if (rotated.length) {
    const failed = await applyRotated(env, auth, rotated);
    if (failed) summary.errors.push(failed);
  }

  console.log(JSON.stringify({ evt: "freshener", ...summary }));
  return summary;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const auth = request.headers.get("authorization") ?? "";
    const key = auth.startsWith("Bearer ") ? auth.slice(7) : "";
    if (!env.FRESHENER_KEY || !key || !timingSafeEqual(key, env.FRESHENER_KEY)) {
      return new Response("unauthorized", { status: 401 });
    }
    if (request.method === "POST" && url.pathname === "/refresh") {
      const summary = await runRefresh(env, { trigger: "manual" });
      return Response.json(summary, { headers: { "cache-control": "no-store" } });
    }
    if (request.method === "GET" && url.pathname === "/status") {
      // Stateless relay: report reachability, not stored token state.
      return Response.json(
        { now: new Date().toISOString(), app: env.APP_URL },
        { headers: { "cache-control": "no-store" } },
      );
    }
    return new Response("not found", { status: 404 });
  },

  async scheduled(controller, env, _ctx) {
    await runRefresh(env, { trigger: "cron" });
  },
};
