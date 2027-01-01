// A card that opens in place to a form of what the athlete told traen and can change there: their goals (GoalsCard),
// their week and what they say of themselves (ownEntries.svelte.js), and their own values (BodyCard). One form is open
// at a time and one write is under way. What must be put right is said at its field, or where the write that did not
// land was pressed, with everything typed still there. What a form asks and what it sends are the card's own module's
// (goals.js, myWeek.js, ownProfile.js).
import { tick } from "svelte";
import { writeError } from "./api.js";
import { interactions } from "./interactions.svelte.js";

const CONTROLS = "input, select, textarea, button";

/**
 * What such a card holds, and what moves it.
 *
 * - `uid`: the card's `$props.id()`. An element that takes the focus has the id `idOf(name)`: what opens a form is
 *   `by-<the form's name>`, the way back of an entry taken out `back-<its id>`, and a field goes by its own name.
 * - `page()`: the card's part of the page. A write answers with that part as it then stands, which is `shown` until
 *   the page is read again: App takes no read asked for before the write, which would put the card back.
 */
export function editInPlace(uid, page) {
  let shown = $derived(page());
  const view = $state({
    open: null, // the form that is open: its entry's id, or the card's own name for one that adds an entry
    draft: {}, // what was touched in it, by field, over what the page has, which may move under it
    busy: null, // where the write under way was pressed: "save", "undo", "remove", or an entry's id as it comes back
    error: null, // { at, text }: a field's name, or where a write was pressed
  });
  const idOf = (name) => `${uid}-${name}`;
  // What takes the focus for a name: the control that goes by it, or the first in the group that does.
  function control(name) {
    const at = document.getElementById(idOf(name));
    return at?.matches(CONTROLS) ? at : at?.querySelector(CONTROLS);
  }

  /** Give the focus to an element once what changed is drawn. */
  async function focus(name) {
    await tick();
    control(name)?.focus();
  }
  /** Open a form, or close it where it is open. Another that was open gives way, with what was typed in it. */
  function toggle(name) {
    Object.assign(view, { open: view.open === name ? null : name, draft: {}, error: null });
  }
  /** Close the form and go back to what opened it. */
  function close() {
    const name = view.open;
    view.open = null;
    return focus(`by-${name}`);
  }
  /** Say what to put right at a field, and go there; nothing is sent. */
  function fault(field, text) {
    view.error = { at: field, text };
    control(field)?.focus();
  }
  /** What a control carries beside its value: whether it is to be put right, and the sentence that says how. */
  const marks = (field) => (view.error?.at === field
    ? { "aria-invalid": "true", "aria-describedby": idOf(`err-${field}`) } : {});

  /** Send one write, pressed at `at`, and show what it answers: whether it landed. */
  async function write(at, send) {
    if (view.busy) return false;
    Object.assign(view, { busy: at, error: null });
    try {
      const answer = await send();
      if (Object.keys(answer).length) shown = answer; // taken, its answer unread: the page read next has it
      interactions.planVersion += 1; // the pages read again
      return true;
    } catch (e) {
      view.error = { at, text: writeError(e) };
      // It changed meanwhile, or is gone: the page is behind, so it is read again under what was typed.
      if (e?.status === 409 || e?.status === 404) interactions.planVersion += 1;
      return false;
    } finally {
      view.busy = null;
    }
  }
  return { view, get shown() { return shown; }, idOf, focus, toggle, close, fault, marks, write };
}
