<script>
  // `muted`: a quieter ink, for charts where sports are told apart by glyph and
  // position, never colour (the Stats redesign's §5 rule 6).
  let { sport = "run", size = 42, bare = false, muted = false } = $props();
  const paths = {
    swim: "M3 14c2 0 2-1.5 4-1.5S9 14 11 14s2-1.5 4-1.5S17 14 19 14M7 9.5a2 2 0 1 0 0-.01M9 9l4-2 3 3",
    bike: "M6 18a3 3 0 1 0 0-.01M18 18a3 3 0 1 0 0-.01M6 18l4-7h5l-3-4M14 7h3",
    run: "M13 5a1.5 1.5 0 1 0 0-.01M11 8l3 2 1 3-3 4M14 13l3 1M8 21l2-5",
    strength: "M5 9v6M19 9v6M7 7v10M17 7v10M9 12h6",
    rest: "M5 12a7 7 0 1 0 14 0a7 7 0 1 0-14 0M8 12h8",
  };
  // Drawn in ink: a sport is told by its shape and its name, and colour belongs to the
  // photo (m003). The sport colours stay for chart series.
  const color = $derived(muted || sport === "rest" ? "var(--ink-3)" : "var(--ink-2)");
</script>

{#if bare}
  <svg class="bare" aria-hidden="true" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" style="color:{color}">
    <path d={paths[sport] ?? paths.run} />
  </svg>
{:else}
  <span class="tile" style="width:{size}px;height:{size}px;color:{color}">
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
      <path d={paths[sport] ?? paths.run} />
    </svg>
  </span>
{/if}

<style>
  .tile { display: inline-flex; align-items: center; justify-content: center; background: var(--sidebar); border: 1px solid var(--border-1); border-radius: 11px; }
  .tile svg { width: 56%; height: 56%; }
  .bare { display: block; }
</style>
