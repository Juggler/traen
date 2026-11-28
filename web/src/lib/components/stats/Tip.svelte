<script>
  // The hover/tap readout: a small card beside the pointer inside the chart's
  // frame. `tip` is { x, y, title, rows: [[label, value], ...] } in frame pixels,
  // or null. It sits on the pointer's far side past the frame's middle, and it is
  // held inside the frame, measured, so it never leaves the card. A tap pins it (the
  // charts ignore a finger's leave, see ../../stats/pointer.js); any press outside the
  // chart's frame clears it.
  let { tip = $bindable(null), width = 0, height = 0 } = $props();
  let el = $state();
  let tipW = $state(0);
  let tipH = $state(0);
  const left = $derived.by(() => {
    if (!tip) return 0;
    const beside = tip.x > width / 2 ? tip.x - 12 - tipW : tip.x + 12;
    return Math.max(0, Math.min(beside, width - tipW));
  });
  const top = $derived(tip ? Math.max(0, height > 0 ? Math.min(tip.y - 8, height - tipH - 2) : tip.y - 8) : 0);

  $effect(() => {
    if (!tip || !el) return;
    const frame = el.parentElement;
    const outside = (event) => {
      if (frame && !frame.contains(event.target)) tip = null;
    };
    window.addEventListener("pointerdown", outside, true);
    return () => window.removeEventListener("pointerdown", outside, true);
  });
</script>

{#if tip}
  <div class="tip" style:left="{left}px" style:top="{top}px" role="status" bind:this={el} bind:clientWidth={tipW} bind:clientHeight={tipH}>
    {#if tip.title}<div class="t">{tip.title}</div>{/if}
    {#each tip.rows ?? [] as [label, value]}
      <div class="r"><span>{label}</span><b>{value}</b></div>
    {/each}
  </div>
{/if}

<style>
  /* No shadow: a readout lies flat on its card, edged by a quiet line. */
  .tip {
    position: absolute; z-index: 5; pointer-events: none;
    background: var(--surface); border: 1px solid var(--border-2); border-radius: var(--r-input);
    padding: var(--space-2) var(--space-3); width: max-content; min-width: 120px; max-width: min(220px, 100%);
    font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-1);
    font-variant-numeric: tabular-nums;
  }
  .t { font: 700 var(--fs-caption) var(--font-ui); color: var(--ink-0); margin-bottom: var(--space-1); }
  .r { display: flex; justify-content: space-between; gap: 12px; line-height: 1.5; }
  .r span { color: var(--ink-2); }
  .r b { font-weight: 700; color: var(--ink-0); font-variant-numeric: tabular-nums; }
</style>
