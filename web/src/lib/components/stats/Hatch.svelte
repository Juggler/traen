<svelte:options namespace="svg" />

<script>
  // The chart kit's one hatch (chart rule 8): the card's own colour striped over a mark, for what is
  // estimated or still running, and the Legend's hatch swatch. A pattern for an SVG's <defs>; a mark
  // fills with url(#id), so `id` is unique to the chart drawing it.
  let { id } = $props();
</script>

<pattern {id} patternUnits="userSpaceOnUse" width="4" height="4" patternTransform="rotate(45)">
  <line x1="0" y1="0" x2="0" y2="4" class="hatch" />
</pattern>

<style>
  .hatch { stroke: var(--surface); stroke-width: 1.4; }
</style>
