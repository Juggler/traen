<script>
  import SyncButton from "./SyncButton.svelte";
  // `back`: on an opened screen (a session, an activity, the activity list, a suggestion), the way back
  // to the screen beneath it, named ({label, onback}). The bar then leads with it instead of the screen's
  // title, so an opened screen spends one bar on its chrome, not a title row and a Back row (the
  // redesign of 2026-12-02, DESIGN.md, "Quiet chrome"); its card carries its own title. The bar keeps
  // its height, so Sync stands in one place on every screen. The title stays the screen's one h1, for a
  // screen reader.
  let { title = "Stats", meta = "", back = null } = $props();
</script>
<header class="top">
  {#if back}
    <button class="back" type="button" aria-label="Back to {back.label}" onclick={() => back.onback?.()}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg><span>{back.label}</span>
    </button>
    <h1 class="sr">{title}</h1>
  {:else}
    <!-- The screen's one h1: each screen's modules are h2 under it. -->
    <h1 class="t">{title}</h1>
  {/if}
  <!-- Sync is the last item, so it stands in one place on every screen: the freshness stamp comes from
       Today's or the snapshot's read, which a session opened straight from a link does not make, and
       a stamp after Sync moved it about 95 px between the two (the UI review of 2026-12-02). -->
  <div class="right">
    {#if meta}<div class="meta">{meta}</div>{/if}
    <SyncButton />
  </div>
</header>
<style>
  /* On a wide screen the bar is as wide as the screen's column (`--column`, AppShell) and padded as the
     content is, so Back or the title starts where the content starts and Sync ends where it ends. */
  .top { height: 64px; display: flex; align-items: center; justify-content: space-between; gap: var(--space-4);
         box-sizing: border-box; width: 100%; max-width: calc(var(--column, 100%) + 52px); margin: 0 auto;
         padding: 0 26px; background: var(--app-bg); }
  /* The screen title: the display face, uppercase (UX-002 reserves uppercase for it and the wordmark). */
  .t { margin: 0; font: 700 var(--fs-title)/1 var(--font-display); font-stretch: var(--display-stretch); letter-spacing: 0.005em;
       text-transform: uppercase; color: var(--ink-0); }
  /* Back: a 44 px target, its chevron and the name of where it goes, in ink. */
  .back { display: inline-flex; align-items: center; gap: 2px; min-height: 44px; min-width: 44px;
          margin-left: calc(-1 * var(--space-2)); padding: 0 var(--space-3) 0 var(--space-1);
          border: none; border-radius: var(--r-control); background: none; cursor: pointer;
          font: 600 var(--fs-body) var(--font-ui); color: var(--ink-0); }
  .back span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .back svg { width: 22px; height: 22px; flex: 0 0 auto; fill: none; stroke: currentColor; stroke-width: 2;
              stroke-linecap: round; stroke-linejoin: round; }
  .back:hover { background: var(--surface-2); }
  .back:active { background: var(--border-1); }
  .back:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .right { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
  .meta { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  /* A desktop's bar (DESIGN.md, "Desktop"): taller, the title at the phone's screen size, the stamp beside
     Sync, and a hairline under it as wide as the content, so the screen's head reads as one band. */
  @media (min-width: 721px) {
    .top { position: relative; height: 84px; }
    .top::after { content: ""; position: absolute; left: 26px; right: 26px; bottom: 0; height: 1px; background: var(--divider); }
    .t { font-size: var(--fs-screen); }
    .right { gap: var(--space-3); }
    .meta { font-size: var(--fs-meta); }
  }
  @media (max-width: 720px) {
    .top {
      max-width: none;
      height: calc(60px + env(safe-area-inset-top));
      padding:
        env(safe-area-inset-top)
        calc(var(--space-2) + env(safe-area-inset-right))
        0
        calc(var(--space-4) + env(safe-area-inset-left));
    }
    .t { font-size: var(--fs-screen); }
  }
</style>
