// Durations as the screens write them. A duration read on its own carries its unit
// (DESIGN.md, Copy; m003 UX-002): "45 min" under an hour, "1:30 h" from an hour (`fmtDuration`),
// never a bare "1:30" and never "45m", which reads as metres on a swim. A chart that names its unit
// once may write bare h:mm (`hhmm`); a recording's clock is h:mm:ss (`hms`); a step of a session is
// "45 s", "1:30 min", "10 min" (`stepDuration`); the hours a week aims for are "8–9:30 h" (`hoursText`),
// and the most a day holds "2 h", "1:30 h", "45 min" (`timeText`).
const DASH = "—";
const pad = (n) => String(n).padStart(2, "0");

/** Minutes as their figure and unit apart ("45" min, "1:30" h), for a figure that sets its unit
 *  smaller; null for no time at all. */
export function durationParts(min) {
  if (min == null || !(min > 0)) return null;
  const total = Math.round(min);
  if (total < 60) return { value: String(total), unit: "min" };
  return { value: `${Math.floor(total / 60)}:${pad(total % 60)}`, unit: "h" };
}

/** Minutes as one duration: "45 min", "1:30 h"; empty for no time at all. */
export function fmtDuration(min) {
  const p = durationParts(min);
  return p ? `${p.value} ${p.unit}` : "";
}

/** A chart's duration: as `fmtDuration`, "0 min" for none and a dash where there is no number. */
export function hm(minutes) {
  if (minutes == null || !Number.isFinite(minutes)) return DASH;
  return fmtDuration(minutes) || "0 min";
}

/** Minutes as bare h:mm, for a chart that names the unit once (the week strip); "Rest" for none.
 *  Whole minutes first, so 59.6 reads 1:00, never 0:60. */
export function hhmm(min) {
  if (!min) return "Rest";
  const total = Math.round(min);
  return `${Math.floor(total / 60)}:${pad(total % 60)}`;
}

function mmss(totalSeconds) {
  const s = Math.round(totalSeconds);
  return `${Math.floor(s / 60)}:${pad(s % 60)}`;
}

/** Seconds as a recording's clock: "2:05", "1:01:01". */
export function hms(seconds) {
  if (seconds == null || !isFinite(seconds)) return DASH;
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  if (!h) return mmss(s);
  return `${h}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`;
}

/** Seconds as a step of a session: "45 s" under a minute, "10 min" or "1:30 min" under an hour,
 *  "1:30 h" from an hour; never a decimal minute. The server's `duration_text` writes the same. */
export function stepDuration(seconds) {
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  if (s < 3600) return s % 60 ? `${mmss(s)} min` : `${s / 60} min`;
  return fmtDuration(s / 60);
}

// 9.5 hours reads 9:30, 8 reads 8: whole minutes first, so 8.999 is 9, never 8:60 (the server's ``_clock``).
export const hoursPart = (h) => {
  const minutes = Math.round(h * 60);
  const rest = minutes % 60;
  return rest ? `${Math.floor(minutes / 60)}:${pad(rest)}` : String(minutes / 60);
};

/** A day's time as the athlete gives it, its figure and unit apart: "2" h, "1:30" h, "45" min, "0" min. */
export const timeParts = (minutes) => (minutes < 60 ? { value: String(minutes), unit: "min" }
  : { value: hoursPart(minutes / 60), unit: "h" });

/** The same as one text, as the server writes it (traen/plan/my_week.py, `time_text`): "2 h", "1:30 h", "45 min". */
export function timeText(minutes) {
  const { value, unit } = timeParts(minutes);
  return `${value} ${unit}`;
}

/** The hours a week aims for as one figure ("5–6", unit "h"), or null without both bounds. */
export function hoursRange(min, max) {
  if (min == null || max == null) return null;
  const [lo, hi] = [hoursPart(min), hoursPart(max)];
  return { value: lo === hi ? lo : `${lo}–${hi}`, unit: "h" };
}

/** The hours a week aims for: "8 h", "8–9:30 h"; empty without a range. */
export function hoursText(min, max) {
  const range = hoursRange(min, max);
  return range ? `${range.value} ${range.unit}` : "";
}
