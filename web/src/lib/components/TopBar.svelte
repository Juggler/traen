<script>
  import SyncButton from "./SyncButton.svelte";
  let { title = "Stats", meta = "" } = $props();
</script>
<header class="top">
  <!-- The screen's one h1: each screen's modules are h2 under it. -->
  <h1 class="t">{title}</h1>
  <!-- Sync is the last item, so it stands in one place on every screen: the freshness stamp comes from
       Today's or the snapshot's read, which a session opened straight from a link does not make, and
       a stamp after Sync moved it about 95 px between the two (the UI review of 2026-12-02). -->
  <div class="right">
    {#if meta}<div class="meta">{meta}</div>{/if}
    <SyncButton />
  </div>
</header>
<style>
  .top { height: 64px; display: flex; align-items: center; gap: var(--space-4); padding: 0 var(--space-5); background: var(--app-bg); }
  /* The screen title: the display face, uppercase (UX-002 reserves uppercase for it and the wordmark). */
  .t { margin: 0; font: 700 var(--fs-title)/1 var(--font-display); font-stretch: var(--display-stretch); letter-spacing: 0.005em;
       text-transform: uppercase; color: var(--ink-0); }
  .right { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
  .meta { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  @media (max-width: 720px) {
    .top {
      height: calc(60px + env(safe-area-inset-top));
      padding:
        env(safe-area-inset-top)
        calc(var(--space-2) + env(safe-area-inset-right))
        0
        calc(var(--space-4) + env(safe-area-inset-left));
      justify-content: space-between;
    }
    .t { font-size: var(--fs-screen); }
  }
</style>
