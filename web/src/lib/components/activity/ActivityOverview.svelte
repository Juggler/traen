<script>
  // The dense at-a-glance read: every headline metric that exists, in spec rows grouped and
  // captioned, and the weather. How it went against the plan leads the activity's sheet
  // (ActivityResult), and how it felt and its key figures (time, distance, pace or speed, average
  // heart rate) sit on its card, so they are not said again here. Null metrics are dropped, so absence
  // is honest, and a group is named for what it holds. Every word here is for the athlete: the sentences written for the athlete's Claude
  // (the HR sensor's and the terrain's caveats) stay in the tool and in Nerd's raw fields.
  import StatGrid from "./StatGrid.svelte";
  import { hms } from "../../durations.js";
  import { compass, fmtNum, kmh, pace, tempC, whole, windMs } from "../../units.js";

  let { payload } = $props();
  const h = $derived(payload.headline ?? {});
  const dy = $derived(payload.dynamics);
  const sport = $derived(payload.sport);

  // ── Grouped stat arrays (values pre-formatted; StatGrid drops the nulls) ──
  const timeDist = $derived([
    { label: "Moving", value: h.moving_duration_s != null ? hms(h.moving_duration_s) : null },
    sport === "run" && h.gap_speed_ms ? { label: "GAP", value: pace(h.gap_speed_ms, "run"), sub: "grade-adjusted" } : null,
    { label: "Max speed", value: kmh(h.max_speed_ms), unit: " km/h" },
  ]);

  // Which sensor produced the HR (gap 8). A strap-vs-watch difference is the
  // cheapest explanation for a surprising HR reading and it was previously
  // visible on no surface at all. `unclassified` is shown, not hidden — a blank
  // would read as "fine". Its note is the athlete's short form of the sensor's
  // validity (traen/analytics/validity/hr.py), in ink: a fact, not an alarm.
  const SENSOR_LABEL = {
    paired_sensor: "Strap or armband",
    wrist_optical: "Wrist",
    unknown: "Not identified",
    unclassified: "Unclassified",
  };
  const SENSOR_NOTE = { paired_sensor: "external", wrist_optical: "less exact in hard efforts" };
  const prov = $derived(h.hr_provenance);
  const sensorKey = $derived(prov ? (prov.source ?? "unclassified") : null);

  // What the decoupling figure drifts in: the basis served beside it (session_intent's,
  // `efficiency.served_session_intent`), so a ride's Pw:Hr is never captioned as a run's
  // speed figure, and a figure with no basis (an older ride) carries no caption.
  const DECOUPLING_BASIS_LABEL = { speed_hr: "speed per heartbeat", power_hr: "power per heartbeat" };

  const heartPower = $derived([
    { label: "Max HR", value: h.max_hr, unit: " bpm" },
    sensorKey
      ? {
          label: "HR sensor",
          value: SENSOR_LABEL[sensorKey] ?? sensorKey,
          sub: SENSOR_NOTE[sensorKey] ?? null,
        }
      : null,
    { label: "Decoupling", value: h.hr_pace_decoupling != null ? fmtNum(h.hr_pace_decoupling, 1) : null, unit: " %",
      sub: DECOUPLING_BASIS_LABEL[payload.session_intent?.decoupling_basis] ?? null },
    { label: "Avg power", value: h.avg_power, unit: " W" },
    { label: "NP", value: h.weighted_power, unit: " W", sub: "normalized" },
    { label: "Max power", value: h.max_power, unit: " W" },
    { label: "IF", value: h.intensity_ratio != null ? fmtNum(h.intensity_ratio, 2) : null },
  ]);

  const loadEffect = $derived([
    { label: "Load", value: h.load_score != null ? fmtNum(h.load_score) : null, sub: payload.estimated_load ? "estimated" : null },
    { label: "Garmin load", value: h.garmin_load != null ? fmtNum(h.garmin_load) : null },
    { label: "Aerobic TE", value: h.aerobic_te != null ? fmtNum(h.aerobic_te, 1) : null, sub: h.te_label_human },
    { label: "Anaerobic TE", value: h.anaerobic_te != null ? fmtNum(h.anaerobic_te, 1) : null, sub: h.anaerobic_te_message_human },
    { label: "VO₂max", value: h.vo2max != null ? fmtNum(h.vo2max, 1) : null },
  ]);

  // Named for what they hold: a run without a power meter has a "Heart" group, not "Heart & power".
  const has = (stats, labels) => stats.some((s) => s && labels.includes(s.label) && s.value != null);
  const heartPowerTitle = $derived.by(() => {
    const heart = has(heartPower, ["Max HR", "HR sensor", "Decoupling"]);
    const power = has(heartPower, ["Avg power", "NP", "Max power", "IF"]);
    return heart && power ? "Heart & power" : power ? "Power" : "Heart";
  });
  const timeTitle = $derived(has(timeDist, ["GAP", "Max speed"]) ? (has(timeDist, ["Moving"]) ? "Time & speed" : "Speed") : "Time");
  const loadTitle = $derived(has(loadEffect, ["Aerobic TE", "Anaerobic TE"]) ? "Load & training effect" : "Training load");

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

  // The weather, as spec rows like every other group (it was a row of chips).
  const weather = $derived.by(() => {
    const w = payload.weather;
    if (!w) return [];
    const from = w.wind_direction ? ` ${w.wind_direction.toUpperCase()}` : w.wind_direction_deg != null ? ` ${compass(w.wind_direction_deg)}` : "";
    return [
      { label: "Temperature", value: w.temp_c != null ? tempC(w.temp_c) : null },
      { label: "Feels like", value: w.apparent_temp_c != null ? tempC(w.apparent_temp_c) : null },
      { label: "Sky", value: w.description || null },
      { label: "Wind", value: w.wind_speed_ms != null ? `${windMs(w.wind_speed_ms)}${from}` : null },
      { label: "Gusts", value: w.wind_gust_ms != null ? windMs(w.wind_gust_ms) : null },
      { label: "Humidity", value: w.humidity_pct != null ? fmtNum(w.humidity_pct) : null, unit: " %" },
      { label: "Dew point", value: w.dew_point_c != null ? tempC(w.dew_point_c) : null },
    ];
  });
</script>

{#if timeDist.some((s) => s?.value != null)}<StatGrid title={timeTitle} stats={timeDist} />{/if}
{#if heartPower.some((s) => s?.value != null)}<StatGrid title={heartPowerTitle} stats={heartPower} />{/if}
{#if loadEffect.some((s) => s.value != null)}<StatGrid title={loadTitle} stats={loadEffect} />{/if}
{#if body.some((s) => s.value != null)}<StatGrid title="Body" stats={body} />{/if}
{#if dynamics.some((s) => s.value != null)}<StatGrid title="Running dynamics" stats={dynamics} />{/if}
{#if terrain.some((s) => s.value != null)}<StatGrid title="Terrain & cadence" stats={terrain} />{/if}
{#if weather.some((s) => s.value != null)}<StatGrid title="Weather" stats={weather} />{/if}

