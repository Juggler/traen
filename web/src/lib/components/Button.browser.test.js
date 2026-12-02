import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRawSnippet, flushSync, mount, unmount } from "svelte";
import Button from "./Button.svelte";

// A disabled button, mounted: a press does nothing but say why. A tap on a phone does not always focus a
// button, so the press itself shows the reason (UI review 2026-12-02: "Add" did nothing with its box
// empty, and nothing said why).
const label = (text) => createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(() => { if (app) unmount(app); app = null; });

describe("a disabled button, pressed", () => {
  it("does not act, and says why", () => {
    const onclick = vi.fn();
    app = mount(Button, { target, props: { disabled: true, reason: "Write a note first.", onclick, children: label("Add") } });
    const button = target.querySelector("button");
    const reason = document.getElementById(button.getAttribute("aria-describedby"));
    expect(reason.hidden).toBe(true);
    button.click();
    flushSync();
    expect([onclick.mock.calls.length, reason.hidden, reason.textContent]).toEqual([0, false, "Write a note first."]);
  });

  it("acts when it can, its reason unseen", () => {
    const onclick = vi.fn();
    app = mount(Button, { target, props: { reason: "Write a note first.", onclick, children: label("Add") } });
    const button = target.querySelector("button");
    button.click();
    flushSync();
    expect([onclick.mock.calls.length, document.getElementById(button.getAttribute("aria-describedby")).hidden]).toEqual([1, true]);
  });
});
