<script>
  // Detected interval structure (from interval_analysis — always present for
  // interval activities, plan or not) plus, when plan-matched, the per-bout
  // planned-vs-actual table. Rendered defensively over the producer's dict.
  import BoutTable from "./BoutTable.svelte";
  import { hms } from "../../durations.js";
  import { fmtNum, signed, speedText } from "../../units.js";
  import { capitalised } from "../../words.js";
  let { payload } = $props();

  const sport = $derived(payload.sport);
  const sets = $derived(payload.intervals?.detected?.sets ?? []);
  const bouts = $derived(payload.execution?.bouts ?? []);

  const output = (b) =>
    b.avg_power != null ? `${fmtNum(b.avg_power)} W`
    : b.avg_speed != null ? speedText(b.avg_speed, sport) : "—";
  const pct = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${fmtNum(v, 1)}%`);
  const band = (s) => capitalised(s.aggregates?.dominant_band?.replace(/_/g, " "));
</script>

{#if payload.execution?.bouts?.length}
  <div class="cap">Planned → actual · per bout</div>
  <BoutTable {bouts} {sport} />
{/if}

{#if sets.length}
  <div class="cap detected">Detected structure</div>
  {#each sets as s, si (si)}
    <div class="set">
      <div class="shead">
        <span class="sname">Set {s.set_order ?? si + 1}</span>
        {#if band(s)}<span class="badge">{band(s)}</span>{/if}
        {#if s.aggregates?.rep_count}<span class="agg">{s.aggregates.rep_count} reps</span>{/if}
        {#if s.aggregates?.fade_pct != null}<span class="agg">fade {pct(s.aggregates.fade_pct)}</span>{/if}
      </div>
      <div class="scroll">
        <table>
          <thead>
            <tr><th class="num">#</th><th class="num">Dur</th><th class="num">Output</th><th class="num">Avg HR</th><th class="num">ΔHR</th><th class="num">CV</th><th class="num">Cad drift</th><th class="num">CC drift</th></tr>
          </thead>
          <tbody>
            {#each s.bouts ?? [] as b (b.order)}
              <tr>
                <td class="num idx">{b.order}</td>
                <td class="num">{hms(b.duration_sec)}</td>
                <td class="num out">{output(b)}</td>
                <td class="num">{b.avg_hr ?? "—"}</td>
                <td class="num">{b.pre_hr != null && b.end_hr != null ? `${b.pre_hr}→${b.end_hr}` : (b.delta_hr != null ? signed(b.delta_hr) : "—")}</td>
                <td class="num">{b.cv_output != null ? `${fmtNum(b.cv_output, 1)}%` : "—"}</td>
                <td class="num">{pct(b.cadence_drift_pct)}</td>
                <td class="num">{pct(b.cardiac_cost_drift_pct)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      {#if (s.recoveries ?? []).length}
        <div class="recov">
          {#each s.recoveries as r (r.order)}
            <span class="rchip">
              <span class="rk">Recovery {r.order}</span>
              {#if r.hrr30 != null}<span>HRR30 <b class="tnum">{r.hrr30}</b></span>{/if}
              {#if r.hrr60 != null}<span>HRR60 <b class="tnum">{r.hrr60}</b></span>{/if}
              {#if r.recovered_fraction != null}<span>rec <b class="tnum">{Math.round(r.recovered_fraction * 100)}%</b></span>{/if}
              {#if r.work_sec != null && r.recovery_sec != null}<span>W:R <b class="tnum">{r.work_sec}:{r.recovery_sec}</b></span>{/if}
            </span>
          {/each}
        </div>
      {/if}
    </div>
  {/each}
{:else if !payload.execution?.bouts?.length}
  <p class="none serif">No interval structure detected — this was steady work.</p>
{/if}

<style>
  .cap { margin-bottom: var(--space-2); }
  .cap.detected { margin-top: var(--space-1); }
  .none { color: var(--ink-3); }
  .set { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
  .shead { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .sname { font: 700 var(--fs-meta) var(--font-ui); color: var(--ink-0); }
  /* The set's dominant band is a word, not a zone mark: ink on a control's edge. */
  .badge { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); border: 1px solid var(--border-control);
           border-radius: var(--r-chip); padding: 1px var(--space-2); }
  .agg { font: 500 11px var(--font-ui); color: var(--ink-2); }
  .scroll { overflow-x: auto; border: 1px solid var(--border-1); border-radius: var(--r-card); background: var(--surface); }
  table { border-collapse: collapse; width: 100%; min-width: max-content; }
  th, td { padding: 6px 10px; text-align: right; white-space: nowrap; font: 500 12px var(--font-ui); color: var(--ink-1); }
  th { font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-2); border-bottom: 1px solid var(--border-1); }
  td { border-bottom: 1px solid var(--divider); }
  tbody tr:last-child td { border-bottom: none; }
  .num { font-variant-numeric: tabular-nums; }
  .idx { color: var(--ink-3); font-weight: 600; }
  .out { color: var(--ink-0); font-weight: 700; }
  .recov { display: flex; flex-wrap: wrap; gap: 8px; }
  .rchip { display: inline-flex; align-items: baseline; gap: 10px; background: var(--surface-2); border: 1px solid var(--border-1);
           border-radius: 8px; padding: 6px 11px; font: 500 11.5px var(--font-ui); color: var(--ink-2); }
  .rk { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .rchip b { color: var(--ink-0); font-weight: 700; }
</style>
