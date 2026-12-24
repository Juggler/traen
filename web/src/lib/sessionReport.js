// The post-session record's client logic, extracted from SessionReportCard so it
// can be tested without a DOM.
//
// The extraction is not tidiness. Three of the four P1 defects in this card were
// invisible to the REST tests and unreachable from an SSR-only component test:
// the queue was handed the wrong shape (so no edit could ever save), the
// activity key was read live instead of captured (so a save in flight during a
// navigation wrote onto the wrong session), and `undefined` was collapsed into
// `null` (so a slow GET erased the record). Each is now a function with a name
// and a test.

import { createStrengthSaveQueue } from "./strength.js";

export const FUELLING_FIELDS = ["carbs_g", "fluid_ml", "sodium_mg", "gi_severity", "gi_note"];

/** The 60-minute FUELLING_BANDS boundary, mirrored here ONLY to decide whether to
 *  render the fuelling half. The server owns the number and the band; nothing is
 *  scored client-side. */
export const FUELLING_OFFERED_MINUTES = 60;

/** Whether the record card offers its fuelling block — gap 9 §2.7's two-arm
 *  trigger, second arm live since gap 12: the duration boundary, OR a planned
 *  session carrying a structured fuelling prescription. A 45-minute session the
 *  plan prescribed a dose for offers the block; everything else behaves as
 *  before. */
export function fuellingOffered(durationMinutes, plannedFuelling = null) {
  return (durationMinutes ?? 0) >= FUELLING_OFFERED_MINUTES || plannedFuelling != null;
}

/** One human-readable line for a prescribed fuelling dose — "60 g/h ·
 *  500-750 ml/h · sodium 300 mg/h". Mirrors FuellingPlan.summary() server-side;
 *  a range with one open side renders as ">=" / "<=". Returns "" for no plan. */
export function fuellingPlanLabel(plan) {
  if (!plan) return "";
  const range = (r, unit) => {
    if (!r) return null;
    if (r.min != null && r.max != null)
      return r.min === r.max ? `${r.min} ${unit}` : `${r.min}-${r.max} ${unit}`;
    if (r.min != null) return `≥${r.min} ${unit}`;
    if (r.max != null) return `≤${r.max} ${unit}`;
    return null;
  };
  return [
    range(plan.carbs_g_per_h, "g/h"),
    range(plan.fluid_ml_per_h, "ml/h"),
    plan.sodium_mg_per_h ? `sodium ${range(plan.sodium_mg_per_h, "mg/h")}` : null,
  ].filter(Boolean).join(" · ");
}

/** Whether the card asks about the session's hardest part: a run's or a ride's, the two sports whose best
 *  efforts traen reads. */
export const hardestPartOffered = (sport) => sport === "run" || sport === "bike";

/** The hardest part's answers, easiest first, by the word the server stores (`EffortLabel`). */
export const EFFORT_LABELS = { normal: "Normal", hard: "Hard", race: "Race", all_out: "All out" };
/** The minutes offered for how much longer it could have been held; the last means that or more. */
export const RESERVE_MINUTES = [0, 1, 2, 5, 10, 20, 30, 60];

/** The hardest part as one line, "Hardest part: hard, fresh, 5 more minutes in you"; "" when nothing of it was
 *  answered. Their Claude may have recorded any one answer alone. */
export function hardestPartLine({ effort_label: label, fresh, minutes_in_reserve: minutes }) {
  const said = [];
  if (label) said.push(EFFORT_LABELS[label].toLowerCase());
  if (fresh === true || fresh === false) said.push(fresh ? "fresh" : "not fresh");
  if (minutes !== "" && minutes != null && label !== "all_out") {
    const more = minutes === 1 ? "minute" : "minutes";
    said.push(minutes === 0 ? "nothing left" : minutes === RESERVE_MINUTES.at(-1) ? `${minutes} ${more} or more in you`
              : `${minutes} more ${more} in you`);
  }
  return said.length ? `Hardest part: ${said.join(", ")}` : "";
}

export const emptyReportDraft = () => ({
  session_rpe: "", feel: "", notes: "",
  effort_label: "", fresh: "", minutes_in_reserve: "",
  carbs_g: "", fluid_ml: "", sodium_mg: "", gi_severity: "", gi_note: "",
});

/** Four states, never two.
 *
 * `undefined` (the GET has not landed) and `null` (it landed, no record exists)
 * mean opposite things to the hydrator: one must wait, the other must proceed.
 * Collapsing them with `?? null` hydrated a blank draft immediately, marked it
 * hydrated, then refused the real record when it arrived — after which the first
 * autosave sent explicit nulls for every field and erased what the athlete had
 * written.
 *
 * `"error"` is the fourth, and it is terminal rather than a slower `"loading"`:
 * nothing re-requests on its own, so a card that stayed on "Loading…" left the
 * athlete with no way at all to record the session they had just finished. */
export function reportLoadState(stored, error = null) {
  if (stored !== undefined) return stored === null ? "empty" : "loaded";
  return error ? "error" : "loading";
}

/** Whether the form may be edited. Both unsettled states gate EVERY control —
 *  including the fuelling disclosure — because a pre-hydration edit is silently
 *  overwritten the moment a later fetch succeeds. */
export const reportIsEditable = (state) => state === "empty" || state === "loaded";

/** Whether the card fills its draft from the store now: once the GET has landed, and only
 *  until the athlete edits (`touched`). Nothing marks the card hydrated while the GET is in
 *  flight, so a record that lands late still fills it; one that lands after an edit (the
 *  athlete's Claude wrote it, a refresh brought it) never overwrites what they are typing. */
export const shouldHydrate = (state, touched) => !touched && state !== "loading";

/** Fill a draft from a stored record. Returns whether fuelling should open. */
export function hydrateReportDraft(draft, stored) {
  if (!stored) return false;
  draft.session_rpe = stored.session_rpe ?? "";
  draft.feel = stored.feel ?? "";
  draft.notes = stored.notes ?? "";
  draft.effort_label = stored.effort_label ?? "";
  draft.fresh = stored.fresh ?? "";
  draft.minutes_in_reserve = stored.minutes_in_reserve ?? "";
  const f = stored.fuelling ?? {};
  for (const name of FUELLING_FIELDS) draft[name] = f[name] ?? "";
  // `!= null`, not truthiness: a recorded 0 must still open the panel, or the
  // athlete who logged "I took nothing" sees an empty collapsed form and cannot
  // tell their answer was kept.
  return f.carbs_g != null || f.fluid_ml != null || f.gi_severity != null;
}

// "" means the athlete cleared the field — an explicit null the server must act
// on, not an absence. 0 is a REAL value and must survive: `|| null` would turn a
// recorded zero intake into "not recorded", the exact bias the server-side rate
// calculation refuses to introduce.
const num = (v) => (v === "" || v === null || v === undefined ? null : Number(v));
const str = (v) => (v === "" || v === null || v === undefined ? null : String(v));

/** The hardest part's three answers alone, as Today's question sends them (EffortAsk): the record's other fields
 *  stay as they are, since the patch leaves out what it does not name. */
export const hardestPartPayload = (draft) => ({
  effort_label: str(draft.effort_label),
  fresh: draft.fresh === "" ? null : draft.fresh,
  minutes_in_reserve: num(draft.minutes_in_reserve),
});

/** The exact JSON body sent to `PUT /activities/{key}/report`.
 *
 * Fuelling keys are OMITTED when the card does not offer fuelling — omitted, not
 * null. The patch is tri-state on the server, so sending nulls for a half the
 * athlete was never shown would clear whatever a longer earlier version of the
 * same session recorded. The hardest part's three go out only once the athlete has answered one here
 * (`hardestEdited`): most open the card for a rating or a note, and an answer their Claude recorded meanwhile
 * must survive that save. */
export function reportPayload(draft, { fuellingOffered = false, hardestEdited = false } = {}) {
  const body = {
    session_rpe: num(draft.session_rpe),
    feel: num(draft.feel),
    notes: str(draft.notes),
  };
  if (hardestEdited) Object.assign(body, hardestPartPayload(draft));
  if (fuellingOffered) {
    body.carbs_g = num(draft.carbs_g);
    body.fluid_ml = num(draft.fluid_ml);
    body.sodium_mg = num(draft.sodium_mg);
    body.gi_severity = num(draft.gi_severity);
    body.gi_note = str(draft.gi_note);
  }
  return body;
}

/** Bind a draft to the autosave queue for ONE activity.
 *
 * `key` is a value, not a getter, and that is the whole point: `destroy()`
 * DRAINS a pending save, so an autosave still in flight when the athlete
 * navigates away resolves against the activity this queue was built for. Reading
 * a live key there wrote session A's effort onto session B.
 *
 * The queue destructures `{ payload, issues }` from `snapshot()` and awaits a
 * BOOLEAN from `save()`. Passing the raw body and the raw promise instead — the
 * first cut — called `save(undefined)` on every edit and then threw on
 * `issues.length`, so nothing the athlete typed ever reached the server. */
export function createReportSaveQueue({ key, read, put, onState = () => {}, delay }) {
  return createStrengthSaveQueue({
    snapshot: () => ({ payload: read(), issues: [] }),
    save: async (payload) => {
      try {
        await put(key, payload);
        return true;
      } catch {
        return false;  // the queue reports "error"; the draft is left untouched
      }
    },
    onState,
    ...(delay === undefined ? {} : { delay }),
  });
}
