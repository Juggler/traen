// The Memory screen's words and order (`/api/memory`, traen/app/memory.py), pure so vitest reads them
// without a component: which group an entry stands in, a row's quiet line, the search, which entries name an
// entry, and how a list parts into two columns.
import { spanLabel } from "./dates.js";
import { capitalised } from "./words.js";

/** The groups in the screen's order, each a page of its own, and a card on the overview but for the `elsewhere` ones:
 *  what counts of those is on the Profile, or for the rules on the Plan (the owner, 2026-12-30). A kind no group names
 *  stands in the last, so nothing kept is left out. */
export const GROUPS = [
  { id: "goals", label: "Goals", kinds: ["goal"], elsewhere: true },
  { id: "schedule", label: "My week", kinds: ["schedule"], elsewhere: true },
  { id: "body", label: "Body", kinds: ["stated_value"], elsewhere: true },
  { id: "own", label: "Limits, preferences and equipment", kinds: ["profile"], elsewhere: true },
  { id: "health", label: "Injuries and illnesses", kinds: ["episode"], elsewhere: true },
  { id: "rules", label: "Rules", kinds: ["rule"], elsewhere: true },
  { id: "facts", label: "What you told your coach", kinds: ["fact"] },
  { id: "notes", label: "Notes", kinds: ["note"] },
  { id: "reviews", label: "Reviews", kinds: ["review"] },
  { id: "assessments", label: "Sessions your coach assessed", kinds: ["assessment"] },
  { id: "opinions", label: "Second opinions", kinds: ["second_opinion"] },
  { id: "questions", label: "Tests and questions", kinds: ["hypothesis", "ask"] },
  { id: "phases", label: "Phases and weeks", kinds: ["phase", "week"] },
  { id: "followups", label: "Follow-ups", kinds: ["wake_up"] },
  { id: "checkins", label: "Check-ins", kinds: ["check_in"] },
  { id: "chat", label: "Coach chat", kinds: ["conversation"] },
  { id: "older", label: "Older items", kinds: [] },
];
/** The changes are a group's page too, though no entry stands in them. */
export const CHANGES = { id: "changes", label: "Changes" };
/** The overview's last card: where what no longer counts of the `elsewhere` groups is, which no other screen keeps. */
export const ENDED = { id: "ended", label: "No longer in use" };

const groupOf = (kind) => (GROUPS.find((g) => g.kinds.includes(kind)) ?? GROUPS.at(-1)).id;

/** The groups that hold anything, each with its entries in the server's order: what counts, and what does not. */
export function grouped(entries) {
  return GROUPS.map((g) => {
    const mine = entries.filter((e) => groupOf(e.kind) === g.id);
    return { ...g, inUse: mine.filter((e) => e.in_use), past: mine.filter((e) => !e.in_use) };
  }).filter((g) => g.inUse.length + g.past.length);
}

/** The page an address names (`#/profile/memory/<at>`): a group, or an entry and the group it opens in;
 *  null for the overview, and for an address that names nothing here. */
export function pageAt(at, entries) {
  if (!at) return null;
  if (at === CHANGES.id) return { group: CHANGES.id, entry: null };
  const entry = entries.find((e) => e.id === at);
  if (entry) return { group: groupOf(entry.kind), entry: entry.id };
  return entries.some((e) => groupOf(e.kind) === at) ? { group: at, entry: null } : null;
}

// What an entry's day is, where the day alone does not say it; a span with both its ends says it.
const DAY_IS = { hypothesis: "Check", ask: "Due", episode: "Since", schedule: "From", wake_up: "By", conversation: "Written" };
const SPANS = ["episode", "schedule"];

/** A row's quiet line: its state, and its day or span. */
export function entryMeta(entry, today) {
  const { kind, on, until, changed } = entry;
  const span = on ? spanLabel(on, until ?? on, today) : null;
  let day = span;
  if (entry.in_use && span && !(until && SPANS.includes(kind)) && DAY_IS[kind]) day = `${DAY_IS[kind]} ${span}`;
  if (!span && changed && (kind === "note" || !entry.in_use)) day = `Changed ${spanLabel(changed.on, changed.on, today)}`;
  return [entry.state, day].filter(Boolean).join(" · ");
}

/** The ids of the entries that name each entry, by its id. */
export function mentionedIn(entries) {
  const by = new Map();
  for (const e of entries) {
    for (const id of new Set(e.fields.flatMap((f) => f.items))) {
      if (id !== e.id) by.set(id, [...(by.get(id) ?? []), e.id]);
    }
  }
  return by;
}

/** Markdown read as plain words, for a line cut short: its marks go. */
export const plainWords = (text) => String(text ?? "").replace(/^\s*(?:[-*]|#+|\d+\.)\s+/gmu, "").replace(/[*_`]/gu, "");

// ── the search ──────────────────────────────────────────────────────────────

// Without case or accents, letter for letter, so an index into the folded text is one into the text itself.
const fold = (text) => Array.from(text, (c) => {
  const plain = c.normalize("NFD")[0].toLowerCase();
  return plain.length === c.length ? plain : c;
}).join("");
const texts = (e) => [e.title, e.body, ...e.fields.map((f) => f.text), ...e.answers.map((a) => a.text), e.state,
                      e.changed?.reason].filter(Boolean);

/** The words of a query, folded; none for a blank one. */
export const searchWords = (query) => fold(query).split(/\s+/u).filter(Boolean);

/** The entries that hold every word, anywhere in what they say. */
export function found(entries, words) {
  return entries.filter((e) => {
    const all = fold(texts(e).join("\n"));
    return words.every((w) => all.includes(w));
  });
}

const AROUND = 70;

/** Where a word stands in an entry, when its row would not show it: `[before, word, after]`. Null when the
 *  title holds the first word. */
export function snippet(entry, words) {
  const word = words[0];
  if (!word || fold(entry.title).includes(word)) return null;
  const text = texts(entry).map(plainWords).find((t) => fold(t).includes(word));
  if (!text) return null;
  const at = fold(text).indexOf(word);
  const from = at <= AROUND ? 0 : text.indexOf(" ", at - AROUND) + 1 || at;
  const start = Math.min(from, at);
  return [`${start ? "…" : ""}${text.slice(start, at)}`, text.slice(at, at + word.length),
          text.slice(at + word.length, at + word.length + 2 * AROUND)];
}

// ── the columns ─────────────────────────────────────────────────────────────

/** About how many lines a shut row takes, for `columns`. */
export function rowLines(entry) {
  const lines = (text, most) => Math.min(most, Math.ceil((text ?? "").length / 60));
  return 1.5 + lines(entry.title, 3) + lines(entry.body, 2);
}

/** A list in its order as one column, or two (`wide`) cut where they stand closest to equal height. */
export function columns(list, height, wide) {
  if (!wide || list.length < 2) return [list];
  const heights = list.map(height);
  const total = heights.reduce((a, b) => a + b, 0);
  let cut = 1;
  let least = Infinity;
  let above = 0;
  for (let i = 1; i < list.length; i += 1) {
    above += heights[i - 1];
    const off = Math.abs(total - 2 * above);
    if (off < least) { least = off; cut = i; }
  }
  return [list.slice(0, cut), list.slice(cut)];
}

/** A change's head: its day, who wrote it, and whether it added or withdrew the item. */
export function changeWhen(change, today) {
  return [spanLabel(change.on, change.on, today), change.author,
          change.withdrawn ? "Withdrawn" : change.created ? "Added" : null].filter(Boolean).join(" · ");
}

/** What the overview's search is over: "41 kept, 13 no longer in use". */
export function countsLine(entries) {
  const past = entries.filter((e) => !e.in_use).length;
  return capitalised([`${entries.length - past} in use`, past ? `${past} no longer in use` : null].filter(Boolean).join(", "));
}
