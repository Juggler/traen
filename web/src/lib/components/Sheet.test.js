// The generic bottom sheet's markup (m003 TASK-009), server-rendered: what it renders open and
// closed, and where each snippet lands. Focus containment is focusTrap.test.js's.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { createRawSnippet } from "svelte";
import { render } from "svelte/server";
import Sheet from "./Sheet.svelte";

const snippet = (html) => createRawSnippet(() => ({ render: () => html }));
const sheet = (props) =>
  new JSDOM(render(Sheet, { props: { title: "Why this session", children: snippet("<p>The body</p>"), ...props } }).body)
    .window.document;

describe("the sheet", () => {
  it("renders nothing while it is closed", () => {
    expect(sheet({ open: false }).body.textContent.trim()).toBe("");
  });

  it("is a modal dialog, labelled by its title, with a named close button", () => {
    const doc = sheet({ open: true });
    const dialog = doc.querySelector("[role='dialog']");
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    // Focusable itself, so the trap holds focus there after a click on the sheet's text.
    expect(dialog.getAttribute("tabindex")).toBe("-1");
    const title = doc.getElementById(dialog.getAttribute("aria-labelledby"));
    expect([title.tagName, title.textContent]).toEqual(["H2", "Why this session"]);
    const close = dialog.querySelector("button[aria-label='Close']");
    expect(close.getAttribute("type")).toBe("button");
    // Where focus lands on opening (focusTrap.test.js): the trap finds it by this id.
    expect(close.id).toBe(dialog.getAttribute("aria-labelledby").replace(/-title$/, "-close"));
  });

  it("puts the body in its scrolling region, actions beside the title and the footer last", () => {
    const doc = sheet({
      open: true,
      actions: snippet("<a href='#/calendar'>Open your week</a>"),
      footer: snippet("<form>The composer</form>"),
    });
    const dialog = doc.querySelector("[role='dialog']");
    expect(dialog.querySelector("header a").textContent).toBe("Open your week");
    expect(dialog.querySelector(".body").textContent).toBe("The body");
    expect(dialog.lastElementChild.textContent).toBe("The composer");
  });

  it("takes the screen's height, less a strip, when full, and is content-high, up to half, otherwise", () => {
    const full = sheet({ open: true, size: "full" }).querySelector("[role='dialog']");
    expect([...full.classList]).toContain("full");
    const half = sheet({ open: true }).querySelector("[role='dialog']");
    expect([...half.classList].filter((c) => c === "full")).toEqual([]);
    const css = readFileSync(join(import.meta.dirname, "Sheet.svelte"), "utf8");
    expect(css).toMatch(/\.sheet\.full \{ max-height: calc\(100vh - var\(--space-7\)\);/);
  });

  it("leaves the footer out when none is given", () => {
    const dialog = sheet({ open: true }).querySelector("[role='dialog']");
    expect(dialog.lastElementChild.classList.contains("body")).toBe(true);
  });
});
