<script>
  // A row of legend entries, at most three on a card. Each item: { label, swatch } where swatch is one
  // of line · thin · dash · dot · ring · box · outline · hatch · ramp, plus an optional `tone` (a CSS colour; ink by
  // default). Identity is never colour alone: every swatch has its own shape. A hatch is a box striped
  // with the card's own colour, what a chart draws as estimated; a ramp reads "Less", the ramp's
  // shades (stats/scale.js), then its label.
  import Hatch from "./Hatch.svelte";
  import { rampShade } from "../../stats/scale.js";

  let { items = [] } = $props();
  const uid = $props.id();
</script>

<div class="legend" aria-hidden="true">
  {#each items as item, i}
    <span class="item">
      {#if item.swatch === "ramp"}
        Less
        <svg width="38" height="10" viewBox="0 0 38 10">
          {#each [0, 1 / 3, 2 / 3, 1] as t, k}<rect x={k * 9.5 + 0.5} y="1" width="8" height="8" rx="1.5" fill={rampShade(t)} />{/each}
        </svg>
      {:else}
        <svg width="18" height="10" viewBox="0 0 18 10">
          {#if item.swatch === "line"}
            <line x1="1" y1="5" x2="17" y2="5" stroke={item.tone ?? "var(--ink-1)"} stroke-width="2.5" stroke-linecap="round" />
          {:else if item.swatch === "thin"}
            <line x1="1" y1="5" x2="17" y2="5" stroke={item.tone ?? "var(--ink-2)"} stroke-width="1.4" stroke-linecap="round" />
          {:else if item.swatch === "dash"}
            <line x1="1" y1="5" x2="17" y2="5" stroke={item.tone ?? "var(--ink-3)"} stroke-width="1.8" stroke-dasharray="3 3" />
          {:else if item.swatch === "dot"}
            <circle cx="9" cy="5" r="3" fill={item.tone ?? "var(--ink-1)"} />
          {:else if item.swatch === "ring"}
            <circle cx="9" cy="5" r="4" fill="none" stroke={item.tone ?? "var(--ink-0)"} stroke-width="1.8" />
          {:else if item.swatch === "box"}
            <rect x="3.5" y="1.5" width="11" height="7" rx="2" fill={item.tone ?? "var(--ink-2)"} />
          {:else if item.swatch === "outline"}
            <rect x="3.5" y="1.5" width="11" height="7" rx="2" fill="none" stroke={item.tone ?? "var(--ink-1)"} stroke-width="1.2" />
          {:else if item.swatch === "hatch"}
            <defs>
              <Hatch id="hatch-{uid}-{i}" />
            </defs>
            <rect x="3.5" y="1.5" width="11" height="7" rx="2" fill={item.tone ?? "var(--ink-2)"} />
            <rect x="3.5" y="1.5" width="11" height="7" rx="2" fill="url(#hatch-{uid}-{i})" />
          {/if}
        </svg>
      {/if}
      {item.label}
    </span>
  {/each}
</div>

<style>
  .legend { flex: none; display: flex; flex-wrap: wrap; gap: var(--space-1) var(--space-4); font: 500 var(--fs-caption)/1.3 var(--font-ui); color: var(--ink-1); }
  .item { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
</style>
