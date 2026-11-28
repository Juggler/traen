// meta-relay — traen's route to Meta's Model API, placed from North America (m002 D-014).
//
// From Scaleway's network Meta withholds Muse Spark for hours at a time: on 2026-10-05 every
// request from Paris (10:00–12:30 UTC) and from Amsterdam was answered 404 `model_not_found`,
// while the same calls placed from eastern North America through this design were served
// (17 of 18 that evening, against 15 of 18 direct and 0 in the blackout). So traen sends its
// Meta calls here: the Worker checks the gate key and hands the request to a Durable Object
// pinned to eastern North America, which places it with Meta and streams the answer back as is.
//
// What passes: POST /v1/responses only — the one path traen's Responses driver calls. Meta's
// key rides in Authorization from the caller and is never stored. Nothing is logged
// (observability is off) or cached. Client-address headers are dropped before the call leaves.
//
// Secret (`wrangler secret put RELAY_KEY`): the gate key — Terraform generates it as
// META_RELAY_KEY in Scaleway's Secret Manager (infra/scaleway/meta_relay.tf); this Worker holds
// a copy. Rotating it means a new version there and the same put here.
import { DurableObject } from "cloudflare:workers";

const PATHS = new Set(["/v1/responses"]);
const DROP = ["x-relay-key", "host", "cf-connecting-ip", "x-forwarded-for", "x-real-ip", "true-client-ip"];
const LOCATION = "enam"; // Cloudflare's location hint for eastern North America

export class MetaRelay extends DurableObject {
  async fetch(request) {
    const url = new URL(request.url);
    const headers = new Headers(request.headers);
    for (const name of DROP) headers.delete(name);
    try {
      return await fetch("https://api.meta.ai" + url.pathname, { method: request.method, headers, body: request.body });
    } catch (err) {
      const message = String(err).slice(0, 200);
      return Response.json({ error: { code: "relay_upstream_unreachable", message } }, { status: 502 });
    }
  }
}

function gateOpen(request, env) {
  const enc = new TextEncoder();
  const got = enc.encode(request.headers.get("x-relay-key") || "");
  const want = enc.encode(env.RELAY_KEY || "");
  return want.byteLength > 0 && got.byteLength === want.byteLength && crypto.subtle.timingSafeEqual(got, want);
}

export default {
  async fetch(request, env) {
    if (!gateOpen(request, env)) return new Response("forbidden", { status: 403 });
    const url = new URL(request.url);
    if (request.method !== "POST" || !PATHS.has(url.pathname)) return new Response("not found", { status: 404 });
    const relay = env.RELAY.get(env.RELAY.idFromName(LOCATION), { locationHint: LOCATION });
    return relay.fetch(request);
  },
};
