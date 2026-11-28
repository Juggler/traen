<script>
  // A tidy term ↔ value definition table for the Nerd page. rows = [{term, value, mono}].
  let { rows = [] } = $props();
  const shown = $derived(rows.filter((r) => r && r.value != null && r.value !== ""));
</script>

{#if shown.length}
  <dl class="def">
    {#each shown as r (r.term)}
      <div class="row">
        <dt>{r.term}</dt>
        <dd class:mono={r.mono}>{r.value}</dd>
      </div>
    {/each}
  </dl>
{/if}

<style>
  .def { margin: 0; background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card); overflow: hidden; }
  .row { display: grid; grid-template-columns: minmax(120px, 40%) 1fr; gap: 12px; padding: 7px 13px; }
  .row + .row { border-top: 1px solid var(--divider); }
  dt { font: 600 11.5px var(--font-ui); color: var(--ink-2); }
  dd { margin: 0; font: 600 12px var(--font-ui); color: var(--ink-0); font-variant-numeric: tabular-nums;
       word-break: break-word; }
  dd.mono { font-family: var(--font-mono); font-size: 11px; font-weight: 500; color: var(--ink-1); }
</style>
