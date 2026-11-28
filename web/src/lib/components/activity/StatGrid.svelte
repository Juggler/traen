<script>
  // A dense grid of metric cells. Each stat = {label, value, unit?, sub?, accent?}.
  // The parent pre-formats values (units, en-dashes) and drops nulls; this is
  // pure presentation — a captioned group of tabular numbers on warm wells.
  let { title = null, stats = [] } = $props();
  const cells = $derived(stats.filter((s) => s && s.value != null && s.value !== "—"));
</script>

{#if cells.length}
  <div class="group">
    {#if title}<div class="cap">{title}</div>{/if}
    <div class="grid">
      {#each cells as s (s.label)}
        <div class="cell">
          <span class="lab">{s.label}</span>
          <span class="val tnum" class:accent={s.accent}>{s.value}{#if s.unit}<small>{s.unit}</small>{/if}</span>
          {#if s.sub}<span class="sub">{s.sub}</span>{/if}
        </div>
      {/each}
    </div>
  </div>
{/if}

<style>
  .group { display: flex; flex-direction: column; gap: var(--space-2); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 8px; }
  .cell { display: flex; flex-direction: column; gap: 2px; background: var(--surface-2);
          border: 1px solid var(--border-1); border-radius: 9px; padding: 9px 11px; min-width: 0; }
  .lab { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .val { font: 700 19px var(--font-ui); color: var(--ink-0); letter-spacing: -0.02em; line-height: 1.1;
         white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .val.accent { color: var(--accent-text); }
  .val small { font: 600 10px var(--font-ui); color: var(--ink-3); margin-left: 2px; }
  .sub { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
