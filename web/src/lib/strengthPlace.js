// Where the athlete is in a strength session's log, kept in this browser: the set on screen and what its form holds,
// the rest that runs, the set an Undo takes back, the exercise open in the list, and sets not on the server yet. A
// reload, a phone that locks and drops the page, or a visit to an exercise's history comes back to it. The sets
// themselves live on the server; this is only the way back to them.

const KEY = "traen.strength.log.v1";
/** How long a place is worth coming back to; and how long what a save still needs is kept: sets not sent, when the last
 *  one was done (a clock left running ends there), and whether the log is what marked the session done. */
const PLACE_MS = 6 * 3600_000;
const LOG_MS = 7 * 86400_000;
const OF_THE_LOG = ["unsent", "lastAt", "marked"];

function read(storage) {
  try { return JSON.parse(storage.getItem(KEY)) ?? {}; } catch { return {}; }
}

const storageOrNull = () => {
  try { return globalThis.localStorage ?? null; } catch { return null; }
};

/** The session's place, without what has lapsed; {} when none is kept. */
export function readPlace(id, { storage = storageOrNull(), now = Date.now() } = {}) {
  const { kept_at, ...place } = read(storage)[id] ?? {};
  if (kept_at == null || now - kept_at >= LOG_MS) return {};
  return now - kept_at < PLACE_MS ? place : Object.fromEntries(Object.entries(place).filter(([field]) => OF_THE_LOG.includes(field)));
}

/** Keep the session's place, or let it go when it holds nothing. Lapsed places of other sessions go with it. */
export function keepPlace(id, place, { storage = storageOrNull(), now = Date.now() } = {}) {
  const held = Object.fromEntries(Object.entries(place).filter(([, value]) => value != null));
  const all = Object.fromEntries(Object.entries(read(storage)).filter(([key, one]) => key !== id && now - one.kept_at < LOG_MS));
  if (Object.keys(held).length) all[id] = { ...held, kept_at: now };
  try { storage.setItem(KEY, JSON.stringify(all)); } catch { /* storage refused or full: the place lives on this screen only */ }
}
