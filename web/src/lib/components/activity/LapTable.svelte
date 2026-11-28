<script>
  // The full splits table. Columns are chosen per sport and pruned to those with
  // data (no empty columns), so a run shows dynamics and a bike shows NP without
  // either carrying dead cells. Scrolls horizontally in its own container.
  import { hms } from "../../durations.js";
  import { fmtNum, paceUnit, speedText } from "../../units.js";
  import { zoneTone as tone } from "../../zones.js";
  let { laps = [], sport = "run" } = $props();

  // A swim's lengths in metres, as every swim distance is written; anything else in km.
  const distance = (v) => (v == null ? "—" : sport === "swim" ? `${fmtNum(v)} m` : `${fmtNum(v / 1000, 2)} km`);
  const speed = (l) => (l.duration_s && l.distance_m != null ? l.distance_m / l.duration_s : null);

  // key, label, accessor, formatter. Only columns with ≥1 value are shown.
  const ALL = $derived([
    { key: "type", label: "Type", get: (l) => l.split_type, fmt: (v) => (v ? v.replace(/_/g, " ") : "—") },
    { key: "time", label: "Time", get: (l) => l.duration_s, fmt: (v) => hms(v), num: true },
    { key: "dist", label: "Dist", get: (l) => l.distance_m, fmt: distance, num: true },
    sport === "bike"
      ? { key: "spd", label: "Speed", get: speed, fmt: (v) => speedText(v, sport), num: true }
      : { key: "pace", label: "Pace", get: (l) => l.avg_pace, fmt: (v) => (v ? `${v} ${paceUnit(sport)}` : "—"), num: true },
    { key: "ahr", label: "Avg HR", get: (l) => l.avg_hr, fmt: (v) => (v ?? "—"), num: true },
    { key: "mhr", label: "Max HR", get: (l) => l.max_hr, fmt: (v) => (v ?? "—"), num: true },
    { key: "ap", label: "Avg W", get: (l) => l.avg_power, fmt: (v) => (v ?? "—"), num: true },
    { key: "np", label: "NP", get: (l) => l.normalized_power, fmt: (v) => (v ?? "—"), num: true },
    { key: "mp", label: "Max W", get: (l) => l.max_power, fmt: (v) => (v ?? "—"), num: true },
    { key: "cad", label: "Cad", get: (l) => l.avg_cadence, fmt: (v) => (v ?? "—"), num: true },
    { key: "gct", label: "GCT", get: (l) => l.avg_gct_ms, fmt: (v) => (v != null ? fmtNum(v) : "—"), num: true },
    { key: "vo", label: "VO", get: (l) => l.avg_vertical_oscillation_cm, fmt: (v) => (v != null ? fmtNum(v, 1) : "—"), num: true },
    { key: "str", label: "Stride", get: (l) => l.avg_stride_length_cm, fmt: (v) => (v != null ? fmtNum(v, 1) : "—"), num: true },
    { key: "eg", label: "Elev+", get: (l) => l.elevation_gain_m, fmt: (v) => (v != null ? `${fmtNum(v)} m` : "—"), num: true },
  ]);
  const cols = $derived(ALL.filter((c) => laps.some((l) => c.get(l) != null)));

  const zoneMap = (l) => (sport === "bike" ? l.zone_power : l.zone_hr) || (l.zone_hr || l.zone_power);
  const zoneBar = (l) => {
    const z = zoneMap(l);
    if (!z) return [];
    const total = Object.values(z).reduce((a, b) => a + (b || 0), 0) || 1;
    return Object.entries(z).filter(([, s]) => s > 0)
      .map(([zone, s]) => ({ zone, pct: (100 * s) / total }));
  };
  const anyZones = $derived(laps.some((l) => zoneBar(l).length));
  const isWork = (l) => (l.split_type || "").includes("work") || (l.split_type || "").includes("active") || (l.split_type || "").includes("interval");
</script>

{#if laps.length}
  <div class="scroll">
    <table>
      <thead>
        <tr>
          <th class="num">#</th>
          {#each cols as c (c.key)}<th class:num={c.num}>{c.label}</th>{/each}
          {#if anyZones}<th class="zh">Zones</th>{/if}
        </tr>
      </thead>
      <tbody>
        {#each laps as l, i (i)}
          <tr class:work={isWork(l)}>
            <td class="num idx">{i + 1}</td>
            {#each cols as c (c.key)}<td class:num={c.num}>{c.fmt(c.get(l))}</td>{/each}
            {#if anyZones}
              <td class="zh">
                <span class="zbar">
                  {#each zoneBar(l) as z (z.zone)}<span class="seg" style="width:{z.pct}%;background:{tone(z.zone)}" title="{z.zone}"></span>{/each}
                </span>
              </td>
            {/if}
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}

<style>
  .scroll { overflow-x: auto; border: 1px solid var(--border-1); border-radius: var(--r-card); background: var(--surface); }
  table { border-collapse: collapse; width: 100%; min-width: max-content; }
  th, td { padding: 7px 11px; text-align: left; white-space: nowrap; font: 500 12px var(--font-ui); color: var(--ink-1); }
  th { font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-2);
       border-bottom: 1px solid var(--border-1); position: sticky; top: 0; background: var(--surface); }
  td { border-bottom: 1px solid var(--divider); }
  tbody tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .idx { color: var(--ink-3); font-weight: 600; }
  tr.work td { background: var(--surface-2); }
  tr.work .idx { color: var(--accent-text); }
  .zh { width: 84px; }
  .zbar { display: inline-flex; width: 72px; height: 7px; border-radius: 3px; overflow: hidden; background: var(--surface-2); }
  .seg { display: block; height: 100%; }
</style>
