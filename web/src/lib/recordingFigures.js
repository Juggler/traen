// Every figure of a recording the card does not say, in groups (StatGrid): what moved and the body's
// answer, how each part followed the plan, the weather, and Garmin's own estimates under a name that says
// they are Garmin's. An empty figure is left out, so absence is honest, and a group with none goes.
// Every word is for the athlete: the sentences written for their Claude (the HR sensor's and the terrain's
// caveats) stay in the tools.
import { hms } from "./durations.js";
import { scoreCaption, scoreParts, scoreShown } from "./sessionView.js";
import { FLAT_M } from "./recordingView.js";
import { compass, fmtNum, kmh, pace, tempC, whole, windMs } from "./units.js";

// Which sensor produced the heart rate (gap 8): a strap against a watch is the cheapest explanation for a
// surprising reading. One that was not identified is said, since a blank would read as "fine".
const SENSOR = { paired_sensor: "strap or armband", wrist_optical: "from the wrist" };
// What the decoupling figure drifts in: the basis served beside it, so a ride's is never captioned as a
// run's, and a figure with no basis (an older ride) carries no caption.
const DRIFT = { speed_hr: "speed per heartbeat", power_hr: "power per heartbeat" };

const num = (value, dp = 0) => (value != null ? fmtNum(value, dp) : null);

export function figureGroups(rec, session = null) {
  const h = rec?.headline ?? {};
  const w = rec?.weather;
  const bike = rec?.sport === "bike";
  const ex = session?.execution;
  // A recording that says what its strap measured is a strap's; the highest of part of a run says which part.
  const sensor = h.strap_hr ? (h.max_hr == null ? `strap, over ${whole(h.strap_hr.measured_s / 60)} min` : "strap")
    : h.hr_provenance ? SENSOR[h.hr_provenance.source] ?? "sensor not identified" : null;
  const speed = h.moving_duration_s && h.distance_km ? (h.distance_km * 1000) / h.moving_duration_s : null;
  const from = w?.wind_direction ? ` ${w.wind_direction.toUpperCase()}` : w?.wind_direction_deg != null ? ` ${compass(w.wind_direction_deg)}` : "";
  const groups = [
    { title: null, stats: [
      { label: "Normalized power", value: h.weighted_power, unit: " W" },
      { label: "Max power", value: h.max_power, unit: " W" },
      { label: "Intensity factor", value: num(h.intensity_ratio, 2) },
      bike ? null : { label: "Avg power", value: h.avg_power, unit: " W" },
      { label: "Moving time", value: h.moving_duration_s != null ? hms(h.moving_duration_s) : null },
      bike && h.avg_power != null ? { label: "Avg speed", value: speed && kmh(speed), unit: " km/h" } : null,
      rec?.sport === "run" && h.gap_speed_ms ? { label: "Pace on the flat", value: pace(h.gap_speed_ms, "run"), sub: "hills evened out" } : null,
      bike ? { label: "Max speed", value: h.max_speed_ms ? kmh(h.max_speed_ms) : null, unit: " km/h" }
        : { label: "Fastest", value: h.max_speed_ms ? pace(h.max_speed_ms, rec?.sport) : null },
      { label: "Cadence", value: num(h.avg_cadence), unit: bike ? " rpm" : " spm" },
      { label: "Descent", value: h.elevation_loss_m >= FLAT_M ? whole(h.elevation_loss_m) : null, unit: " m" },
      { label: "Max HR", value: h.max_hr ?? (h.strap_hr?.measured_s >= 30 ? h.strap_hr.max : null), unit: " bpm", sub: sensor },
      { label: "Decoupling", value: num(h.hr_pace_decoupling, 1), unit: " %", sub: DRIFT[rec?.session_intent?.decoupling_basis] ?? null },
      { label: "Breathing", value: num(h.avg_respiration), unit: " /min" },
    ] },
    // Not where the score is one part the card's planned line already answers.
    { title: "Against the plan", stats: !scoreShown(ex, { omit: ["duration", "distance", "load"] }) ? [] : [
      { label: "Execution score", value: Math.round(ex.score), unit: " of 100", sub: scoreCaption(ex.components)[1] },
      ...(ex.components?.length > 1 ? scoreParts(ex.components).map((p) => ({ label: p.name, value: p.value, unit: " of 100" })) : []),
    ] },
    { title: "Weather", stats: [
      { label: "Feels like", value: w?.apparent_temp_c != null ? tempC(w.apparent_temp_c) : null },
      { label: "Wind", value: w?.wind_speed_ms != null ? `${windMs(w.wind_speed_ms)}${from}` : null },
      { label: "Humidity", value: num(w?.humidity_pct), unit: " %" },
    ] },
    { title: "Garmin's estimates", stats: [
      { label: "Garmin load", value: num(h.garmin_load) },
      { label: "Aerobic effect", value: num(h.aerobic_te, 1), unit: " of 5", sub: h.te_label_human },
      { label: "Anaerobic effect", value: num(h.anaerobic_te, 1), unit: " of 5" },
      { label: "VO₂max", value: num(h.vo2max, 1) },
      { label: "Calories", value: h.calories, unit: " kcal" },
      { label: "Sweat", value: h.water_estimated_ml, unit: " ml" },
    ] },
  ];
  return groups.map((g) => ({ ...g, stats: g.stats.filter((s) => s && s.value != null && s.value !== "—") }))
    .filter((g) => g.stats.length);
}
