// Garmin token freshener: trades an athlete's Personal API key for its 24-hour access token from
// Cloudflare's network, for traen's server (WORKLOG D290).
//
// Since 2026-12-04 Garmin's token endpoint answers an empty HTTP 500 to many datacenter addresses
// while a home connection still gets a token, and a token got elsewhere still reads data from the
// server; Scaleway's fr-par egress joined them on 2026-12-16. Garmin is Cloudflare-fronted and
// answered this Worker's network when traen's server no longer was. So the app sends the key here
// (traen/garmin/personal_api.py, exchange_token) and keeps every data call to itself.
//
// Stateless: it stores and logs nothing. It answers Garmin's own status and body, so a 401 still
// means "the key is refused". The key passes through Cloudflare either way, since Garmin's endpoint
// is behind Cloudflare too.
//
// Route (Bearer FRESHENER_KEY: the Scaleway secret of that name, set here with `wrangler secret put`):
//   POST /token   header X-Garmin-Key: <the athlete's Personal API key>

const TOKEN_URL =
  "https://personal.connectapi.garmin.com/personalapitoken-service/personal-api/personal-api-key/token";

const timingSafeEqual = (a, b) => {
  const enc = new TextEncoder();
  const ab = enc.encode(a);
  const bb = enc.encode(b);
  if (ab.byteLength !== bb.byteLength) return false;
  return crypto.subtle.timingSafeEqual(ab, bb);
};

const plain = (body, status) =>
  new Response(body, { status, headers: { "content-type": "text/plain", "cache-control": "no-store" } });

export default {
  async fetch(request, env) {
    const auth = request.headers.get("authorization") ?? "";
    const bearer = auth.startsWith("Bearer ") ? auth.slice(7) : "";
    // 403, not 401: a 401 from this route means Garmin refused the key.
    if (!env.FRESHENER_KEY || !bearer || !timingSafeEqual(bearer, env.FRESHENER_KEY)) return plain("forbidden", 403);
    if (new URL(request.url).pathname !== "/token") return plain("not found", 404);
    if (request.method !== "POST") return plain("method not allowed", 405);
    const key = (request.headers.get("x-garmin-key") ?? "").trim();
    if (!key) return plain("no key", 400);
    let garmin;
    try {
      garmin = await fetch(TOKEN_URL, {
        method: "POST",
        headers: { Accept: "*/*", Authorization: `ApiKey ${key}` },
        signal: AbortSignal.timeout(30000),
      });
    } catch (e) {
      return plain(`garmin unreachable: ${e.name}`, 504);
    }
    return plain(await garmin.text(), garmin.status);
  },
};
