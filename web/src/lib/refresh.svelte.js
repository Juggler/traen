// The one "re-read the database" path for every freshness trigger: the
// pull-to-refresh gesture, returning to the app (tab visible / window focus /
// bfcache restore / back online), the date rolling over at midnight, and a
// completion toggle or a sync. The actual fetches are injected by App.svelte (it owns
// the snapshot state) — the same injection pattern api.js uses for the 401
// handler — so this module stays a plain runes store with no app imports. It also holds the
// pull-to-refresh gesture's math (PullToRefresh.svelte) and the return-to-app staleness gate.

export const PULL_THRESHOLD = 70; // damped px that arm the refresh on release
export const PULL_MAX = 110; // indicator saturates — the pull can't grow forever
export const DRAG_SLOP = 10; // finger movement before the gesture is classified
export const STALE_MS = 60_000; // return-to-app refetches only past this age

// Classify a touch drag once it clears the slop. Only a mostly-vertical,
// downward drag is a pull; anything else (the reel's horizontal swipes, normal
// upward scrolling) is rejected so the gesture never fights existing motion.
export function classifyDrag(dx, dy) {
  if (Math.abs(dx) < DRAG_SLOP && Math.abs(dy) < DRAG_SLOP) return "undecided";
  return dy > 0 && dy > Math.abs(dx) * 1.2 ? "pull" : "reject";
}

// Damped pull distance: the indicator moves at half finger speed and saturates,
// so the gesture feels physical rather than 1:1.
export function pullDistance(dy) {
  return Math.max(0, Math.min(PULL_MAX, dy * 0.5));
}

export function shouldTrigger(pull) {
  return pull >= PULL_THRESHOLD;
}

// Return-to-app gate: quick tab flips must not hammer the API.
export function isStale(lastAt, now, ttl = STALE_MS) {
  return now - lastAt >= ttl;
}

export const refresh = $state({
  refreshing: false,
  // When the data on screen was last (re)loaded. Seeded at module eval — the
  // page just loaded, so its data is as fresh as the bundle.
  lastAt: Date.now(),
});

let handler = null; // async () => void — set by App.svelte

export function setRefreshHandler(fn) {
  handler = fn;
}

// Re-entrancy: triggers often coincide (focus + visibilitychange fire together;
// a completion toggle can land mid-pull). One run at a time; a request during a
// run queues exactly one trailing re-run so no write-then-read is ever dropped.
//
// The guard is a plain `let`, NOT `refresh.refreshing`, and that is load-bearing.
// refreshNow() is called straight out of an $effect (App.svelte), so everything
// it reads before its first await is collected as a dependency of that effect.
// Reading the same signal the run then flips — true on entry, false in the
// finally — subscribed the effect to its own write: the trailing `false`
// re-triggered the effect, which started another run, without end. One
// completion toggle became an unbounded snapshot-refetch loop.
// `refresh.refreshing` stays reactive because the spinner reads it; only the
// re-entrancy test moved off it.
let running = false;
let queued = new Set();

// What a trigger re-reads, as App.svelte's handler takes it: the dashboard (the plan, the snapshot,
// the activities and session records beside them) and the state (/api/state: the check-ins). Every
// trigger reads both, a sync too: the activity a sync matches to a planned session changes which
// check-ins are asked (traen/interactions/schedule.py), and a sync that re-read the dashboard alone
// left Today's check-ins stale (an outside review).
export function refreshTargets(_trigger) {
  return ["dashboard", "state"];
}

export async function refreshNow(trigger = "full") {
  if (!handler) return;
  for (const target of refreshTargets(trigger)) queued.add(target);
  if (running) {
    return;
  }
  running = true;
  refresh.refreshing = true;
  // Restored if a pass fails: stamping `lastAt` up front must not let a
  // FAILED refresh present as fresh data, or a wake inside the staleness window
  // would decline to retry it. Before-and-after stamping is about the gate
  // during the run, not about pretending the run worked. A later pass of the
  // same run that read the failed targets again makes the data fresh after all:
  // `failed` holds the targets no pass has read since one failed.
  const previousAt = refresh.lastAt;
  const failed = new Set();
  try {
    do {
      const targets = [...queued];
      queued.clear();
      // Stamped BEFORE the await as well as after. `lastAt` gates staleness, and
      // stamping it only on completion left it reading "stale" for the whole 10 s
      // a refresh takes — so a second return-to-app trigger arriving during the
      // first one's own fetches still passed the gate. See maybeRefresh.
      refresh.lastAt = Date.now();
      try {
        await handler(targets);
        for (const target of targets) failed.delete(target);
      } catch {
        // A failed pass must not discard a write queued while it was running.
        for (const target of targets) failed.add(target);
      }
    } while (queued.size);
    refresh.lastAt = failed.size ? previousAt : Date.now();
  } finally {
    queued.clear();
    running = false;
    refresh.refreshing = false;
  }
}

// Staleness-gated variant for the return-to-app triggers, so quick tab flips
// don't refetch anything.
//
// A run already in flight is enough: it is fetching current data, so a second
// return-to-app trigger has nothing left to ask for. Returning here instead of
// falling through to refreshNow is what stops one tab switch costing two full
// passes — `focus` and `visibilitychange` both fire on a tab return (see
// wireAutoRefresh), the second set `queued`, and the do-while ran the whole
// refetch again. Measured on production 2026-09-01: 21 s of server work for one
// tab switch (b5ff3d60:wiki/overall-project/app-performance.md, root cause B1).
//
// An EXPLICIT refreshNow() — a completion toggle, a sync, a pull — still queues
// its trailing pass. Those follow a write, so they must re-read;
// a wake does not.
export function maybeRefresh() {
  if (running) return;
  if (isStale(refresh.lastAt, Date.now())) refreshNow("wake");
}

/** Whether a refresh pass is running right now. Exported for the tests that pin
 *  the re-entrancy rules above; nothing in the app reads it (the spinner reads
 *  `refresh.refreshing`, which is the reactive one). */
export function isRunning() {
  return running;
}

// Wire the browser's "the user came back" signals. Returns the cleanup, so a
// caller can mount it in an $effect.
export function wireAutoRefresh() {
  const onVisible = () => {
    if (document.visibilityState === "visible") maybeRefresh();
  };
  const onPageshow = (e) => {
    // iOS restores the page from the bfcache with state frozen at leave time.
    if (e.persisted) maybeRefresh();
  };
  const onWake = () => maybeRefresh();
  document.addEventListener("visibilitychange", onVisible);
  window.addEventListener("pageshow", onPageshow);
  window.addEventListener("focus", onWake);
  window.addEventListener("online", onWake);
  return () => {
    document.removeEventListener("visibilitychange", onVisible);
    window.removeEventListener("pageshow", onPageshow);
    window.removeEventListener("focus", onWake);
    window.removeEventListener("online", onWake);
  };
}
