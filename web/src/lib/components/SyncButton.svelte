<script>
  // Header Sync-now control — quiet chrome next to the freshness stamp.
  // Ink; the status red only on failure. Sentence case, like the stamp beside it.
  import { sync, startSync } from "../sync.svelte.js";
  const busy = $derived(sync.phase === "running");
</script>

<button
  class="sync"
  class:err={sync.phase === "error"}
  onclick={() => startSync()}
  disabled={busy}
  title={sync.title || "Pull the latest Garmin data and refresh the dashboard"}
  aria-label="Sync now"
>
  <svg class="icon" class:spin={busy} viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
    <path
      d="M13.65 8a5.65 5.65 0 1 1-1.78-4.11"
      fill="none"
      stroke="currentColor"
      stroke-width="1.7"
      stroke-linecap="round"
    />
    <path d="M13.9 1.4v2.9H11" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" />
  </svg>
  <span class="lbl">{sync.label || "Sync"}</span>
</button>

<style>
  /* On the spacing scale: the icon 4 px from its word, the target 8 px either side of them, 44 px tall. */
  .sync { display: inline-flex; align-items: center; gap: var(--space-1); min-height: 44px; border: none; background: none;
          padding: 0 var(--space-2); border-radius: var(--r-input); color: var(--ink-2); font: 500 var(--fs-caption) var(--font-ui);
          line-height: 1; cursor: pointer; }
  .sync:hover:not(:disabled) { color: var(--ink-0); }
  .sync:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .sync:disabled { cursor: default; }
  .sync.err { color: var(--missed); }
  .icon { flex: none; }
  .icon.spin { animation: rot 1.1s linear infinite; }
  @keyframes rot { to { transform: rotate(360deg); } }
  .lbl { white-space: nowrap; }
  /* On a desktop Sync is the bar's one button: a secondary action, outlined in the control edge
     (DESIGN.md, "One action vocabulary"), its glyph and word at the meta size. */
  @media (min-width: 721px) {
    .sync { gap: var(--space-2); padding: 0 var(--space-4); border: 1.5px solid var(--border-control); border-radius: var(--r-control);
            background: var(--surface); color: var(--ink-0); font: 600 var(--fs-meta) var(--font-ui); }
    .sync:hover:not(:disabled) { background: var(--surface-2); }
    .sync.err { color: var(--missed); }
    .icon { width: 14px; height: 14px; }
  }
  @media (max-width: 720px) {
    .lbl { max-width: 34vw; overflow: hidden; text-overflow: ellipsis; }
  }
</style>
