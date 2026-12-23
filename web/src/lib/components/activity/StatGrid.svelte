<script>
  // A captioned group of figures (DESIGN.md, "Figures of a recording"): each its value over its name, as on the card,
  // in as many columns as fit, three on a phone. A label and a value on one baseline took two columns there
  // and broke most labels over two lines. Each stat = {label, value, unit?, sub?}; the parent formats the
  // values and this drops the empty ones.
  let { title = null, stats = [] } = $props();
  const cells = $derived(stats.filter((s) => s && s.value != null && s.value !== "—"));
</script>

{#if cells.length}
  <div class="group">
    {#if title}<h3 class="cap">{title}</h3>{/if}
    <dl class="spec">
      {#each cells as s (s.label)}
        <div class="cell">
          <dt>{s.label}{#if s.sub}<span class="sub">{s.sub}</span>{/if}</dt>
          <dd class="tnum">{s.value}{#if s.unit}<small>{s.unit}</small>{/if}</dd>
        </div>
      {/each}
    </dl>
  </div>
{/if}

<style>
  .group { display: flex; flex-direction: column; gap: var(--space-2); }
  .group + :global(.group) { padding-top: var(--space-3); border-top: 1px solid var(--divider); }
  .cap { margin: 0; }
  .spec { margin: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap: var(--space-3); }
  /* The name comes first for a screen reader and stands under its value for the eye. */
  .cell { display: flex; flex-direction: column-reverse; justify-content: flex-end; gap: 2px; min-width: 0; }
  dt { font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-2); }
  .sub { display: block; }
  dd { margin: 0; font: 600 var(--fs-body)/1.25 var(--font-ui); font-variant-numeric: tabular-nums; color: var(--ink-0); }
  dd small { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); margin-left: 2px; }
</style>
