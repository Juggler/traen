// What the athlete says of themselves on the Profile: their limits, preferences and equipment, an entry each
// (components/EntriesCard.svelte), and their day of birth, height and weight (components/BodyCard.svelte). What the
// forms ask and send (traen/app/profile_api.py). Pure but for the one request, so vitest reads it without a component.
import { writeJson } from "./api.js";

// ── the entries ─────────────────────────────────────────────────────────────

/**
 * The two cards of entries (`ProfileEntry`, traen/schemas/dashboard.py): the types each holds, a choice in its form
 * where there are two, and its words.
 */
export const LIMITS = {
  title: "Limits and preferences",
  types: [{ id: "limit", label: "A limit" }, { id: "preference", label: "A preference" }],
  add: "Add a limit or a preference",
  name: "In a few words",
  unnamed: "Say it in a few words.",
  typeHelp: "A limit is training you won't do, or a point you won't go past. A preference is how you want things done, a minimum included.",
  noteHelp: "Why, and until when if you know. If something hurts now, or a doctor or physio set it, tell your coach too.",
  empty: "Training you won't do, and how you want things done. Your coach plans by it.",
};
export const EQUIPMENT = {
  title: "Equipment",
  types: [{ id: "equipment", label: "Equipment" }],
  add: "Add equipment",
  name: "Name",
  unnamed: "Give it a name.",
  nameHelp: "Running shoes go under Shoes.",
  noteHelp: "Which ones you have, and what they can do.",
  empty: "Add what else you train with: bikes, a trainer, a gym at home.",
};

/** A card's own among the entries, in the order the page has them. */
export const ofCard = (card, entries) => (entries ?? []).filter((e) => card.types.some((t) => t.id === e.profile_type));

/** What a row says under an entry's name, before its note: that it binds, where it does. */
export const entryParts = (entry) => (entry.profile_type === "limit" ? ["Your limit"] : []);

/** An entry as its form shows it, or an empty one. Which it is, a limit or a preference, is theirs to say. */
export const formOf = (card, entry = null) => ({
  type: entry?.profile_type ?? (card.types.length === 1 ? card.types[0].id : null), title: entry?.title ?? "", note: entry?.note ?? "",
});

/** What a form sends: `{ entry }` whole (traen/schemas/profile_edits.py), `{ same: true }` where it says what the entry
 *  (`was`) already says, or `{ field, error }`, the first thing to put right. */
export function readForm(card, values, was = null) {
  if (!values.type) return { field: "type", error: "Choose a limit or a preference." };
  const entry = { profile_type: values.type, title: values.title.trim(), note: values.note.trim() || null };
  if (!entry.title) return { field: "title", error: card.unnamed };
  const same = was && ["profile_type", "title", "note"].every((name) => entry[name] === (was[name] ?? null));
  return same ? { same: true } : { entry };
}

// ── what they state of their body ───────────────────────────────────────────

const text = (value) => (value == null ? "" : String(value));
/** The body (`ProfileBody`) as the form shows it: a weight only where it is today's, since each is one of its day. */
export const statedOf = (body) => ({ born_on: body.born_on ?? "", height_cm: text(body.height_cm), weight_kg: text(body.weight_today) });

// A number as typed, with either decimal mark, inside the bounds the store keeps (traen/schemas/plan_items.py).
const between = (least, most, error) => (said) => {
  const value = /^\d+([.,]\d+)?$/.test(said) ? Number(said.replace(",", ".")) : NaN;
  return value >= least && value <= most ? { value } : { error };
};
const READ = {
  born_on: (said, today) => (/^\d{4}-\d{2}-\d{2}$/.test(said) && said > "1900-01-01" && said < today ? { value: said }
    : { error: "Choose the day you were born." }),
  height_cm: between(100, 250, "Write your height in cm, such as 172."),
  weight_kg: between(25, 250, "Write your weight in kg, such as 68.5."),
};

/**
 * What the form sends: `{ values }`, those that now say something else, `{ same: true }` with none, or `{ field, error }`,
 * the first thing to put right. What was stated is changed, not emptied.
 */
export function readStated(typed, was, today) {
  const values = {};
  for (const [name, read] of Object.entries(READ)) {
    const said = typed[name].trim();
    if (said === was[name]) continue;
    const { value, error } = read(said, today);
    if (error) return { field: name, error };
    values[name] = value;
  }
  return Object.keys(values).length ? { values } : { same: true };
}

/** State them: the body as it then stands (`ProfileBody`). Safe to send again. */
export const stateValues = (values) => writeJson("/api/profile/you", "PATCH", values);
