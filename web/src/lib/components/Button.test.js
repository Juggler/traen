import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { createRawSnippet } from "svelte";
import { render } from "svelte/server";

import Button from "./Button.svelte";

// m003 round 3 (UX-014): a disabled button stays focusable, says why it cannot act, and is drawn
// quiet rather than faded; the chevron marks a primary action that takes you somewhere.
const label = (text) => createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));
const button = (props) => new JSDOM(render(Button, { props }).body).window.document.querySelector("button");

describe("Button", () => {
  it("draws a primary action with its chevron, and the others without", () => {
    expect(button({ variant: "primary", children: label("Open session") }).querySelector("svg")).not.toBe(null);
    expect(button({ variant: "secondary", children: label("Mark completed") }).querySelector("svg")).toBe(null);
  });

  it("drops the chevron from a primary action that stays where it is", () => {
    expect(button({ chevron: false, children: label("Try again") }).querySelector("svg")).toBe(null);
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
});
