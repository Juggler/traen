import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JSDOM } from "jsdom";
import { createRawSnippet, flushSync, mount, unmount } from "svelte";
import { markup } from "../testing.js";
import Button from "./Button.svelte";

// m003 round 3 (UX-014): a disabled button stays focusable, says why it cannot act, and is drawn
// quiet rather than faded; the chevron marks a primary action that takes you somewhere.
const label = (text) => createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));
const button = (props) => new JSDOM(markup(Button, props)).window.document.querySelector("button");

describe("Button", () => {
  it("draws a primary action with its chevron, and the others without", () => {
    expect(button({ variant: "primary", children: label("Open session") }).querySelector("svg")).not.toBe(null);
    expect(button({ variant: "secondary", children: label("Mark completed") }).querySelector("svg")).toBe(null);
  });

  it("drops the chevron from a primary action that stays where it is, and centres its label", () => {
    const b = button({ chevron: false, children: label("Try again") });
    expect(b.querySelector("svg")).toBe(null);
    expect(b.classList.contains("bare")).toBe(true);
    expect(button({ variant: "primary", children: label("Open session") }).classList.contains("bare")).toBe(false);
  });

  it("keeps a disabled button focusable, with its reason as its description, hidden until it is needed", () => {
    const b = button({ variant: "primary", disabled: true, reason: "Answer every question first.", children: label("Send") });
    expect(b.hasAttribute("disabled")).toBe(false); // still in the tab order
    expect(b.getAttribute("aria-disabled")).toBe("true");
    const reason = b.ownerDocument.getElementById(b.getAttribute("aria-describedby"));
    expect(reason.textContent).toBe("Answer every question first.");
    expect(reason.classList.contains("reason")).toBe(true);
    expect(reason.hidden).toBe(true);
    expect(b.querySelector("svg")).toBe(null); // it no longer points forward
    expect(b.textContent.trim()).toBe("Send"); // the reason describes it; it is not part of its name
  });

  it("marks a busy button busy, without the chevron", () => {
    const b = button({ variant: "primary", busy: true, children: label("Saving…") });
    expect(b.getAttribute("aria-busy")).toBe("true");
    expect(b.hasAttribute("aria-disabled")).toBe(false);
    expect(b.querySelector("svg")).toBe(null);
  });

  it("shows the reason at once where it is not obvious (`explain`), and only while disabled", () => {
    const explained = button({ disabled: true, explain: true, reason: "Write what you swam first.", children: label("Send") });
    expect(explained.ownerDocument.getElementById(explained.getAttribute("aria-describedby")).hidden).toBe(false);
    const able = button({ explain: true, reason: "Write what you swam first.", children: label("Send") });
    expect(able.ownerDocument.getElementById(able.getAttribute("aria-describedby")).hidden).toBe(true);
  });

  it("draws a disabled button as a flat panel, never with a dashed edge (UI review 2026-12-02)", () => {
    const css = (readFileSync(join(import.meta.dirname, "Button.svelte"), "utf8").match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "")
      .replace(/\/\*[\s\S]*?\*\//g, "");
    expect(css).not.toMatch(/dashed/);
    const disabled = css.match(/\.btn\[aria-disabled="true"\][^{]*\{([^}]*)\}/)?.[1] ?? "";
    expect(disabled).toContain("background: var(--surface-2)");
    expect(disabled).toContain("border-color: transparent");
  });

  it("draws a pressed toggle that is also disabled as disabled, not in the done tint (the code review of 12-02)", () => {
    const css = (readFileSync(join(import.meta.dirname, "Button.svelte"), "utf8").match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "")
      .replace(/\/\*[\s\S]*?\*\//g, "");
    const pressed = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].filter(([, , body]) => body.includes("--done-surface"))
      .flatMap(([, selector]) => selector.split(",").map((s) => s.trim()));
    expect(pressed.length).toBeGreaterThan(0);
    for (const s of pressed) expect(s).toContain(':not([aria-disabled="true"])');
  });

  it("draws no disabled button of any component with a dashed edge (DESIGN.md, Disabled buttons)", () => {
    // A component's own disabled button (aria-disabled, or :disabled on a button-like class) follows
    // the same rule; a disabled field (input, select, textarea) keeps its dashed edge.
    const dashed = [];
    for (const file of readdirSync(import.meta.dirname).filter((f) => f.endsWith(".svelte"))) {
      const css = (readFileSync(join(import.meta.dirname, file), "utf8").match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? "")
        .replace(/\/\*[\s\S]*?\*\//g, "");
      for (const [, selector, body] of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
        const parts = selector.split(",").map((s) => s.trim())
          .filter((s) => /aria-disabled="true"|:disabled/.test(s) && !/^(input|select|textarea)\b/.test(s));
        if (parts.length && /dashed/.test(body)) dashed.push(`${file}: ${parts.join(", ")}`);
      }
    }
    expect(dashed).toEqual([]);
  });
});

// A disabled button, mounted: a press does nothing but say why. A tap on a phone does not always focus a
// button, so the press itself shows the reason (UI review 2026-12-02: "Add" did nothing with its box
// empty, and nothing said why).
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
