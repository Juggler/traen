<script>
  // Planned-vs-actual per-bout table (the execution BoutView, finally surfaced).
  // One row per compared work bout with an outcome marker.
  import { outcomeTone } from "../../status.js";
  import { hms } from "../../durations.js";
  import { fmtNum, speedText } from "../../units.js";
  let { bouts = [], sport = "run" } = $props();
  const label = (o) => (o || "").replace(/_/g, " ");
  const actual = (b) =>
    b.actual_avg_power_w != null ? `${fmtNum(b.actual_avg_power_w)} W`
    : b.actual_avg_speed_ms != null ? speedText(b.actual_avg_speed_ms, sport)
    : b.actual_avg_hr_bpm != null ? `${fmtNum(b.actual_avg_hr_bpm)} bpm` : "—";
  const dpct = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${fmtNum(v, 1)}%`);
</script>

{#if bouts.length}
  <div class="scroll">
    <table>
      <thead>
        <tr><th></th><th>Planned</th><th>Target</th><th class="num">Plan</th><th class="num">Actual</th><th class="num">Output</th><th class="num">Δ dur</th><th class="num">Δ tgt</th></tr>
      </thead>
      <tbody>
        {#each bouts as b (b.order)}
          <tr>
            <td><span class="dot" style="background:{outcomeTone(b.outcome)}" title={label(b.outcome)}></span></td>
            <td class="nm">{b.planned_name ?? `Bout ${b.order}`}</td>
            <td class="tgt">{b.planned_intensity ?? "—"}</td>
            <td class="num">{b.planned_duration_s != null ? hms(b.planned_duration_s) : "—"}</td>
            <td class="num">{b.actual_duration_s != null ? hms(b.actual_duration_s) : "—"}</td>
            <td class="num">{actual(b)}</td>
            <td class="num">{dpct(b.duration_delta_pct)}</td>
            <td class="num">{dpct(b.target_delta_pct)}</td>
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
  th { font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-2); border-bottom: 1px solid var(--border-1); }
  td { border-bottom: 1px solid var(--divider); }
  tbody tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .nm { font-weight: 600; color: var(--ink-0); }
  .tgt { color: var(--ink-2); font-size: 11.5px; }
  .dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; }
</style>
