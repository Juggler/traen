// A card whose entries are the athlete's whole: their week's (MyWeekCard), and what they say of themselves
// (EntriesCard). Each entry opens in place to its form (editInPlace.svelte.js), and can be added, changed, taken out,
// brought back, and have its last change taken back, whoever made it. What a form asks and how it reads is the card's
// own module's (myWeek.js, ownProfile.js); the routes answer alike, with the card's part of the page as it then stands
// (traen/coach/items/entry_edit.py).
import { writeJson } from "./api.js";
import { editInPlace } from "./editInPlace.svelte.js";

/** The writes of an entry under its `route`, each safe to send again: an entry that already says the same is not added
 *  twice, and a change already made is answered as it is. */
export function entryWrites(route) {
  const change = (was, body) => writeJson(`${route}/${was.id}`, "PATCH", { revision: was.revision, ...body });
  return {
    add: (entry) => writeJson(route, "POST", entry),
    /** Have an entry of the page (`was`) read as `entry` from now on. */
    change: (was, entry) => change(was, { entry }),
    /** Take an entry out, or bring it back (`removed` false). */
    remove: (was, removed = true) => change(was, { removed }),
    undo: (was) => writeJson(`${route}/${was.id}/undo`, "POST", { revision: was.revision }),
  };
}

const typeOf = (entry) => entry.schedule_type ?? entry.profile_type;

/**
 * What such a card holds, and what moves it.
 *
 * - `uid` and `page`: as `editInPlace`'s.
 * - `route`: where its entries are written.
 * - `standing(page)` and `removed(page)`: the card's entries on the page, those that stand in the card's order.
 * - `adds`: the names of the forms that add one; `formName(entry)`: that of an entry's own, its id unless the card has
 *   its own name for it.
 */
export function ownEntries(uid, page, { route, standing, removed, adds, formName = (entry) => entry.id }) {
  const edit = editInPlace(uid, page);
  const { view } = edit;
  const writes = entryWrites(route);
  const stands = $derived(standing(edit.shown));
  const gone = $derived(removed(edit.shown));
  const editing = $derived(stands.find((e) => formName(e) === view.open) ?? null);
  let removedOpen = $state(false);

  /** Open the form that adds an entry, on its first field, or close it. */
  async function openNew(name, field) {
    edit.toggle(name);
    if (view.open) await edit.focus(field);
  }
  /** Go to an entry where a write left it: what opens its form, or its way back among the ones taken out. */
  function goTo(entry) {
    const out = gone.some((e) => e.id === entry.id);
    if (out) removedOpen = true;
    return edit.focus(out ? `back-${entry.id}` : `by-${formName(entry)}`);
  }
  async function write(at, entry, send) {
    if (!(await edit.write(at, send))) return false;
    goTo(entry);
    return true;
  }
  /** Take the entry of the open form out, its form closed with it. */
  async function takeOut(at, was) {
    if (!(await edit.write(at, () => writes.remove(was)))) return;
    view.open = null;
    goTo(was);
  }
  /** Send the open form, `said` what it says: the entry, `{ same }` or `{ removed }`, or the first thing to put right. */
  async function submit(event, said) {
    event.preventDefault();
    const was = editing;
    if (said.error) {
      edit.fault(said.field, said.error);
      return;
    }
    if (said.removed) {
      await takeOut("save", was);
      return;
    }
    const before = new Set(stands.map((e) => e.id));
    if (!said.same && !(await edit.write("save", () => (was ? writes.change(was, said.entry) : writes.add(said.entry))))) return;
    view.open = null;
    // The entry added, or the one that already said the same and was answered instead.
    const at = was ?? stands.find((e) => !before.has(e.id))
      ?? stands.find((e) => typeOf(e) === typeOf(said.entry) && e.title === said.entry.title);
    if (at) goTo(at);
  }

  return {
    edit, openNew, submit, takeOut,
    /** The entry whose form is open. */
    get editing() { return editing; },
    /** Whether the entry whose form was open is gone: a coach took it out meanwhile. */
    get lost() { return view.open != null && !editing && !adds.includes(view.open); },
    get standing() { return stands; },
    get removed() { return gone; },
    get removedOpen() { return removedOpen; },
    toggleRemoved: () => { removedOpen = !removedOpen; },
    bringBack: (entry) => write(entry.id, entry, () => writes.remove(entry, false)),
    undo: (entry) => write("undo", entry, () => writes.undo(entry)),
  };
}
