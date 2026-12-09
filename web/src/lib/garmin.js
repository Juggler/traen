// Profile's Garmin card (GarminCard.svelte): its two calls and its words. GET /api/garmin says which route the
// scheduled sync reads Garmin through ("sign_in", the old unofficial sign-in; "key", the athlete's Garmin key;
// "none") and what is known of a saved key (never the key itself). PUT /api/garmin/key sends a key the athlete
// pasted, once: the server checks it with Garmin and answers the same body with `check` ("accepted", or
// "unchecked" when Garmin could not be reached), or refuses it with a 422 whose `detail` is a sentence. The key
// goes in the request's body only, never in a URL, a log or an answer.
import { failureLine, fetchJson } from "./api.js";
import { addDays, fullDate, localToday, shortDate } from "./dates.js";
import { count } from "./words.js";

/** The status as the server holds it now. */
export const loadGarmin = () => fetchJson("/api/garmin", { cache: "no-store" });

/** Send the key, and the day it expires ("YYYY-MM-DD", or null when not given). The server checks the key with
 *  Garmin before it answers, so the call waits as long as the slow reads do. Storing a key sets a state, so a
 *  replay after a dropped connection is safe (`retry`). An answer cut off resolves to `{}` (fetchJson). */
export const saveGarminKey = (key, expiresOn) => fetchJson("/api/garmin/key", {
  method: "PUT", headers: { "content-type": "application/json" },
  body: JSON.stringify({ key, expires_on: expiresOn || null }), timeout: 60000, retry: true,
});

/** The expiry the form starts with: a year from the viewer's today, Garmin's longest choice. 365 days, so a year
 *  across a 29 February ends a day early rather than a day late. */
export const yearFromToday = (today = localToday()) => addDays(today, 365);

/** A day as Profile writes it: "9 Dec" this year, "9 Dec 2027" in another. */
export function garminDay(iso, today = localToday()) {
  return iso.slice(0, 4) === today.slice(0, 4) ? shortDate(iso) : fullDate(iso);
}

const ROUTE_LINE = {
  key: "Synced through your Garmin key",
  sign_in: "Synced through the old Garmin sign-in",
  none: "Garmin is not connected",
};

/** Which route the scheduled sync reads Garmin through, in words. */
export const routeLine = (route) => ROUTE_LINE[route] ?? ROUTE_LINE.none;

/** What a key saved but not yet in use is waiting for: the comparison with the old sign-in, when that route runs. */
export function waitingLine(status, today = localToday()) {
  const saved = garminDay(status.key.saved_on, today);
  return status.route === "sign_in"
    ? `Your key, saved ${saved}, is being checked against the old sign-in. It takes over once both agree.`
    : `Your key, saved ${saved}, is not in use yet.`;
}

/** The warning a key 30 days or less from its expiry carries, or null. */
export function expiryWarning(key) {
  const days = key?.expires_in_days;
  if (days == null || days > 30) return null;
  const when = days < 0 ? "has expired" : days === 0 ? "expires today" : days === 1 ? "expires tomorrow"
    : `expires in ${count(days, "day")}`;
  return `Your Garmin key ${when}. Create a new one and paste it here.`;
}

/** What a save that failed says: Garmin's refusal as the server words it (a 422 whose detail is a sentence), else
 *  who is to blame (failureLine). A sentence that holds the key it refused is never shown. */
export function refusalLine(error, sent) {
  const detail = error?.data?.detail;
  const refused = Number(error?.status) === 422;
  const said = refused && typeof detail === "string" && detail.trim() && !(sent && detail.includes(sent));
  // The body's own check (too short, a space or a character a header can't carry): a paste slip.
  const malformed = refused && Array.isArray(detail) && detail.some((d) => Array.isArray(d?.loc) && d.loc.includes("key"));
  return said ? detail : malformed ? KEY_MALFORMED : failureLine(error);
}

export const KEY_MALFORMED = "That isn’t a whole Garmin key. Copy it again from Garmin Connect and paste it here.";
