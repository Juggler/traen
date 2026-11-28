// Numbers with their units, as every screen prints them (wiki/ui-ux.md, Copy): a pace "4:18 /km" or
// "1:38 /100 m", power "248 W", a distance "2.5 km", a total "4,210 TSS", a temperature "25.6 °C".
// Tabular figures are the CSS's job. The chart kit's numbers come through here too, so a unit reads
// the same on every card and on the activity's own screen.
const DASH = "—";
const MINUS = "−";

/** "+2.4" / "−1.1" with a true minus; a bare "0" for nothing. */
export function signed(value, digits = 0) {
  if (value == null || !Number.isFinite(value)) return DASH;
  const text = Math.abs(value).toFixed(digits);
  if (Number(text) === 0) return text;
  return (value > 0 ? "+" : MINUS) + text;
}

/**
 * A whole number with a thousands separator: 1 110 → "1,110". A half rounds to the even number, as
 * the server's takeaways round it (Python's round), so a chart and its takeaway say "218" together.
 */
export function whole(value) {
  if (value == null || !Number.isFinite(value)) return DASH;
  let n = Math.round(value);
  if (Math.abs(value % 1) === 0.5 && n % 2 !== 0) n -= 1;
  return n.toLocaleString("en-GB");
}

/**
 * A distance's number as the server writes it (`_text.py`'s `km_text`): a tenth under 10 km, where a
 * swim's week lives ("2.5"), and whole from there ("42", "1,204").
 */
export function km(value) {
  if (value == null || !Number.isFinite(value)) return DASH;
  return Math.round(value * 10) / 10 < 10 ? value.toFixed(1) : whole(value);
}

/** A total in its unit, as a card's sentence says one: "312 h", "1,204 km", "2.5 km", "4,210 TSS". */
export function total(value, unit) {
  if (value == null || !Number.isFinite(value)) return DASH;
  return unit === "km" ? `${km(value)} km` : `${whole(value)} ${unit}`;
}

/** A reading as a tooltip prints it: whole from 100, one decimal from 10, two below. */
export function reading(value) {
  if (value == null || !Number.isFinite(value)) return DASH;
  const abs = Math.abs(value);
  const digits = Number.isInteger(value) || abs >= 100 ? 0 : abs >= 10 ? 1 : 2;
  return value.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits }).replace(/^-/, MINUS);
}

/** The unit a pace is written in: "/100 m" for a swim, "/km" for anything else. */
export const paceUnit = (sport) => (sport === "swim" ? "/100 m" : "/km");

/** A speed (m/s) as the copy rules write a pace: "4:36 /km" (run, ride) or "1:41 /100 m" (swim). */
export function pace(speed, sport = "run") {
  if (!(speed > 0) || !Number.isFinite(speed)) return DASH;
  const s = Math.round((sport === "swim" ? 100 : 1000) / speed);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} ${paceUnit(sport)}`;
}

/** A speed (m/s) in km/h to a tenth, its number alone ("32.4"), for a cell that sets the unit apart. */
export function kmh(speed) {
  return speed > 0 && Number.isFinite(speed) ? fmtNum(speed * 3.6, 1) : DASH;
}

/** A recorded speed (m/s) as the activity screens print it: "32.4 km/h" on a ride, a pace otherwise. */
export function speedText(speed, sport) {
  if (sport !== "bike") return pace(speed, sport);
  const value = kmh(speed);
  return value === DASH ? DASH : `${value} km/h`;
}

/** A measure with its unit dropped, for an axis tick: "245", "4:36". */
export function bare(text) {
  return text.replace(/ W$| \/(?:km|100 m)$/, "");
}

/** A value in its unit: watts as "245 W", a speed as a pace. */
export function measure(value, unit, sport) {
  return unit === "W" ? `${whole(value)} W` : pace(value, sport);
}

/** "5km" → "5 km", "20min" → "20 min", "1mile" → "1 mile": an effort's anchor in the screen's words. */
export function anchorWords(anchor) {
  return String(anchor ?? "").replace(/^(\d+(?:\.\d+)?)([a-z]+)$/i, "$1 $2");
}

/** Metres in a distance as the plan wrote it ("1,500 m", "1.2 km"); null for anything else. */
export function metresOf(measure) {
  const m = /^(\d[\d,]*(?:\.\d+)?)\s*(k?m)$/u.exec(String(measure ?? "").trim());
  if (!m) return null;
  const n = Number(m[1].replace(/,/g, ""));
  return m[2] === "km" ? n * 1000 : n;
}

export function round(v, dp = 0) {
  if (v == null || !isFinite(v)) return v;
  const f = 10 ** dp;
  const r = Math.round(v * f) / f;
  return dp ? r : Math.round(v);
}

/** A recording's number, rounded to `dp` places, without a separator; a dash for none. */
export function fmtNum(v, dp = 0) {
  return v == null ? DASH : String(round(v, dp));
}

export const tempC = (v) => (v == null ? DASH : `${round(v, 1)} °C`);
export const windMs = (v) => (v == null ? DASH : `${round(v, 1)} m/s`);
/** An RPE the device stores ×10 (Borg CR10), as the athlete reads it: 35 → "3.5". */
export const borg = (rpe10) => (rpe10 == null ? DASH : String(round(rpe10 / 10, 1)));

const COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
export function compass(deg) {
  if (deg == null) return DASH;
  return COMPASS[Math.round((deg % 360) / 45) % 8];
}
