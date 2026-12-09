// Calendar dates and weeks as the screens write them, from "YYYY-MM-DD" strings: "Tue 14 May"
// (wiki/ui-ux.md, Copy), "5–11 Oct", "10 Oct 2024", "W41", and the ISO-week arithmetic a week's
// Monday needs. Computed in UTC on the date alone, so no zone moves a day; the viewer's own
// calendar day is `localToday`.
export const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// Monday-first day labels for the week-strip style views, in sentence case (m003 UX-002).
export const DOW_STRIP = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// The same days written out, for a screen reader's reading of a week strip.
export const DOW_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

const parts = (iso) => iso.slice(0, 10).split("-").map(Number);
const utc = (iso) => {
  const [y, m, d] = parts(iso);
  return new Date(Date.UTC(y, m - 1, d));
};

export function addDays(iso, n) {
  const [y, m, d] = parts(iso);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

/** Days since 1970-01-01 for an ISO date ("2026-09-29"), in UTC, so no DST drift. */
export function dayNumber(iso) {
  const [y, m, d] = parts(iso);
  return Math.round(Date.UTC(y, m - 1, d) / 86_400_000);
}

// The viewer's *local* calendar date as "YYYY-MM-DD". Uses local date
// components, never toISOString() (which is UTC and would roll the day back in
// positive-offset zones around local midnight). This is the live "today" the
// schedule tabs resolve against, instead of the date frozen into the snapshot
// at push time. Defaults to now at call time; given an instant (`new Date(iso)`),
// it is that instant's day for the viewer, as a device's "seen" stamp reads.
export function localToday(d = new Date()) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** "Sat 10 Oct" (with " 2024" when `year`) for an ISO date, or the date part of an ISO date-time. */
export function fmtDate(iso, { year = false } = {}) {
  const [y, m, d] = parts(iso);
  return `${DOW[utc(iso).getUTCDay()]} ${d} ${MON[m - 1]}${year ? " " + y : ""}`;
}

/** "10 Oct" for an ISO date. */
export function shortDate(iso) {
  const [, m, d] = parts(iso);
  return `${d} ${MON[m - 1]}`;
}

/** "10 Oct 2024" for an ISO date, a personal best's day: a record may be years old. */
export function fullDate(iso) {
  return `${shortDate(iso)} ${iso.slice(0, 4)}`;
}

export function dayRange(startIso, endIso) {
  const [, sm, sd] = parts(startIso);
  const [, em, ed] = parts(endIso);
  return sm === em ? `${sd}–${ed} ${MON[sm - 1]}` : `${sd} ${MON[sm - 1]} – ${ed} ${MON[em - 1]}`;
}

/**
 * A span of days, both included: "8–11 Dec", "28 Nov – 2 Dec", one day "8 Dec". Given `todayIso`, the
 * year rule of the server's `day_span` (traen/pages/dashboard/_text.py): the year is named where it is
 * not today's, "8–11 Mar 2025", and a span over the turn of a year names its first year,
 * "30 Dec 2025 – 2 Jan". Without it no year, for a list that names the year itself.
 */
export function spanLabel(firstIso, lastIso, todayIso = null) {
  const [fy, fm, fd] = parts(firstIso);
  const [ly, lm, ld] = parts(lastIso);
  const year = todayIso && ly !== parts(todayIso)[0] ? ` ${ly}` : "";
  if (firstIso === lastIso) return `${shortDate(firstIso)}${year}`;
  if (fy === ly && fm === lm) return `${fd}–${ld} ${MON[lm - 1]}${year}`;
  const lead = `${shortDate(firstIso)}${todayIso && fy !== ly ? ` ${fy}` : ""}`;
  return `${lead} – ${ld} ${MON[lm - 1]}${year}`;
}

/** A week's days: "28 Sep – 4 Oct", "5–11 Oct". */
export const weekDates = (week) => dayRange(week.start_date, week.end_date);

/** "W41" from "2026-W41". */
export function weekLabel(isoWeek) {
  return isoWeek ? `W${isoWeek.slice(-2)}` : "";
}

/** The Monday of the ISO week that holds `iso` ("YYYY-MM-DD"). */
export function mondayOf(iso) {
  const weekday = (utc(iso).getUTCDay() + 6) % 7; // Monday 0 … Sunday 6
  return addDays(iso, -weekday);
}

/** The ISO week number of the week that starts on `monday`. */
export function isoWeekNumber(monday) {
  const thursday = addDays(monday, 3);
  const [y] = parts(thursday);
  const dayOfYear = (utc(thursday) - Date.UTC(y, 0, 1)) / 86_400_000;
  return Math.floor(dayOfYear / 7) + 1;
}

/** "2026-W43" for the week that starts on `monday`. */
export function isoWeekLabel(monday) {
  const thursdayYear = Number(addDays(monday, 3).slice(0, 4));
  return `${thursdayYear}-W${String(isoWeekNumber(monday)).padStart(2, "0")}`;
}

/** The Monday of an ISO week ("2026-W43"). */
export function mondayForWeek(isoWeek) {
  const [year, week] = isoWeek.split("-W").map(Number);
  return addDays(mondayOf(`${year}-01-04`), (week - 1) * 7);
}

// Quiet top-bar freshness stamp: time-of-day if the snapshot is from today,
// otherwise the calendar day. Precision beyond the minute is noise.
export function updatedStamp(generatedAtIso, now = new Date()) {
  if (!generatedAtIso) return "";
  const d = new Date(generatedAtIso);
  if (Number.isNaN(d.getTime())) return "";
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  if (sameDay) return `Updated ${hm}`;
  return `Updated ${DOW[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}, ${hm}`;
}
