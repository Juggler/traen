<script>
  // Pull-to-refresh for the phone layout, where the document itself scrolls
  // (desktop scrolls .content internally and has the header sync control, so
  // the gesture is phone-only). The listeners are passive and never call
  // preventDefault: iOS's native rubber band stays, and the indicator simply
  // rides above it — no scroll hijacking, no jank.
  //
  // A pull re-reads the database (snapshot + today's interactions) via the
  // central refresh path. It deliberately does NOT start a Garmin sync — that
  // stays on the explicit header control.
  import { PULL_THRESHOLD, classifyDrag, pullDistance, refresh, refreshNow, shouldTrigger } from "../refresh.svelte.js";

  // Guarded for a render with no window; the app and its tests (jsdom) always have one.
  const mq =
    typeof window !== "undefined" ? window.matchMedia("(max-width: 720px)") : { matches: false };

  let pull = $state(0);
  let released = $state(false); // pulled past the threshold and let go
  let startX = 0;
  let startY = 0;
  let phase = "idle"; // idle | undecided | pull — gesture bookkeeping, not UI state

  // The spinner runs from release until the refresh settles; the queue inside
  // refreshNow means this also covers a pull that landed mid-refresh.
  const spinning = $derived(released && refresh.refreshing);
  $effect(() => {
    if (!refresh.refreshing) released = false;
  });

  const progress = $derived(Math.min(1, pull / PULL_THRESHOLD));
  const visible = $derived(spinning || pull > 6);

  // Start only at the true top: the document at 0 (iOS reports negative while
  // rubber-banding) and no scrolled ancestor under the finger — so a list
  // that's mid-scroll can never false-trigger the gesture.
  function atTop(target) {
    if ((document.scrollingElement?.scrollTop ?? 0) > 1) return false;
    for (let el = target; el && el !== document.documentElement; el = el.parentElement) {
      if (el.scrollTop > 1) return false;
    }
    return true;
  }

  function onStart(e) {
    if (!mq.matches || e.touches.length !== 1 || !atTop(e.target)) return;
    startX = e.touches[0].clientX;
    startY = e.touches[0].clientY;
    phase = "undecided";
    pull = 0;
  }

  function onMove(e) {
    if (phase === "idle") return;
    if (e.touches.length !== 1) {
      phase = "idle";
      pull = 0;
      return;
    }
    const dx = e.touches[0].clientX - startX;
    const dy = e.touches[0].clientY - startY;
    if (phase === "undecided") {
      const kind = classifyDrag(dx, dy);
      if (kind === "reject") {
        phase = "idle";
        return;
      }
      if (kind === "pull") phase = "pull";
    }
    if (phase === "pull") pull = pullDistance(dy);
  }

  function onEnd() {
    const fired = phase === "pull" && shouldTrigger(pull);
    phase = "idle";
    pull = 0;
    if (fired) {
      released = true;
      refreshNow();
    }
  }

  $effect(() => {
    window.addEventListener("touchstart", onStart, { passive: true });
    window.addEventListener("touchmove", onMove, { passive: true });
    window.addEventListener("touchend", onEnd, { passive: true });
    window.addEventListener("touchcancel", onEnd, { passive: true });
    return () => {
      window.removeEventListener("touchstart", onStart);
      window.removeEventListener("touchmove", onMove);
      window.removeEventListener("touchend", onEnd);
      window.removeEventListener("touchcancel", onEnd);
    };
  });
</script>

{#if visible}
  <div
    class="ptr"
    role="status"
    style:opacity={spinning ? 1 : progress}
    style:transform={`translateX(-50%) translateY(${spinning ? 10 : progress * 10}px) scale(${spinning ? 1 : 0.7 + 0.3 * progress})`}
  >
    <svg
      class="icon"
      class:spin={spinning}
      style:rotate={spinning ? undefined : `${progress * 270}deg`}
      viewBox="0 0 16 16"
      width="14"
      height="14"
      aria-hidden="true"
    >
      <path
        d="M13.65 8a5.65 5.65 0 1 1-1.78-4.11"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
      />
      <path d="M13.9 1.4v2.9H11" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" />
    </svg>
    {#if spinning}<span class="sr">Refreshing…</span>{/if}
  </div>
{/if}

<style>
  /* Quiet chrome in the house style: a white hairline pill, monochrome ink.
     Fixed just under the mobile top bar; opacity/scale track the pull, so it
     grows out of the header rather than pushing content around. */
  .ptr {
    position: fixed;
    top: calc(env(safe-area-inset-top) + 66px);
    left: 50%;
    z-index: 5;
    display: flex;
    align-items: center;
    justify-content: center;
    width: 34px;
    height: 34px;
    background: var(--surface);
    border: 1px solid var(--border-1);
    border-radius: 50%;
    color: var(--ink-1);
    pointer-events: none;
  }
  .icon.spin {
    animation: rot 1.1s linear infinite;
  }
  @keyframes rot {
    to {
      transform: rotate(360deg);
    }
  }
  @media (min-width: 721px) {
    .ptr {
      display: none;
    }
  }
</style>
