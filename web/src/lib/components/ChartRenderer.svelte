<script>
  // One plot by its payload's kind, each kind its own chunk, loaded when its card first mounts. A kind
  // this bundle does not know draws nothing: the card's number and sentence still stand. The plot comes
  // as the server built it, at the card's longest range; `range` is the one chosen, and the chart draws
  // the plot from where that range starts (stats/window.js), so a range never waits on the network.
  import { plotAt } from "../stats/window.js";

  let { plot, range = null } = $props();

  const LOADERS = {
    week_bars: () => import("./stats/WeekBars.svelte"),
    load_trajectory: () => import("./stats/LoadTrajectory.svelte"),
    intensity_weeks: () => import("./stats/IntensityWeeks.svelte"),
    heatmap: () => import("./stats/Heatmap.svelte"),
    year_over_year: () => import("./stats/YearOverYear.svelte"),
    year_bars: () => import("./stats/YearBars.svelte"),
    month_grid: () => import("./stats/MonthGrid.svelte"),
    threshold_steps: () => import("./stats/ThresholdHistory.svelte"),
    best_curve: () => import("./stats/BestEfforts.svelte"),
    trend: () => import("./stats/Trend.svelte"),
    bests: () => import("./stats/Bests.svelte"),
    illnesses: () => import("./stats/Illnesses.svelte"),
    ai_curve: () => import("./stats/AiCurve.svelte"),
    ai_zones: () => import("./stats/AiZones.svelte"),
    month_running: () => import("./stats/MonthRunning.svelte"),
  };
  const moduleCache = new Map();

  function load(kind) {
    const loader = LOADERS[kind];
    if (!loader) return null;
    if (!moduleCache.has(kind)) moduleCache.set(kind, loader());
    return moduleCache.get(kind);
  }

  const chartModule = $derived(load(plot.kind));
  const drawn = $derived(plotAt(plot, range));
</script>

<!-- The plot fills the card's plot area, and what it draws never sets that area's size. -->
<div class="box" data-plot={plot.kind} data-range={range?.key}>
  {#if chartModule}
    {#await chartModule}
      <!-- The plot's place, held still while its code arrives (UX-015: no motion for as long as loading lasts). -->
      <div class="loading" aria-label="Loading chart" aria-busy="true"></div>
    {:then module}
      {#if module?.default}
        <module.default data={drawn} />
      {:else}
        <!-- Its code failed while the page reloads onto a new build (preloadRecovery.js), and the import
             resolved empty: the place holds still until the new page draws it. -->
        <div class="loading" aria-label="Loading chart" aria-busy="true"></div>
      {/if}
    {:catch}
      <p class="error" role="alert">This chart didn’t load. Refresh the page to try again.</p>
    {/await}
  {/if}
</div>

<style>
  .box { position: absolute; inset: 0; }
  .loading { height: 100%; border-radius: var(--r-inner); background: var(--surface-2); }
  .error { color: var(--ink-1); font: 500 var(--fs-small) var(--font-ui); padding: var(--space-5) 0; margin: 0; }
</style>
