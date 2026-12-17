// Profile's Garmin card (GarminCard.svelte): its two calls and its words. GET /api/garmin says whether the
// scheduled sync reads Garmin through the athlete's Garmin key ("key") or Garmin is not connected ("none"), and
// what is known of a saved key (never the key itself). PUT /api/garmin/key sends a key the athlete
// pasted, once: the server checks it with Garmin and answers the same body with `check` ("accepted", or
// "unchecked" when Garmin could not be reached), or refuses it with a 422 whose `detail` is a sentence. The key
// goes in the request's body only, never in a URL, a log or an answer.
// The token relay (WORKLOG D290): a Google Apps Script web app in the athlete's own account that asks Garmin for the
// day-long token traen's server is refused. The card hands over its script (garmin-token-relay.gs) and takes its
// address: PUT /api/garmin/relay checks the relay with the stored key and answers the same body (a 422 sentence when
// the address or the relay is wrong); DELETE /api/garmin/relay removes it. The address is never shown again.
import RELAY_SCRIPT from "./garmin-token-relay.gs?raw";
import { failureLine, fetchJson } from "./api.js";
import { addDays, fullDate, localToday, shortDate } from "./dates.js";
import { count } from "./words.js";

/** The status as the server holds it now. */
export const loadGarmin = () => fetchJson("/api/garmin", { cache: "no-store" });

/** Send the key, and the day it expires ("YYYY-MM-DD", or null when not given). The server checks the key with
 *  Garmin before it answers, through the athlete's relay and then directly (D290), so the call waits longest. Storing a key sets a state, so a
 *  replay after a dropped connection is safe (`retry`). An answer cut off resolves to `{}` (fetchJson). */
export const saveGarminKey = (key, expiresOn) => fetchJson("/api/garmin/key", {
  method: "PUT", headers: { "content-type": "application/json" },
  body: JSON.stringify({ key, expires_on: expiresOn || null }), timeout: 120000, retry: true,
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
  none: "Garmin is not connected",
};

/** Whether the scheduled sync reads Garmin through the athlete's key, in words. */
export const routeLine = (route) => ROUTE_LINE[route] ?? ROUTE_LINE.none;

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

/** The relay's script, as the athlete pastes it into Google Apps Script. */
export { RELAY_SCRIPT };

/** Google's page that starts a new Apps Script project. */
export const NEW_SCRIPT_URL = "https://script.google.com/home/projects/create";

/** Send the relay's address. The server asks the relay for a token before it answers, and Apps Script starts a cold
 *  script slowly, so the call waits as long as a key's. Storing it sets a state (`retry`). */
export const saveGarminRelay = (url) => fetchJson("/api/garmin/relay", {
  method: "PUT", headers: { "content-type": "application/json" },
  body: JSON.stringify({ url }), timeout: 120000, retry: true,
});

/** Remove the relay: the next token is asked of Garmin directly. */
export const removeGarminRelay = () => fetchJson("/api/garmin/relay", { method: "DELETE", retry: true });
