<script>
  // Stream time-series (StreamChart) with a shared time↔distance x-axis toggle,
  // then time-in-zone bars for both our zones and Garmin's, labelled.
  import StreamChart from "./StreamChart.svelte";
  import ZoneDistributionBars from "./ZoneDistributionBars.svelte";
  let { payload } = $props();

  let mode = $state("time");
  const hasDistance = $derived(Array.isArray(payload.streams?.channels?.distance));
  const z = $derived(payload.zones ?? {});
</script>

{#if payload.streams}
  <div class="head">
    <span class="cap">Streams</span>
    <div class="toggle" role="group" aria-label="X axis">
      <button class:on={mode === "time"} aria-pressed={mode === "time"} onclick={() => (mode = "time")}>Time</button>
      <!-- With no distance recorded it stays in place and focusable, struck through, its reason on a pointer. -->
      <button class:on={mode === "distance"} aria-pressed={mode === "distance"}
              aria-disabled={hasDistance ? undefined : "true"} title={hasDistance ? undefined : "No distance recorded"}
              onclick={() => { if (hasDistance) mode = "distance"; }}>Distance</button>
    </div>
  </div>
  <div class="plate">
    <StreamChart channels={payload.streams.channels} stepS={payload.streams.step_s}
                 sport={payload.sport} {mode} />
  </div>
  <p class="hint serif">Hover or drag across the chart to read every channel at that point.</p>
{/if}

{#if z.hr || z.power || z.garmin_hr || z.garmin_power}
  <div class="zones">
    {#if z.hr}<ZoneDistributionBars title="Time in HR zones · Traen" zones={z.hr} />{/if}
    {#if z.garmin_hr}<ZoneDistributionBars title="Time in HR zones · Garmin" zones={z.garmin_hr} />{/if}
    {#if z.power}<ZoneDistributionBars title="Time in power zones · Traen" zones={z.power} />{/if}
    {#if z.garmin_power}<ZoneDistributionBars title="Time in power zones · Garmin" zones={z.garmin_power} />{/if}
  </div>
{/if}

<style>
  .head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .toggle { display: inline-flex; gap: 2px; }
  .toggle button { background: none; border: 1px solid var(--border-control); color: var(--ink-2); cursor: pointer;
                   font: 600 11px var(--font-ui); min-height: 44px; padding: 0 11px; }
  .toggle button:first-child { border-radius: 8px 0 0 8px; }
  .toggle button:last-child { border-radius: 0 8px 8px 0; border-left: none; }
  .toggle button.on { background: var(--dark-surface); color: var(--dark-fg); border-color: var(--dark-surface); }
  .toggle button[aria-disabled="true"] { color: var(--ink-3); text-decoration: line-through; text-decoration-thickness: 1px; cursor: default; }
  .toggle button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .plate { background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card); padding: 12px 10px; }
  .hint { margin: 0; font-size: 12px; color: var(--ink-3); }
  .zones { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
</style>
