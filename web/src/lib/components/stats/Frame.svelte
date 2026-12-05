<script>
  // A plot's box: its legend, if it has one, and under it the space the drawing takes. It measures
  // that space and hands the chart its width and height (bind:w, bind:h), so the SVG draws in CSS
  // pixels: text stays crisp and a mark keeps its size at every card width. Renders its children only
  // once it has a size. It fills the card's plot area, whose height the screen sets: a phone's card
  // (Stats.svelte), or the wide grid's size (Reel.svelte). Its stylesheet holds the marks and the type
  // every chart in it shares (a grid line, a tick, the unit, the base line, the hit area, today's
  // end dot), so a change to one is made once; a chart's own style holds only its own marks. `key`,
  // when a chart gives one, sits under the drawing: a key longer than the legend's three entries
  // (the load chart's TSB bands).
  import Legend from "./Legend.svelte";

  let { children, key = null, w = $bindable(0), h = $bindable(0), legend = [] } = $props();
</script>

<div class="wrap">
  {#if legend.length}<Legend items={legend} />{/if}
  <div class="frame" bind:clientWidth={w} bind:clientHeight={h}>
    {#if w > 0 && h > 0}{@render children()}{/if}
  </div>
  {#if key}{@render key()}{/if}
</div>

<style>
  .wrap { display: flex; flex-direction: column; gap: var(--space-2); height: 100%; min-height: 0; }
  .frame { position: relative; flex: 1 1 0; width: 100%; min-height: 0; }
  /* Out of the flow: the drawing never sets the box it is measured from, so a chart sized once
     taller than its card can shrink back when the card does. */
  .frame :global(svg) { display: block; overflow: visible; position: absolute; top: 0; left: 0; }
  .frame :global(.grid) { stroke: var(--divider); stroke-width: 1; }
  .frame :global(.base) { stroke: var(--border-2); stroke-width: 1; }
  .frame :global(.ytick) { font: 500 var(--fs-caption) var(--font-ui); font-variant-numeric: tabular-nums; fill: var(--ink-2);
                           text-anchor: end; }
  .frame :global(.xtick), .frame :global(.unit) { font: 500 var(--fs-caption) var(--font-ui); fill: var(--ink-2); }
  .frame :global(.xtick.strong), .frame :global(.ytick.strong) { font-weight: 700; fill: var(--ink-0); }
  .frame :global(.hit) { fill: transparent; }
  /* Today's value: a chart's one highlight. */
  .frame :global(.end-dot) { fill: var(--accent); stroke: var(--surface); stroke-width: 2; }
</style>
