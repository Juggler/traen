<script>
  // A captioned group of metrics as spec rows (DESIGN.md, "Spec rows"): each a label and its value on
  // one baseline, in as many columns as fit (two on a phone), divided by hairlines; a short note under
  // its label. It was a grid of grey tiles, one behind every figure (DESIGN.md, "Never"). Each stat =
  // {label, value, unit?, sub?}. The parent pre-formats values and this drops the empty ones.
  let { title = null, stats = [] } = $props();
  const cells = $derived(stats.filter((s) => s && s.value != null && s.value !== "—"));
</script>

{#if cells.length}
  <div class="group">
    {#if title}<div class="cap">{title}</div>{/if}
    <dl class="spec">
      {#each cells as s (s.label)}
        <div class="row">
          <dt><span class="lab">{s.label}</span>{#if s.sub}<span class="sub">{s.sub}</span>{/if}</dt>
          <dd class="val tnum">{s.value}{#if s.unit}<small>{s.unit}</small>{/if}</dd>
        </div>
      {/each}
    </dl>
  </div>
{/if}

<style>
  .group { display: flex; flex-direction: column; gap: var(--space-1); }
  .spec { margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); column-gap: var(--space-5); }
  .row { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); min-width: 0;
         padding: var(--space-2) 0; border-bottom: 1px solid var(--divider); }
  dt { display: flex; flex-direction: column; min-width: 0; }
  .lab { font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); }
  .sub { font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .val { margin: 0; font: 600 var(--fs-ui)/1.35 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0);
         text-align: right; white-space: nowrap; }
  .val small { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); margin-left: 2px; }
</style>
