import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Inbox from "./Inbox.svelte";
import { _resetPending, inbox } from "../inbox.svelte.js";
import { json } from "../testing.js";

// A check-in answered on Today, mounted (the UI review of 2026-12-02): the card stays where the thumb
// left it, showing the saved answer, and folds on the next visit. Invented question, as the card holds it.
const checkIn = (over = {}) => ({ id: "q_calf", kind: "scale_0_10", title: "Calf soreness 0-10?", body: null,
                                  answer: null, answered: false, ...over });

let app;
let target;
let answer; // resolves the answer's POST
beforeEach(() => {
  _resetPending();
  Object.assign(inbox, { items: [checkIn()], date: "2026-12-02", answering: {}, errors: {}, refused: {}, error: null });
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = () => resolve(json({ ok: true })); })));
  vi.stubGlobal("CSS", { escape: (s) => s }); // jsdom has none; the card hands focus across by it
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const show = () => {
  app = mount(Inbox, { target });
  flushSync();
};
const scale = () => [...target.querySelectorAll(".sbtn")];
const sent = () => target.querySelector(".sent")?.textContent.trim() ?? null;

describe("a check-in answered here", () => {
  it("keeps its card open over the answer, during the save and after it, the pressed number keeping the focus", async () => {
    show();
    const three = scale()[3];
    three.focus();
    three.click();
    flushSync();
    // Sent, not yet saved: nothing folds, nothing moves.
    expect(target.querySelector(".foldrow")).toBeNull();
    expect(scale()).toHaveLength(11);
    answer();
    await vi.waitFor(() => expect(target.querySelector("[data-inbox-status]").textContent).toBe("Answer saved."));
    expect(target.querySelector(".foldrow")).toBeNull();
    expect(scale()[3]).toBe(three);
    expect(three.getAttribute("aria-pressed")).toBe("true");
    expect(document.activeElement).toBe(three);
    expect(sent()).toBe("Answered 3 · tap another number to change it");
    // Its head is the one it had, so the scale did not move down under the thumb.
    expect(target.querySelector(".headbtn")).toBeNull();
  });

  it("is folded over its answer on the next visit, and opens to change it", async () => {
    inbox.items = [checkIn({ answer: "3", answered: true })];
    show();
    const fold = target.querySelector(".foldrow");
    expect(fold.querySelector(".foldanswer").textContent).toBe("3");
    fold.click();
    flushSync();
    await vi.waitFor(() => expect(scale()).toHaveLength(11));
    expect(target.querySelector(".headbtn").getAttribute("aria-expanded")).toBe("true");
    expect(sent()).toBe("Answered 3 · tap another number to change it");
  });

  it("a refused answer leaves the card open and unanswered, with the reason", async () => {
    fetch.mockImplementation(async () => json({ detail: "outside the check-in's window" }, 409));
    show();
    scale()[7].click();
    await vi.waitFor(() => expect(target.querySelector(".err")?.textContent).toBe("Not saved: outside the check-in's window"));
    expect(scale()).toHaveLength(11);
    expect(sent()).toBeNull();
  });
});
