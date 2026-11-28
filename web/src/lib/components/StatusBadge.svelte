<script>
  // A session's status as a tag (m003 UX-002, UX-014): its word in sentence case, with a mark
  // whose shape says it too (a tick for done, a cross for missed, a half for partial), so the
  // colour never carries it alone. `logging` is a strength log still filling in: its count.
  import { statusTag } from "../status.js";

  let { status = "planned", logging = null } = $props();
  const tag = $derived(statusTag(status, logging));
</script>

<span class="badge {tag.tone}">
  <svg viewBox="0 0 12 12" aria-hidden="true">
    {#if tag.tone === "done"}<path class="line" d="M2.5 6.5 5 9l4.5-6" />
    {:else if tag.tone === "missed"}<path class="line" d="M3 3l6 6M9 3l-6 6" />
    {:else if tag.tone === "partial"}<circle class="ring" cx="6" cy="6" r="4" /><path class="fill" d="M6 2a4 4 0 0 1 0 8z" />
    {:else}<circle class="ring" cx="6" cy="6" r="4" />{/if}
  </svg>{tag.label}
</span>

<style>
  .badge { display: inline-flex; align-items: center; gap: var(--space-1); padding: 2px var(--space-2) 2px 6px;
           border-radius: var(--r-chip); background: var(--surface-2); color: var(--ink-1);
           font: 600 var(--fs-meta)/1.4 var(--font-ui); white-space: nowrap; }
  svg { width: 12px; height: 12px; flex: 0 0 auto; overflow: visible; }
  .line { fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  .ring { fill: none; stroke: currentColor; stroke-width: 1.4; }
  .fill { fill: currentColor; }
  .done { background: var(--done-soft); color: var(--done-ink); }
  .partial { background: var(--warn-soft); color: var(--warn); }
  .missed { background: var(--missed-soft); color: var(--missed); }
</style>
