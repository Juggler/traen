// Where a screen opens. A screen reached by a new navigation (a tab, a card, "See all", a link) opens at
// its top; a screen reached by going Back or Forward to a history entry this tab has shown opens where it
// was left. The UI review of 2026-12-02 found "See all" opening the activity list part-way down: the app
// scrolls the document on a phone, and the list kept Today's offset.
//
// App.svelte, where navigation happens, calls `leave()` before the screen changes (an `$effect.pre`,
// while the old screen is still drawn, so its offset is read) and `arrive()` once the new one is drawn
// and its hash written. Each history entry the app has shown carries a mark in `history.state`
// (`traenEntry`), unique to this page load: an entry without one is new; one whose mark this load saved
// an offset for is a return. A mark from an earlier load (after a reload) names no saved offset, so its
// screen opens at its top: left alone, it would keep the offset of the screen just left. An entry pushed onto the screen on show without a change of screen (a link
// to the address already open) has no mark either: `keep()`, on the browser's popstate, gives it the
// screen's own, so Back still returns to where it was. The browser's own restoration is turned off (`scrollRestoration`):
// on a traversal it restores the offset before the app has drawn the screen returned to, onto the screen
// still on show, and a hash route gives it nothing else to aim at.

const KEY = "traenEntry";
// A screen returned to may still be drawing (a list read again): the offset is set again on each of this
// many frames until the page is tall enough to stand where it was left, about a third of a second.
const RETRY_FRAMES = 20;

/**
 * @param {{history: History, read: () => {y: number, main: number},
 *          write: (at: {y: number, main: number}) => void, frame?: (run: () => void) => void,
 *          address?: () => string}} io
 *   `read` and `write` the two scrollers: the document (a phone) and the shell's main column (a wide
 *   screen); `frame` schedules the next try (requestAnimationFrame); `address` is the page's URL.
 */
export function createScrollMemory({ history, read, write, frame = (run) => requestAnimationFrame(run),
                                     address = () => window.location.href }) {
  const load = Math.random().toString(36).slice(2, 8);
  let made = 0;
  let current = null;  // the mark of the entry on show
  let here = null;     // the address its screen was drawn at
  let generation = 0;  // a newer arrival stops an older one's tries
  const saved = new Map();
  const pushedFrom = new Map(); // mark -> whether its entry was pushed from one this load showed
  const stateNow = () => (history.state && typeof history.state === "object" ? history.state : {});
  try { history.scrollRestoration = "manual"; } catch { /* a browser without it restores nothing */ }

  return {
    /** The screen on show is about to change: keep its offset for a return to its entry. */
    leave() {
      if (current != null) saved.set(current, read());
    },
    /**
     * The browser moved to another entry (popstate), before the app reads its route. An unmarked entry
     * at the address the screen on show was drawn at is a link to that address: it is this screen, so it
     * takes its mark. An entry at any other address is left to `arrive()`.
     */
    keep() {
      const state = stateNow();
      if (current != null && state[KEY] == null && address() === here) {
        history.replaceState({ ...state, [KEY]: current }, "");
      }
    },
    /**
     * The screen on show stepped in place (a Calendar week, a Stats card): its address changed and its
     * entry did not, so a link to the new address is still a link to this screen (`keep()`).
     */
    stepped() {
      here = address();
    },
    /**
     * Whether the entry on show was pushed from one this load showed, so the browser's Back returns
     * there, where it was left; an in-app Back goes back through history only then.
     */
    cameFromHere() {
      return current != null && pushedFrom.get(current) === true;
    },
    /** The new screen is drawn: "top" for a new entry or one this load never saw, "restored" for a return. */
    arrive() {
      const mine = ++generation;
      const state = stateNow();
      const mark = state[KEY] ?? null;
      here = address();
      if (mark == null) {
        const from = current;
        current = `${load}:${++made}`;
        pushedFrom.set(current, from != null);
        history.replaceState({ ...state, [KEY]: current }, "");
        write({ y: 0, main: 0 });
        return "top";
      }
      current = mark;
      const at = saved.get(mark);
      if (!at) {
        write({ y: 0, main: 0 });
        return "top";
      }
      let tries = 0;
      const place = () => {
        if (mine !== generation) return;
        write(at);
        const now = read();
        if ((now.y < at.y - 1 || now.main < at.main - 1) && ++tries < RETRY_FRAMES) frame(place);
      };
      place();
      return "restored";
    },
  };
}
