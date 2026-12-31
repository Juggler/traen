<script>
  // An answer chosen from a few, each its own button (DESIGN.md, "Selected, one look for each kind"). `chosen` is the
  // id of one, or a list of ids where several can be; `chosenId` is an id for the chosen one, which a form opens on;
  // `tight` is for the seven weekdays, which then stand five and two on a phone and in one row where there is room.
  let { options, chosen, chosenId = undefined, tight = false, onchoose } = $props();
  const isOn = (id) => (Array.isArray(chosen) ? chosen.includes(id) : chosen === id);
</script>

<div class="opts" class:tight>
  {#each options as o (o.id)}
    <button type="button" class="opt" class:on={isOn(o.id)} aria-pressed={isOn(o.id)} aria-label={o.name}
            id={isOn(o.id) ? chosenId : undefined} onclick={() => onchoose(o.id)}>{o.label}</button>
  {/each}
</div>

<style>
  .opts { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .opt { min-width: 52px; min-height: 44px; padding: 0 var(--space-3); border: 1.5px solid var(--border-control); border-radius: var(--r-control);
         background: var(--surface); color: var(--ink-0); font: 600 var(--fs-small) var(--font-ui); cursor: pointer; }
  .tight { gap: 6px; }
  .tight .opt { min-width: 48px; padding: 0 var(--space-2); }
  .opt.on { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); background: var(--accent-chip-bg); font-weight: 700; }
  .opt:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  /* Under a pointer alone: a tap leaves its hover behind on a phone. */
  @media (hover: hover) and (pointer: fine) {
    .opt:not(.on):hover { background: var(--surface-2); }
  }
</style>
