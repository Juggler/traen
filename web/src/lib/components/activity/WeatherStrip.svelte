<script>
  // A single inline row of weather chips (metric). Rendered only when weather
  // exists — pre-2026 activities carry none and this simply doesn't show.
  import { compass, fmtNum, tempC, windMs } from "../../units.js";
  let { weather } = $props();
  const chips = $derived.by(() => {
    if (!weather) return [];
    const w = weather, out = [];
    if (w.temp_c != null) out.push({ k: "Temp", v: tempC(w.temp_c) });
    if (w.apparent_temp_c != null) out.push({ k: "Feels", v: tempC(w.apparent_temp_c) });
    if (w.description) out.push({ k: "Sky", v: w.description });
    if (w.wind_speed_ms != null)
      out.push({ k: "Wind", v: `${windMs(w.wind_speed_ms)}${w.wind_direction ? " " + w.wind_direction.toUpperCase() : (w.wind_direction_deg != null ? " " + compass(w.wind_direction_deg) : "")}` });
    if (w.wind_gust_ms != null) out.push({ k: "Gust", v: windMs(w.wind_gust_ms) });
    if (w.humidity_pct != null) out.push({ k: "Humidity", v: `${fmtNum(w.humidity_pct)} %` });
    if (w.dew_point_c != null) out.push({ k: "Dew point", v: tempC(w.dew_point_c) });
    return out;
  });
</script>

{#if chips.length}
  <div class="wx">
    <span class="cap">Weather</span>
    <div class="row">
      {#each chips as c (c.k)}
        <span class="chip"><span class="k">{c.k}</span><span class="v tnum">{c.v}</span></span>
      {/each}
    </div>
  </div>
{/if}

<style>
  .wx { display: flex; flex-direction: column; gap: var(--space-2); }
  .row { display: flex; flex-wrap: wrap; gap: 7px; }
  .chip { display: inline-flex; align-items: baseline; gap: 6px; background: var(--surface-2);
          border: 1px solid var(--border-1); border-radius: 7px; padding: 5px 10px; }
  .k { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .v { font: 600 12.5px var(--font-ui); color: var(--ink-1); }
</style>
