// The sheet's focus containment (m003 UX-014's interaction states: the sheet traps focus while
// it is open and returns focus to its opener when it closes), against a real DOM. The test DOM
// has no default Tab action, so where the trap leaves Tab to the browser the assertion is that
// it did not intervene.
import { describe, expect, it } from "vitest";
import { JSDOM } from "jsdom";
import { tabbables, trapFocus } from "./focusTrap.js";

function page() {
  const { window } = new JSDOM(`<!doctype html><body>
    <button id="opener">Why?</button>
    <div id="sheet" role="dialog" aria-modal="true" tabindex="-1">
      <button id="close">Close</button>
      <a id="continue" href="#/calendar">Open your week</a>
      <a>No href</a>
      <button disabled>Off</button>
      <div hidden><button>Hidden</button></div>
      <span tabindex="-1">Not a stop</span>
      <textarea id="text"></textarea>
      <button id="send">Send</button>
    </div>
    <button id="behind">On the screen behind</button>
  </body>`);
  const $ = (id) => window.document.getElementById(id);
  const press = (target, shiftKey = false) => {
    const event = new window.KeyboardEvent("keydown", { key: "Tab", shiftKey, bubbles: true, cancelable: true });
    target.dispatchEvent(event);
    return event;
  };
  return { document: window.document, $, press };
}

describe("the sheet's focus trap", () => {
  it("finds the stops Tab reaches, in order", () => {
    const { $ } = page();
    expect(tabbables($("sheet")).map((el) => el.id)).toEqual(["close", "continue", "text", "send"]);
  });

  it("takes focus to the sheet's close button when it opens, where the focus ring shows", () => {
    const { document, $ } = page();
    $("opener").focus();
    trapFocus($("sheet"), { initial: $("close") });
    expect(document.activeElement).toBe($("close"));
  });

  it("takes focus to the container when no first stop is named", () => {
    const { document, $ } = page();
    $("opener").focus();
    trapFocus($("sheet"));
    expect(document.activeElement).toBe($("sheet"));
  });

  it("wraps Tab from the last stop to the first, and Shift+Tab from the first to the last", () => {
    const { document, $, press } = page();
    trapFocus($("sheet"));

    $("send").focus();
    expect(press($("send")).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe($("close"));

    expect(press($("close"), true).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe($("send"));
  });

  it("sends Shift+Tab from the sheet itself to its last stop", () => {
    const { document, $, press } = page();
    trapFocus($("sheet"));
    expect(press($("sheet"), true).defaultPrevented).toBe(true);
    expect(document.activeElement).toBe($("send"));
  });

  it("leaves Tab between the stops to the browser", () => {
    const { document, $, press } = page();
    trapFocus($("sheet"));
    $("text").focus();
    expect(press($("text")).defaultPrevented).toBe(false);
    expect(press($("text"), true).defaultPrevented).toBe(false);
    expect(document.activeElement).toBe($("text"));
  });

  it("brings focus that lands behind the sheet back to its first stop", () => {
    const { document, $ } = page();
    trapFocus($("sheet"), { initial: $("close") });
    $("behind").focus();
    expect(document.activeElement).toBe($("close"));
  });

  it("returns focus to the opener when the sheet closes, and lets go of the page", () => {
    const { document, $ } = page();
    $("opener").focus();
    const release = trapFocus($("sheet"), { initial: $("close") });
    $("text").focus();

    release();
    expect(document.activeElement).toBe($("opener"));
    $("behind").focus(); // the trap is gone: focus may go anywhere again
    expect(document.activeElement).toBe($("behind"));
  });

  it("does not chase an opener that went with the screen behind", () => {
    const { document, $ } = page();
    $("opener").focus();
    const release = trapFocus($("sheet"));
    $("opener").remove(); // "Open your week" changed the route
    $("send").focus();

    release();
    expect(document.activeElement).toBe($("send"));
  });
});
