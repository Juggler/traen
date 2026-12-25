import { describe, expect, it } from "vitest";
import { createScrollMemory } from "./scrollMemory.js";

// Where a screen opens (the UI review of 2026-12-02: "See all" opened the activity list at Today's
// offset). A fake history and page: entries are pushed as a hash link pushes them (with no state), and
// traversed as Back does (with theirs).
function page({ tallness = Infinity } = {}) {
  const entries = [{ state: null, url: "#/today" }];
  let at = 0;
  const history = {
    scrollRestoration: "auto",
    get state() { return entries[at].state; },
    replaceState(state) { entries[at].state = state; },
    push(url = `#/screen${entries.length}`) { entries.splice(at + 1); entries.push({ state: null, url }); at += 1; },
    back() { at -= 1; },
    forward() { at += 1; },
  };
  const scroll = { y: 0, main: 0, tallness };
  const frames = [];
  const memory = createScrollMemory({
    history,
    read: () => ({ y: scroll.y, main: scroll.main }),
    write: ({ y, main }) => { scroll.y = Math.min(y, scroll.tallness); scroll.main = main; },
    frame: (run) => frames.push(run),
    address: () => entries[at].url,
  });
  return { history, scroll, frames, memory, entries };
}

describe("scrollMemory", () => {
  it("takes the scroll from the browser, which would restore it onto the screen still drawn", () => {
    expect(page().history.scrollRestoration).toBe("manual");
  });

  it("opens a new screen at its top, and a screen gone back to where it was left", () => {
    const { history, scroll, memory } = page();
    expect(memory.arrive()).toBe("top"); // Today, the first screen
    scroll.y = 900;
    // "See all": a new entry.
    memory.leave();
    history.push();
    expect(memory.arrive()).toBe("top");
    expect(scroll.y).toBe(0);
    scroll.y = 300;
    // Back to Today, where it was left.
    memory.leave();
    history.back();
    expect(memory.arrive()).toBe("restored");
    expect(scroll.y).toBe(900);
    // Forward to the list, where it was left.
    memory.leave();
    history.forward();
    expect(memory.arrive()).toBe("restored");
    expect(scroll.y).toBe(300);
  });

  it("keeps the entry's own state beside its mark", () => {
    const { history, memory } = page();
    history.replaceState({ other: 1 });
    memory.arrive();
    expect(history.state).toMatchObject({ other: 1, traenEntry: expect.any(String) });
  });

  it("opens a screen at its top when its entry was marked by an earlier load (the code review of 12-02)", () => {
    // After a reload, Back to an entry the earlier load marked: its offset went with that load, and
    // leaving the page where it was kept the offset of the screen just left.
    const { history, scroll, memory } = page();
    history.replaceState({ traenEntry: "old:1" });
    history.push("#/activities");
    history.replaceState({ traenEntry: "old:2" });
    expect(memory.arrive()).toBe("top"); // the reloaded list
    scroll.y = 1500;
    memory.leave();
    history.back();
    expect(memory.arrive()).toBe("top");
    expect(scroll.y).toBe(0);
  });

  it("says an in-app Back may go back through history only from an entry pushed from one it showed", () => {
    const { history, memory } = page();
    memory.arrive();
    expect(memory.cameFrom()).toBeNull(); // the first screen: Back would leave the app
    memory.leave();
    history.push("#/session/s1");
    memory.arrive();
    expect(memory.cameFrom()).toContain("#/today");
    memory.leave();
    history.back();
    memory.arrive();
    expect(memory.cameFrom()).toBeNull();
    // What is behind an entry stays behind it, whichever screen was shown last.
    memory.leave();
    history.forward();
    memory.arrive();
    memory.leave();
    history.push("#/plan");
    memory.arrive();
    expect(memory.cameFrom()).toBe("#/session/s1");
    memory.leave();
    history.back();
    memory.arrive();
    expect(memory.cameFrom()).toBe("#/today");
  });

  it("still marks a link to a screen that stepped in place (the code review of 12-02)", () => {
    // A Calendar week step replaces the address, not the entry; a link to the new address is this screen.
    const { history, entries, memory } = page();
    memory.arrive();
    entries[0].url = "#/calendar/2026-12-07";
    memory.stepped();
    history.push("#/calendar/2026-12-07");
    memory.keep();
    expect(history.state).toMatchObject({ traenEntry: entries[0].state.traenEntry });
  });

  it("tries again on the next frames while the screen returned to is still too short", () => {
    const { history, scroll, frames, memory } = page();
    memory.arrive();
    scroll.y = 900;
    memory.leave();
    history.push();
    memory.arrive();
    memory.leave();
    history.back();
    scroll.tallness = 500; // its rows still loading
    memory.arrive();
    expect(scroll.y).toBe(500);
    scroll.tallness = Infinity;
    frames.shift()();
    expect(scroll.y).toBe(900);
    expect(frames).toHaveLength(0);
  });

  it("stops trying once another screen opens", () => {
    const { history, scroll, frames, memory } = page();
    memory.arrive();
    scroll.y = 900;
    memory.leave();
    history.push();
    memory.arrive();
    memory.leave();
    history.back();
    scroll.tallness = 500;
    memory.arrive();
    memory.leave();
    history.push();
    scroll.tallness = Infinity;
    memory.arrive();
    frames.shift()();
    expect(scroll.y).toBe(0);
  });

  // Below, the browser moves first, firing popstate (`keep()`), and the app leaves after, as a link typed
  // or tapped and Back run.
  it("gives an entry a link to the open address pushed the screen's mark, so Back returns to it", () => {
    const { history, scroll, memory, entries } = page();
    memory.arrive(); // Today at #/today
    history.push("#/today"); // the same address again: no new screen, no arrival
    memory.keep();
    expect(entries[1].state.traenEntry).toBe(entries[0].state.traenEntry);
    scroll.y = 900;
    history.push("#/activities"); // "See all"
    memory.keep();
    memory.leave();
    expect(memory.arrive()).toBe("top");
    history.back();
    memory.keep();
    memory.leave();
    expect(memory.arrive()).toBe("restored");
    expect(scroll.y).toBe(900);
  });

  it("never gives the screen's mark to an entry at another address", () => {
    const { history, scroll, memory, entries } = page();
    memory.arrive();
    scroll.y = 900;
    history.push("#/activities"); // typed in the address bar
    memory.keep();
    expect(entries[1].state).toBeNull();
    memory.leave();
    expect(memory.arrive()).toBe("top");
    expect(scroll.y).toBe(0);
    expect(entries[1].state.traenEntry).not.toBe(entries[0].state.traenEntry);
  });
});
