// The shoes on the screens (WP45 PR 2). The readers are pure: what a planned run, a recorded run and Profile's card show,
// from the page's payload and this tab's own writes still on their way (`shoeWrites`, below). Every sentence that
// carries a rule (the rule line, the warning, "Pick the shoe you test in.") comes from the server as it is;
// nothing here composes one.
//
// The shoe writes (WP45 PR 2): a planned run's shoe, a recorded run's, and the athlete's own shoes. A run's
// shoe is set optimistically, as a completion tick is (interactions.svelte.js): the screen shows the choice at
// once, takes it back when the server refuses, and on success the pages are read again (`planVersion`), since
// a shoe moves the distances Profile shows and the shoe Today and the session name. The overlay is read only
// while the page's payload does not yet carry the choice (the readers above), and is dropped the first time a
// screen that shows the run sees a payload that carries it (`settleShoeWrites`): from then on the payload is
// the run's, so a later change elsewhere (another device, a rewritten pick) shows.
import { failureLine, fetchJson } from "./api.js";
import { interactions } from "./interactions.svelte.js";
import { capitalised, count } from "./words.js";

/** Where a recorded run's shoe came from (`RecordedShoe.source`), in the screen's words. */
export const SOURCE_LINE = {
  athlete: "Your choice",
  session_athlete: "From the planned session",
  session_job: "From the planned session, not confirmed",
};

/** A shoe's distance in whole kilometres: a shoe at 799.6 km has not reached 800. */
export function wholeKm(km) {
  return Math.floor(Number(km) || 0);
}

/** "1 run", "3 runs". */
export function runCount(n) {
  return count(n, "run");
}

/** The type as a row names it: "Max-cushion shoe" from its word "max-cushion shoe". */
export const typeLabel = capitalised;

// Whether a payload carries this tab's own choice: the athlete's, with the same shoe (or none) for a run's
// shoe (`by`: who the payload says chose it); the athlete's same kind, or traen's reading for none, for its kind.
const shoeCarried = (view, local, by) => by === "athlete" && (view.shoe?.id ?? null) === local.shoe_id;
const kindCarried = (view, localKind) => (localKind.kind === null ? view.kind_source !== "athlete"
  : view.kind_source === "athlete" && (view.kind ?? null) === localKind.kind);

/**
 * A planned run's shoe as shown: the payload's `PlannedShoe`, or this tab's own choice while the payload does
 * not yet carry it (`local`: `{ shoe_id }`, the athlete's, written or on its way). Null for a run that takes
 * no shoe here.
 */
export function plannedShown(view, local, localKind) {
  if (!view) return null;
  const options = view.options ?? [];
  const kind = kindShown(view, localKind);
  if (local && !shoeCarried(view, local, view.chosen_by)) {
    const shoe = options.find((o) => o.id === local.shoe_id) ?? null;
    return {
      shoe, chosenBy: shoe ? "athlete" : null, ruleLine: null, notConfirmed: false,
      emptyLine: view.prompt ?? "No shoe yet",
      // The warning is the server's sentence for the shoe it names; another shoe's arrives with the refetch.
      warning: shoe && shoe.id === view.shoe?.id ? view.warning : null,
      options, ...kind,
    };
  }
  return {
    shoe: view.shoe ?? null, chosenBy: view.chosen_by ?? null, ruleLine: view.rule_line ?? null,
    notConfirmed: view.chosen_by === "job", emptyLine: view.prompt ?? "No shoe yet",
    warning: view.warning ?? null, options, ...kind,
  };
}

/**
 * A planned run's kind of run (WP46 PR 3, part 2): the payload's kind, its label and whether the athlete set
 * it, or this tab's own change on its way (`localKind`: `{ kind }`, null for traen's reading) while the payload
 * does not yet carry it. `kindValue` is the control's value: the athlete's kind, or "" for traen's reading.
 * `kinds` are the kinds the control lists, as served (never Test).
 */
export function kindShown(view, localKind) {
  const kinds = view.kinds ?? [];
  let kind = view.kind ?? null;
  let kindLabel = view.kind_label ?? null;
  // The server's line: "Read as: <label>" where the model read the kind, "Kind: <label>" elsewhere.
  let kindLine = view.kind_line ?? null;
  let kindSetByYou = view.kind_source === "athlete";
  if (localKind && !kindCarried(view, localKind)) {
    if (localKind.kind === null) {
      kindSetByYou = false;
    } else {
      kind = localKind.kind;
      kindLabel = kinds.find((k) => k.kind === localKind.kind)?.label ?? kindLabel;
      kindLine = kindLabel ? `Kind: ${kindLabel}` : null; // the athlete's kind is never "Read as"
      kindSetByYou = true;
    }
  }
  return { kind, kindLabel, kindLine, kindSetByYou, kindValue: kindSetByYou ? kind : "", kinds };
}

/**
 * A planned run's shoe in one short line, for a row that opens the session (Today's other sessions, the next
 * session on a rest day), where it is read, not changed: "Shoe: Soft pair, not confirmed", the test's prompt,
 * or "No shoe yet". Empty for a run that shows no shoe.
 */
export function shoeLine(view, local) {
  const shown = plannedShown(view, local);
  if (!shown) return "";
  if (!shown.shoe) return shown.emptyLine;
  return `Shoe: ${shown.shoe.name}${shown.notConfirmed ? ", not confirmed" : ""}`;
}

/** A recorded run's shoe as shown: the payload's `RecordedShoe`, or this tab's own choice on its way. */
export function recordedShown(view, local) {
  if (!view) return null;
  const options = view.options ?? [];
  if (local && !shoeCarried(view, local, view.source)) {
    const shoe = options.find((o) => o.id === local.shoe_id) ?? null;
    return {
      shoe, source: "athlete", sourceLine: SOURCE_LINE.athlete, notConfirmed: false, addsNothing: false,
      warning: shoe && shoe.id === view.shoe?.id ? view.warning : null, options,
    };
  }
  return {
    shoe: view.shoe ?? null, source: view.source ?? null,
    sourceLine: view.shoe ? SOURCE_LINE[view.source] ?? null : null,
    notConfirmed: view.source === "session_job", addsNothing: !!view.adds_nothing,
    warning: view.warning ?? null, options,
  };
}

/** Profile's card split for its two lists: the active shoes in order, and the retired ones apart. */
export function splitShoes(shoes) {
  const list = shoes ?? [];
  return { active: list.filter((s) => !s.retired), retired: list.filter((s) => s.retired) };
}

/** One shoe with a change applied, as the card shows it before the server answers. */
export function withChange(shoe, changes) {
  const next = { ...shoe, ...changes };
  if ("retired" in changes && changes.retired) next.first_choice = false;
  return next;
}

/** The card's list with a change on one shoe; a first choice takes the mark from its type's other shoe. */
export function changeInList(shoes, id, changes) {
  const target = shoes.find((s) => s.id === id);
  if (!target) return shoes;
  const next = withChange(target, changes);
  return shoes.map((s) => {
    if (s.id === id) return next;
    if (next.first_choice && !s.retired && s.shoe_type === next.shoe_type) return { ...s, first_choice: false };
    return s;
  });
}

/**
 * "Which shoe for which run" (WP46 PR 2) with one row set by the athlete, as the card shows it before the server
 * answers: the chosen shoe, set by you, no stand-in or retired mark. `shoe` null (back to traen's order) keeps
 * the row's shoe until the answer names the order's.
 */
export function tableWithPin(table, kind, shoe) {
  return (table ?? []).map((row) => {
    if (row.kind !== kind) return row;
    if (!shoe) return { ...row, set_by_you: false };
    return { ...row, shoe, set_by_you: true, stand_in: null, retired_note: null };
  });
}

/**
 * The rows whose shoe changed between two tables, after a shoe was added or retired: kind -> the mark the card
 * shows until it is read again. A retirement says "Changed: <name> retired" (the server's own sentence for a
 * pin it ended); an addition says "Changed".
 */
export function changedRows(before, after, retiredName = null) {
  const was = Object.fromEntries((before ?? []).map((row) => [row.kind, row.shoe?.id ?? null]));
  const marks = {};
  for (const row of after ?? []) {
    if (!(row.kind in was) || was[row.kind] === (row.shoe?.id ?? null)) continue;
    marks[row.kind] = retiredName ? `Changed: ${retiredName} retired` : "Changed";
  }
  return marks;
}

/**
 * The add or edit form's fields as the API takes them, or `{ error }` naming what to fix. Warn-at stays
 * empty unless filled (null), and is a whole number of kilometres when it is.
 */
export function shoeBody(fields, { edit = false } = {}) {
  const name = String(fields.name ?? "").trim();
  if (!name) return { error: "Give the shoe a name." };
  if (name.length > 60) return { error: "Keep the name to 60 characters." };
  const startText = String(fields.starting_km ?? "").trim();
  const starting = startText === "" ? 0 : Number(startText);
  if (!Number.isFinite(starting) || starting < 0) return { error: "The distance already run is a number of km, 0 or more." };
  const warnText = String(fields.warn_at_km ?? "").trim();
  let warn = null;
  if (warnText !== "") {
    warn = Number(warnText);
    if (!Number.isInteger(warn) || warn <= 0) return { error: "Warn at is a whole number of km, or empty." };
  }
  const body = { name, shoe_type: fields.shoe_type, starting_km: starting, warn_at_km: warn };
  if (!edit) body.first_choice = !!fields.first_choice;
  return { body };
}

/**
 * The sentence of a write that did not land: the fields a 422 names, else a refusal's own sentence (a
 * 4xx whose detail is one), else what api.js's failureLine says (a 422 of the whole body, `loc`
 * `["body"]`, which names no field; a 5xx; no answer).
 */
export function writeError(e) {
  const detail = e?.data?.detail;
  const named = (d) => (Array.isArray(d?.loc) && d.loc.length > 1 ? d.loc[d.loc.length - 1] : null);
  const fields = Array.isArray(detail) ? detail.map(named).filter((f) => typeof f === "string") : [];
  if (fields.length) return `Check ${fields.join(", ").replaceAll("_", " ")}.`;
  const status = Number(e?.status);
  return status >= 400 && status < 500 && typeof detail === "string" && detail ? detail : failureLine(e);
}

export const shoeWrites = $state({
  sessions: {}, // session id -> { shoe_id }: the athlete's choice, written or on its way
  activities: {}, // activity key -> { shoe_id }
  // session id -> the server's offer after a change (`KindOffer`), `taken: true` once the pin is set (WP46 PR 2).
  // Held here, not in the component, so the pages' refetch after the write does not drop it.
  offers: {},
  kinds: {}, // session id -> { kind }: the athlete's kind of run (null: traen's reading), written or on its way
  busy: {}, // "session:<id>" | "activity:<key>" | "shoe:<id>" | "add" | "kind:<kind>" -> true while a write is out
  errors: {}, // the same keys -> the refused write's sentence
});

/** Test seam: empty every map of `shoeWrites` (the module is shared by a file's tests). */
export function resetShoeWrites() {
  for (const map of Object.keys(shoeWrites)) shoeWrites[map] = {};
}

function mark(map, key, value) {
  const next = { ...shoeWrites[map] };
  if (value === undefined) delete next[key];
  else next[key] = value;
  shoeWrites[map] = next;
}

/**
 * Drop this tab's own choice for a run (`kind`: "session" for a planned run, "activity" for a recorded one)
 * once the run's payload carries it (`view`, as the readers above take it): from then on the payload is the
 * run's shoe and kind, whoever changes them next. A reader runs inside a derived, which may not write, so
 * every screen that reads the overlay calls this from an effect.
 */
export function settleShoeWrites(kind, id, view) {
  if (!view) return;
  if (kind === "activity") {
    const local = shoeWrites.activities[id];
    if (local && shoeCarried(view, local, view.source)) mark("activities", id, undefined);
    return;
  }
  const local = shoeWrites.sessions[id];
  if (local && shoeCarried(view, local, view.chosen_by)) mark("sessions", id, undefined);
  const localKind = shoeWrites.kinds[id];
  if (localKind && kindCarried(view, localKind)) mark("kinds", id, undefined);
}

const json = (method, body) => ({
  method, headers: { "content-type": "application/json" }, body: JSON.stringify(body),
});

async function write(key, run) {
  mark("busy", key, true);
  mark("errors", key, undefined);
  try {
    const answer = await run();
    interactions.planVersion += 1; // the pages read again
    return answer;
  } catch (e) {
    mark("errors", key, writeError(e));
    return null;
  } finally {
    mark("busy", key, undefined);
  }
}

async function setRunShoe(map, prefix, id, path, shoeId) {
  const key = `${prefix}:${id}`;
  const previous = shoeWrites[map][id];
  mark(map, id, { shoe_id: shoeId }); // optimistic
  const answer = await write(key, () => fetchJson(path, { ...json("PUT", { shoe_id: shoeId }), retry: true }));
  if (answer === null) mark(map, id, previous); // rollback
  return answer;
}

/** Put a shoe on a planned run (or none, `null`), as the athlete's own choice; a pick confirmed is one. The
 *  answer's offer to use that shoe for every run of the run's kind is kept for the run until its next change. */
export async function setSessionShoe(sessionId, shoeId) {
  mark("offers", sessionId, undefined);
  const answer = await setRunShoe("sessions", "session", sessionId, `/api/sessions/${sessionId}/shoe`, shoeId);
  if (answer?.offer) mark("offers", sessionId, answer.offer);
  return answer !== null;
}

/** Set a planned run's kind of run as the athlete's (`null`: back to traen's reading), at once and taken back
 *  on a refusal (the sentence in `errors["kindof:<id>"]`). An offer standing for the run goes: it named the old
 *  kind. The server re-picks a job's shoe; the pages read again show it. */
export async function setSessionKind(sessionId, kind) {
  const key = `kindof:${sessionId}`;
  const previous = shoeWrites.kinds[sessionId];
  mark("offers", sessionId, undefined);
  mark("kinds", sessionId, { kind }); // optimistic
  const answer = await write(key, () => fetchJson(`/api/sessions/${sessionId}/kind`,
                                                  { ...json("PUT", { kind }), retry: true }));
  if (answer === null) mark("kinds", sessionId, previous); // rollback
  return answer !== null;
}

/** Put a shoe on a recorded run (or none, `null`). The key goes into the path encoded, as in every path that
 *  names an activity (activity.svelte.js, interactions.svelte.js): nothing promises it stays URL-safe. */
export async function setActivityShoe(activityKey, shoeId) {
  const path = `/api/activities/${encodeURIComponent(activityKey)}/shoe`;
  return (await setRunShoe("activities", "activity", activityKey, path, shoeId)) !== null;
}

/** Use one shoe for every run of a kind (`null`: back to traen's order): the shoes with the table as they now
 *  stand (`ShoeList`), or null (the sentence in `errors["kind:<kind>"]`). */
export function setKindShoe(kind, shoeId) {
  return write(`kind:${kind}`, () => fetchJson(`/api/shoes/kinds/${kind}`, { ...json("PUT", { shoe_id: shoeId }),
                                                                            retry: true }));
}

/** Take the offer on a planned run: pin its shoe for the run's kind. True once set; the offer then reads as
 *  taken. A refusal keeps the offer, its sentence in `errors["kind:<kind>"]`. */
export async function takeOffer(sessionId) {
  const offer = shoeWrites.offers[sessionId];
  if (!offer || offer.taken) return false;
  const answer = await setKindShoe(offer.kind, offer.shoe_id);
  if (answer === null) return false;
  mark("offers", sessionId, { ...offer, taken: true });
  return true;
}

/** Add a shoe: the new ShoeSaved (the shoe and the table), or null (the sentence in `errors.add`). Never
 *  retried: a POST adds. */
export function addShoe(body) {
  return write("add", () => fetchJson("/api/shoes", { ...json("POST", body), retry: false }));
}

/** Change one shoe (`ShoeChanges`): the changed ShoeView, or null (the sentence in `errors["shoe:<id>"]`). */
export function changeShoe(shoeId, changes) {
  return write(`shoe:${shoeId}`, () => fetchJson(`/api/shoes/${shoeId}`, { ...json("PATCH", changes), retry: true }));
}

/** Every shoe with its distance, read again after a change (`ShoeList`). */
export function loadShoes() {
  return fetchJson("/api/shoes");
}

/** The runs with no shoe and the shoes one can be put in (`UnassignedRuns`): read on demand only. */
export function loadUnassignedRuns() {
  return fetchJson("/api/shoes/unassigned");
}
