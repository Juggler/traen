<script>
  // The dense at-a-glance read: every headline metric that exists, grouped and
  // captioned, plus weather, subjective feel/RPE, and — when the activity was
  // plan-matched — the planned-vs-executed comparison, drawn as the Session screen
  // draws it (ExecutionSummary, then the sets and the zones). Null metrics are
  // dropped, so absence is honest.
  import StatGrid from "./StatGrid.svelte";
  import WeatherStrip from "./WeatherStrip.svelte";
  import ExecutionSummary from "../ExecutionSummary.svelte";
  import SetTableCompare from "../SetTableCompare.svelte";
  import ZoneCompareBar from "../ZoneCompareBar.svelte";
  import { hms } from "../../durations.js";
  import { borg, fmtNum, kmh, pace, paceUnit, whole } from "../../units.js";
  import { verdictWords } from "../../weekView.js";

  let { payload } = $props();
  const h = $derived(payload.headline ?? {});
  const dy = $derived(payload.dynamics);
  const ex = $derived(payload.execution);
  // How closely it followed the plan, in the words the Week screen's row says it.
  const verdict = $derived(ex ? verdictWords({ status: ex.status, execution: ex }) : null);
  const sport = $derived(payload.sport);

  const avgSpeedMs = $derived.by(() => {
    const t = h.moving_duration_s || h.duration_s;
    return t && h.distance_km != null ? (h.distance_km * 1000) / t : null;
  });

  // ── Grouped stat arrays (values pre-formatted; StatGrid drops the nulls) ──
  const timeDist = $derived([
    { label: "Time", value: hms(h.duration_s) },
    { label: "Moving", value: h.moving_duration_s != null ? hms(h.moving_duration_s) : null },
    { label: "Distance", value: h.distance_km != null ? fmtNum(h.distance_km, 2) : null, unit: " km" },
    sport === "bike"
      ? { label: "Avg speed", value: kmh(avgSpeedMs), unit: " km/h" }
      : { label: "Avg pace", value: h.avg_pace ? `${h.avg_pace} ${paceUnit(sport)}` : (avgSpeedMs ? pace(avgSpeedMs, sport) : null) },
    sport === "run" && h.gap_speed_ms ? { label: "GAP", value: pace(h.gap_speed_ms, "run"), sub: "grade-adjusted" } : null,
    { label: "Max speed", value: kmh(h.max_speed_ms), unit: " km/h" },
  ]);

  // Which sensor produced the HR (gap 8). A strap-vs-watch difference is the
  // cheapest explanation for a surprising HR reading and it was previously
  // visible on no surface at all. `unclassified` is shown, not hidden — a blank
  // would read as "fine".
  const SENSOR_LABEL = {
    paired_sensor: "Paired sensor",
    wrist_optical: "Wrist optical",
    unknown: "Unidentified",
    unclassified: "Unclassified",
  };
  const prov = $derived(h.hr_provenance);
  const sensorKey = $derived(prov ? (prov.source ?? "unclassified") : null);

  // What the decoupling figure drifts in: the basis served beside it (session_intent's,
  // `efficiency.served_session_intent`), so a ride's Pw:Hr is never captioned as a run's
  // speed figure, and a figure with no basis (an older ride) carries no caption.
  const DECOUPLING_BASIS_LABEL = { speed_hr: "speed per heartbeat", power_hr: "power per heartbeat" };

  const heartPower = $derived([
    { label: "Avg HR", value: h.avg_hr, unit: " bpm" },
    { label: "Max HR", value: h.max_hr, unit: " bpm" },
    sensorKey
      ? {
          label: "HR sensor",
          value: SENSOR_LABEL[sensorKey] ?? sensorKey,
          sub: prov.state === "observed_trusted" ? "external" : "read with care",
          accent: prov.state !== "observed_trusted",
        }
      : null,
    { label: "Decoupling", value: h.hr_pace_decoupling != null ? fmtNum(h.hr_pace_decoupling, 1) : null, unit: " %",
      sub: DECOUPLING_BASIS_LABEL[payload.session_intent?.decoupling_basis] ?? null },
    { label: "Avg power", value: h.avg_power, unit: " W" },
    { label: "NP", value: h.weighted_power, unit: " W", sub: "normalized" },
    { label: "Max power", value: h.max_power, unit: " W" },
    { label: "IF", value: h.intensity_ratio != null ? fmtNum(h.intensity_ratio, 2) : null },
  ]);

  // The sentences behind those two stats. Shown only when they qualify
  // something — a trusted sensor on a flat run has nothing to add.
  const caveats = $derived([
    prov && prov.state !== "observed_trusted" ? prov.statement : null,
    h.grade_context?.statement ?? null,
  ].filter(Boolean));

  const loadEffect = $derived([
    { label: "Load", value: h.load_score != null ? fmtNum(h.load_score) : null, sub: payload.estimated_load ? "estimated" : "Traen" },
    { label: "Garmin load", value: h.garmin_load != null ? fmtNum(h.garmin_load) : null },
    { label: "Aerobic TE", value: h.aerobic_te != null ? fmtNum(h.aerobic_te, 1) : null, sub: h.te_label_human, accent: h.aerobic_te >= 4 },
    { label: "Anaerobic TE", value: h.anaerobic_te != null ? fmtNum(h.anaerobic_te, 1) : null, sub: h.anaerobic_te_message_human },
    { label: "VO₂max", value: h.vo2max != null ? fmtNum(h.vo2max, 1) : null },
  ]);

  const body = $derived([
    { label: "Calories", value: h.calories, unit: " kcal", sub: "active" },
    { label: "BMR", value: h.bmr_calories, unit: " kcal" },
    { label: "Sweat", value: h.water_estimated_ml, unit: " ml" },
    { label: "Avg resp", value: h.avg_respiration != null ? fmtNum(h.avg_respiration, 1) : null, unit: " brpm" },
    { label: "Resp range", value: (h.min_respiration != null && h.max_respiration != null) ? `${fmtNum(h.min_respiration, 1)}–${fmtNum(h.max_respiration, 1)}` : null, unit: " brpm" },
  ]);

  const dynamics = $derived(dy ? [
    { label: "GCT", value: dy.avg_gct_ms != null ? fmtNum(dy.avg_gct_ms) : null, unit: " ms" },
    { label: "GCT balance", value: dy.gct_balance_pct != null ? fmtNum(dy.gct_balance_pct, 1) : null, unit: " %" },
    { label: "Vert osc", value: dy.avg_vertical_oscillation_cm != null ? fmtNum(dy.avg_vertical_oscillation_cm, 2) : null, unit: " cm" },
    { label: "Vert ratio", value: dy.avg_vertical_ratio_pct != null ? fmtNum(dy.avg_vertical_ratio_pct, 1) : null, unit: " %" },
    { label: "Stride", value: dy.avg_stride_length_cm != null ? fmtNum(dy.avg_stride_length_cm, 1) : null, unit: " cm" },
  ] : []);

  const terrain = $derived([
    { label: "Elev gain", value: h.elevation_gain_m != null ? fmtNum(h.elevation_gain_m) : null, unit: " m" },
    { label: "Elev loss", value: h.elevation_loss_m != null ? fmtNum(h.elevation_loss_m) : null, unit: " m" },
    { label: "Cadence", value: h.avg_cadence != null ? fmtNum(h.avg_cadence) : null, unit: sport === "bike" ? " rpm" : " spm" },
    { label: "Max cadence", value: h.max_cadence != null ? fmtNum(h.max_cadence) : null },
    { label: "Steps", value: h.steps != null ? whole(h.steps) : null },
    { label: "Intensity min", value: (h.moderate_intensity_min != null || h.vigorous_intensity_min != null) ? `${h.moderate_intensity_min ?? 0} + ${h.vigorous_intensity_min ?? 0}` : null, sub: "mod + vig" },
  ]);

  const hasZones = $derived((ex?.zones ?? []).some((z) => z.actual_min != null || z.planned_min != null));
</script>

<StatGrid title="Time & distance" stats={timeDist} />
{#if heartPower.some((s) => s?.value != null)}<StatGrid title="Heart & power" stats={heartPower} />{/if}
{#if caveats.length}
  <div class="caveats">
    {#each caveats as c}<p>{c}</p>{/each}
  </div>
{/if}
{#if loadEffect.some((s) => s.value != null)}<StatGrid title="Load & training effect" stats={loadEffect} />{/if}
{#if body.some((s) => s.value != null)}<StatGrid title="Body" stats={body} />{/if}
{#if dynamics.some((s) => s.value != null)}<StatGrid title="Running dynamics" stats={dynamics} />{/if}
{#if terrain.some((s) => s.value != null)}<StatGrid title="Terrain & cadence" stats={terrain} />{/if}

<WeatherStrip weather={payload.weather} />

{#if h.feel != null || h.workout_rpe != null}
  <div class="subj">
    <span class="cap">How it felt</span>
    <div class="row">
      {#if h.feel != null}<span class="chip"><span class="k">Feel</span><span class="v tnum">{h.feel}<small>/100</small></span></span>{/if}
      {#if h.workout_rpe != null}<span class="chip"><span class="k">RPE</span><span class="v tnum">{borg(h.workout_rpe)}<small>/10</small></span></span>{/if}
    </div>
  </div>
{/if}

{#if ex}
  <div class="compare">
    <div class="cap">{["Planned → completed", verdict].filter(Boolean).join(" · ")}</div>
    <ExecutionSummary execution={ex} status={ex.status} {sport} />
    {#if ex.sets?.length}<SetTableCompare sets={ex.sets} />{/if}
    {#if hasZones}<ZoneCompareBar zones={ex.zones} />{/if}
  </div>
{/if}

<style>
  /* What a number does NOT license, stated beside it rather than instead of it
     (gap 8). Deliberately quiet: it qualifies the grid above, it is not an alert. */
  .caveats { display: flex; flex-direction: column; gap: 6px; }
  .caveats p { margin: 0; padding: 8px 11px; background: var(--surface-2);
               border: 1px solid var(--border-1); border-left: 2px solid var(--border-2);
               border-radius: 7px; font: 500 11.5px/1.45 var(--font-ui); color: var(--ink-2); }
  .subj, .compare { display: flex; flex-direction: column; gap: var(--space-2); }
  .row { display: flex; gap: 7px; flex-wrap: wrap; }
  .chip { display: inline-flex; align-items: baseline; gap: 6px; background: var(--surface-2);
          border: 1px solid var(--border-1); border-radius: 7px; padding: 6px 11px; }
  .k { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .v { font: 700 16px var(--font-ui); color: var(--ink-0); }
  .v small { font: 500 10px var(--font-ui); color: var(--ink-3); margin-left: 1px; }
  .compare { padding: 12px 14px; background: var(--surface-2); border: 1px solid var(--border-1); border-radius: var(--r-card); }
</style>
