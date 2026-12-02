import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SessionChanges from "./SessionChanges.svelte";

// The fold, mounted: its control opens and closes the earlier changes, and says which it is.
const change = (n) => ({ day: `2026-11-${String(n).padStart(2, "0")}`, time: "09:05", author: "Your Claude",
                         kind: "changed", reason: `Reason ${n}` });

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(() => { if (app) unmount(app); app = null; });

describe("the session's changes, mounted", () => {
  it("opens from its row: the folded reason gives way to the full list, and comes back when closed", () => {
    app = mount(SessionChanges, { target, props: { changes: [5, 4].map(change) } });
    const row = target.querySelector("button.row");
    const all = target.querySelector(`#${row.getAttribute("aria-controls")}`);
    const peek = () => target.querySelector(".peek")?.textContent ?? null;
    expect([row.getAttribute("aria-expanded"), all.hidden, peek()]).toEqual(["false", true, "Reason 5"]);
    row.click();
    flushSync();
    expect([row.getAttribute("aria-expanded"), all.hidden, peek()]).toEqual(["true", false, null]);
    expect([...all.querySelectorAll(".reason")].map((p) => p.textContent)).toEqual(["Reason 5", "Reason 4"]);
    row.click();
    flushSync();
    expect([row.getAttribute("aria-expanded"), all.hidden, peek()]).toEqual(["false", true, "Reason 5"]);
  });

  it("opens and closes the earlier changes from one control", () => {
    app = mount(SessionChanges, { target, props: { changes: [5, 4, 3, 2, 1].map(change) } });
    const fold = target.querySelector("button.fold");
    const list = target.querySelector(`#${fold.getAttribute("aria-controls")}`);
    expect([fold.textContent.trim(), fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["2 earlier changes", "false", true]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["true", false]);
    expect([...list.querySelectorAll(".reason")].map((p) => p.textContent)).toEqual(["Reason 2", "Reason 1"]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), list.hidden]).toEqual(["false", true]);
  });
});
