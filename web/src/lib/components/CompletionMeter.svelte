<script>
  import { weekCompletion } from "../status.js";
  let { week } = $props();
  const c = $derived(weekCompletion(week));
  const pct = $derived(c.total ? Math.round((c.done / c.total) * 100) : 0);
</script>

<span class="meter">
  <span class="track"><span class="fill" style="width:{pct}%"></span></span>
  <span class="lab tnum">{c.done} of {c.total} done</span>
</span>

<style>
  /* Short enough that Today's week head holds its title, role and this meter on one line on a 375 px
     phone (the UI review of 2026-12-02). */
  .meter { display: inline-flex; align-items: center; gap: var(--space-2); white-space: nowrap; }
  .track { width: 32px; height: 6px; border-radius: var(--r-bar); background: var(--surface-2); overflow: hidden; }
  .fill { display: block; height: 100%; background: var(--ink-1); }
  .lab { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
</style>
