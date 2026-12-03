<script>
  // Stream time-series (StreamChart) with a shared time↔distance x-axis toggle,
  // then time-in-zone bars for both our zones and Garmin's, labelled.
  import SegmentedControl from "../SegmentedControl.svelte";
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
    <!-- With no distance recorded, Distance stays in place, struck through, its reason on a pointer. -->
    <SegmentedControl label="X axis" value={mode} onchange={(id) => (mode = id)} options={[
      { id: "time", label: "Time" },
      { id: "distance", label: "Distance", disabled: !hasDistance, reason: "No distance recorded" },
    ]} />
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
  .plate { background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card); padding: 12px 10px; }
  .hint { margin: 0; font-size: 12px; color: var(--ink-3); }
  .zones { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
</style>
