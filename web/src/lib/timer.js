// The session stopwatch, browser side.
//
// The server owns the start instant and does the elapsed arithmetic
// (traen/interactions/store.py) — these helpers only carry its last reading
// forward with the time the browser has watched pass since. So a phone whose
// clock is ten minutes out still counts the right number of seconds, and a
// reload picks the clock back up from the row rather than from anything the tab
// was holding.

// The bounds StrengthCompletionLog.duration_minutes accepts. Proposing a value
// the API would reject is worse than proposing a clamped one.
const DURATION_MIN = 1;
const DURATION_MAX = 600;

/**
 * Seconds on the clock right now, for a timer reading stamped with the client
 * time it arrived (`received_at`). A finished timer holds its frozen total.
 */
export function elapsedSeconds(timer, nowMs) {
  if (!timer) return null;
  if (!timer.running) return timer.elapsed_seconds ?? null;
  const since = Math.max(0, (nowMs - timer.received_at) / 1000);
  return (timer.elapsed_seconds ?? 0) + since;
}

/** "7:04" under the hour, "1:07:04" over it. */
export function formatElapsed(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const pad = (value) => String(value).padStart(2, "0");
  return hours
    ? `${hours}:${pad(minutes)}:${pad(total % 60)}`
    : `${minutes}:${pad(total % 60)}`;
}

/**
 * The whole minutes the duration field should propose. Clamped to the schema's
 * range: a start left running overnight proposes 600, not a rejected save — and
 * the athlete can type over it either way.
 */
export function elapsedMinutes(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return null;
  return Math.min(DURATION_MAX, Math.max(DURATION_MIN, Math.round(seconds / 60)));
}
