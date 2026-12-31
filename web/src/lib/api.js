// The one fetch wrapper for every API call.
//
// - Absolute paths: relative "api/…" URLs resolve against the document path, so
//   any non-root path (the SPA fallback serves index.html for e.g. /stats/)
//   silently fetched HTML instead of JSON. apiFetch normalizes to "/…".
// - Central 401: a mid-session cookie expiry drops the app to the signed-out
//   state (the sign-in screen) instead of leaving stale views, cryptic
//   "HTTP 401" strings, and silently rolled-back toggles per store.
// - Timeout + one retry: a request can reach the Scaleway proxy while its
//   container is restarting or temporarily unavailable. Without a timeout those requests hung forever (the
//   "it froze" reports); without a retry a single transient failure was a lost
//   save. Both are handled here so no call site has to remember.
//
// The 401 handler is injected (auth.svelte.js registers signedOut) so this
// module stays plain JS — no runes import, unit-testable without the compiler.
import { requestStarted } from "./navigationTiming.js";

let onUnauthorized = () => {};

export function setUnauthorizedHandler(fn) {
  onUnauthorized = fn;
}

// The default for ordinary CRUD, which should answer in well under a second.
// Set high enough that temporary server contention still lands,
// low enough that a dead one surfaces as an error rather than a spinner that
// never resolves. The genuinely long endpoints do NOT ride this default — they
// pass their own `timeout` at the call site (the snapshot's rebuild, the Garmin sync's live
// round trip and the swim parse's model call). A single global value could only be wrong for
// one group or the other.
export const DEFAULT_TIMEOUT_MS = 30000;

// Statuses worth one more attempt: proxy or upstream availability failures,
// including a deploy/restart window. A 5xx
// from the app itself (500) is NOT retried — the request reached the app and
// failed there, so a retry just runs the failing code twice.
const RETRY_STATUSES = new Set([502, 503, 504]);
const RETRY_DELAY_MS = 400;

// Methods safe to replay. GET/HEAD are read-only; PUT and DELETE are idempotent
// by HTTP contract, but they are NOT retried by default because "idempotent" is
// a claim about the endpoint, not the verb — a call site opts in with
// `retry: true` once its handler is known to set a target state rather than
// append. POST is never retried by default: `POST /comments` appends, so a
// replay after a response we simply failed to read would double-post.
const SAFE_METHODS = new Set(["GET", "HEAD"]);

/** A request that exceeded its timeout. Distinguishable from a caller abort. */
export class TimeoutError extends Error {
  constructor(ms) {
    super(`the server did not respond within ${Math.round(ms / 1000)}s`);
    this.name = "TimeoutError";
  }
}

/** A request that never reached the server (DNS, refused, dropped mid-flight).
 *
 *  Exists to replace the browser's opaque "TypeError: Load failed", which is
 *  what an athlete saw when a machine went away mid-request and which says
 *  nothing about whether their data was saved.
 */
export class NetworkError extends Error {
  constructor(cause) {
    super("could not reach the server — it may be restarting");
    this.name = "NetworkError";
    this.cause = cause;
  }
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Derive the signal to hand fetch: ours, linked to the caller's when it gives one.
 * Every request has a timeout (the coach chat's stream, the one request that took
 * none, went with the chat).
 *
 * Built by hand rather than with AbortSignal.any so the behaviour is identical
 * everywhere the dashboard runs and is directly testable. Returns a `cleanup`
 * that MUST run in a finally — otherwise the timer keeps the request's closure
 * alive and the caller's signal keeps a listener for every request it rode.
 */
function linkedSignal(callerSignal, timeoutMs) {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onCallerAbort = () => controller.abort();
  if (callerSignal) {
    if (callerSignal.aborted) controller.abort();
    else callerSignal.addEventListener("abort", onCallerAbort);
  }
  return {
    signal: controller.signal,
    cleanup: () => {
      clearTimeout(timer);
      callerSignal?.removeEventListener("abort", onCallerAbort);
    },
    timedOut: () => timedOut,
  };
}

/**
 * fetch + absolute path + central 401 + timeout + at most one retry.
 *
 * Options beyond fetch's own:
 * @param {number} opts.timeout ms before giving up (default DEFAULT_TIMEOUT_MS).
 * @param {boolean} opts.retry force retry on/off. Default: on for GET/HEAD.
 *   Set true on a write whose handler is idempotent (see SAFE_METHODS).
 * @param {(res: Response) => Promise<any>} opts.read reads the body under the same timeout and
 *   abort, and its result is returned instead of the Response. A caller that reads a body passes
 *   it: the body arrives after the headers and can stall on its own.
 */
export async function apiFetch(path, opts = {}) {
  const { timeout = DEFAULT_TIMEOUT_MS, retry, signal, read, ...init } = opts;
  const url = path.startsWith("/") ? path : "/" + path;
  const method = (init.method ?? "GET").toUpperCase();
  const mayRetry = retry ?? SAFE_METHODS.has(method);

  let attempt = 0;
  for (;;) {
    const link = linkedSignal(signal, timeout);
    try {
      let res;
      try {
        res = await fetch(url, { ...init, signal: link.signal });
      } catch (e) {
        // The caller aborted (navigated away).
        // Their intent, not a failure — surface it untouched and never retry.
        if (signal?.aborted) throw e;
        if (link.timedOut()) {
          // Deliberately NOT retried: the server is slow or wedged rather than
          // absent, and a second attempt would double the wait before the athlete
          // learns anything. Bounded failure beats an unbounded one.
          throw new TimeoutError(timeout);
        }
        // Anything else reaching here is a transport failure — fetch rejects with
        // a bare TypeError for a refused or dropped connection, which is the
        // deploy window this retry exists for.
        if (mayRetry && attempt === 0) {
          attempt += 1;
          await sleep(RETRY_DELAY_MS);
          continue;
        }
        throw new NetworkError(e);
      }
      if (res.status === 401) onUnauthorized();
      if (mayRetry && attempt === 0 && RETRY_STATUSES.has(res.status)) {
        attempt += 1;
        // Release the proxy's error body — nothing reads it, and an unread
        // stream holds the connection until GC.
        res.body?.cancel().catch(() => {});
        await sleep(RETRY_DELAY_MS);
        continue;
      }
      if (!read) return res;
      // The body is read before the timer and the caller's listener are released. An abort wins
      // even over a reader that swallows its own failure (the sync's tolerant parse).
      let value, failure, failed = false;
      try { value = await read(res); } catch (e) { failure = e; failed = true; }
      if (signal?.aborted) throw failed ? failure : (signal.reason ?? new DOMException("Aborted", "AbortError"));
      if (link.timedOut()) throw new TimeoutError(timeout);
      if (failed) throw failure instanceof TypeError ? new NetworkError(failure) : failure;
      return value;
    } finally {
      link.cleanup();
    }
  }
}

// Parse a response as JSON, throwing the server's error detail (or "HTTP n")
// on a non-2xx status. The one error shape for every standard endpoint.
// An error body may be anything (a proxy's HTML page), so it is read tolerantly. A 2xx must
// carry whole JSON: a cut-off answer is an error, never an empty success. A 204 or 205 has no
// body by definition (the app's are /api/seen and a device's DELETE, both read by apiFetch).
export async function jsonOrError(res) {
  if (!res.ok) throw new HttpError(res.status, await res.json().catch(() => ({})));
  if (res.status === 204 || res.status === 205) return {};
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new MalformedResponseError(res.status);
  }
}

/** A success whose body is not whole JSON (cut off mid-way, or empty). */
export class MalformedResponseError extends Error {
  constructor(status) {
    super("the server's answer was cut off or malformed");
    this.name = "MalformedResponseError";
    this.status = status;
  }
}

// Startup recovers identity from a failed Today computation without false sign-out.
export class HttpError extends Error {
  constructor(status, data = {}) {
    // A refusal's detail is its sentence, or an object that carries it (`{code, message}`).
    const detail = data.detail && typeof data.detail === "object" ? data.detail.message : data.detail;
    super(detail ?? data.error ?? "HTTP " + status);
    this.name = "HttpError";
    this.status = status;
    this.data = data;
  }
}

/** The code of a write body holding a character Postgres cannot store (traen/schemas/storable.py). */
export const UNSTORABLE = "UNSTORABLE";

/**
 * Who a failed request blames, in one sentence, judged by the error's status (HttpError) and a
 * refusal's code (its body's `code`, traen/app/refusals.py), never its words: a 5xx is the server's;
 * another error status (a 4xx) is an answer, so the request reached the server and it refused it;
 * anything else (no answer, a timeout, an answer cut off, which carries its 2xx) is the connection.
 * One refusal is said apart, since trying again cannot help: UNSTORABLE. LoadError, Suggest's send
 * and the shoe and goal forms (`writeError`) say it this one way.
 */
export function failureLine(error) {
  const status = Number(error?.status);
  const unstorable = status === 422 && error?.data?.code === UNSTORABLE;
  return status >= 500 ? "The server didn’t answer as it should. Try again in a moment."
    : unstorable ? "The text holds a character that can’t be saved. Retype it and try again."
    : status >= 400 ? "The server refused this request."
    : "Check your connection and try again.";
}

/**
 * The sentence of a write that did not land: the fields a 422 names, else a refusal's own sentence (a
 * 4xx whose detail is one), else what `failureLine` says (a 422 of the whole body, `loc`
 * `["body"]`, which names no field; a 5xx; no answer).
 */
export function writeError(e) {
  const detail = e?.data?.detail;
  const named = (d) => (Array.isArray(d?.loc) && d.loc.length > 1 ? d.loc[d.loc.length - 1] : null);
  const fields = Array.isArray(detail) ? detail.map(named).filter((f) => typeof f === "string") : [];
  if (fields.length) return `Check ${fields.join(", ").replaceAll("_", " ")}.`;
  const status = Number(e?.status);
  return status >= 400 && status < 500 && typeof detail === "string" && detail ? detail : failureLine(e);
}

// apiFetch + jsonOrError in one call — the default way to hit a JSON endpoint.
// Use bare apiFetch only when a caller branches on specific statuses (sync)
// or doesn't consume a body.
// A write the server answered 2xx is taken even when its body cannot be read (cut off, stalled):
// it resolves with no data, and the next read reconciles. A read stays strict.
export async function fetchJson(path, opts = {}) {
  const measured = requestStarted(path);
  const write = !SAFE_METHODS.has((opts.method ?? "GET").toUpperCase());
  let response;
  try {
    return await apiFetch(path, { ...opts, read: (res) => { response = res; return jsonOrError(res); } });
  } catch (e) {
    if (write && response?.ok && !opts.signal?.aborted) return {};
    throw e;
  } finally {
    measured(response);
  }
}

/** Send one JSON body whose handler changes nothing the second time, so a write whose answer was lost goes out once more. */
export const writeJson = (path, method, body) => fetchJson(path, {
  method, headers: { "content-type": "application/json" }, body: JSON.stringify(body), retry: true,
});
