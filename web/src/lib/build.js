// A phone keeps traen open for days, and a page open across a deploy runs the build it loaded:
// a new screen or card stays invisible until the athlete thinks to reload (the Garmin card,
// 2026-12-09). So when the athlete comes back to the app, at most every BUILD_CHECK_MS, it reads
// the shell afresh and compares the entry script it names with the one this page runs; when a
// new build is live it reloads, unless the athlete has typed something a reload would lose (the
// check then waits for the next return). The server serves the shell `no-cache` for a fresh load
// (traen/app/server.py, SHELL_CACHE_CONTROL); this covers the page that never reloaded.

export const BUILD_CHECK_MS = 5 * 60_000;

// The entry script Vite writes into the built shell: `<script type="module" crossorigin src="/assets/index-….js">`.
const ENTRY = /<script\b[^>]*\bsrc="(\/assets\/[^"]+\.js)"/;
// The fields a person types into; a date or a checkbox holds no typing a reload would lose.
const TYPED = new Set(["text", "password", "search", "email", "url", "tel", "number"]);

/** The entry script a shell's HTML names, or null. */
export function entryOf(html) {
  return ENTRY.exec(html ?? "")?.[1] ?? null;
}

/** The entry script this page runs, or null in development, where Vite serves the source. */
export function runningEntry(doc = document) {
  const script = doc.querySelector('script[type="module"][src*="/assets/"]');
  return script ? new URL(script.src, doc.baseURI).pathname : null;
}

/** Whether a field on the page holds text the athlete typed. */
export function typing(doc = document) {
  return [...doc.querySelectorAll("textarea, input")].some(
    (el) => (el.tagName === "TEXTAREA" || TYPED.has(el.type)) && el.value.trim() !== "",
  );
}

/** Whether the live shell names another entry script than the one this page runs. */
export async function newBuildLive({ fetchFn = fetch, doc = document } = {}) {
  const running = runningEntry(doc);
  if (!running) return false;
  const response = await fetchFn("/", { cache: "no-store", credentials: "same-origin" });
  if (!response.ok) return false;
  const live = entryOf(await response.text());
  return live !== null && live !== running;
}

/** Check on the "came back" signals refresh.svelte.js listens to. Returns the cleanup, for an $effect. */
export function wireBuildCheck({
  reload = () => location.reload(), now = Date.now, doc = document, win = window, fetchFn = fetch,
} = {}) {
  let last = now(); // the page just loaded: its build is the live one
  let checking = false;
  const check = async () => {
    if (doc.visibilityState !== "visible" || checking || now() - last < BUILD_CHECK_MS) return;
    checking = true;
    last = now();
    try {
      if ((await newBuildLive({ fetchFn, doc })) && !typing(doc)) reload();
    } catch {
      // Offline or a failed read: the next return asks again.
    } finally {
      checking = false;
    }
  };
  const onPageshow = (e) => (e.persisted ? check() : undefined);
  doc.addEventListener("visibilitychange", check);
  win.addEventListener("pageshow", onPageshow);
  win.addEventListener("focus", check);
  return () => {
    doc.removeEventListener("visibilitychange", check);
    win.removeEventListener("pageshow", onPageshow);
    win.removeEventListener("focus", check);
  };
}
