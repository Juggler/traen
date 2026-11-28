<script>
  // One key figure (m003 UX-003): the number in the display face, its unit beside it, its
  // meaning under it. The number never breaks across lines; a long unit may wrap below it. A
  // caption given as parts (["Duration", "planned 46 min"]) breaks only between them (Parts).
  import Parts from "./Parts.svelte";

  let { value, unit = null, caption = null, size = "hero" } = $props();
</script>

<div class="fig {size}">
  <span class="num tnum"><span class="nv">{value}</span>{#if unit}<span class="unit">{unit}</span>{/if}</span>
  {#if Array.isArray(caption) ? caption.length : caption}
    <span class="cap">{#if Array.isArray(caption)}<Parts parts={caption} />{:else}{caption}{/if}</span>
  {/if}
</div>

<style>
  .fig { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  .num { display: inline-flex; flex-wrap: wrap; align-items: baseline; column-gap: var(--space-1);
         font-variant-numeric: tabular-nums; }
  /* The `font` shorthand resets font-variant-numeric, so the figures' tabular digits come after it. */
  .nv { font: var(--fw-figure) var(--fs-figure)/1 var(--font-display); font-stretch: var(--display-stretch);
        font-variant-numeric: tabular-nums; color: var(--ink-0); white-space: nowrap; }
  .unit { font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-2); }
  .cap { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .normal .nv { font-size: var(--fs-figure-sm); }
  .normal .unit { font-size: var(--fs-small); }
</style>
