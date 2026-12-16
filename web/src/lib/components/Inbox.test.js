import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Inbox from "./Inbox.svelte";
import { _resetPending, inbox } from "../inbox.svelte.js";
import { interactions } from "../interactions.svelte.js";
import { bare, json, markup } from "../testing.js";
import { flushSync, mount, unmount } from "svelte";

// A check-in as the card holds it (inbox.svelte.js's checkInItems).
const checkIn = (over = {}) => ({ id: "q_knee", kind: "scale_0_10", title: "Left knee pain 0-10?",
                                  body: "The knee swelled after the long run.", answer: null, answered: false,
                                  ...over });

beforeEach(() => {
  inbox.items = [];
  inbox.error = null;
  inbox.answering = {};
  inbox.errors = {};
  inbox.refused = {};
  interactions.loading = false;
});

describe("check-ins load failure", () => {
  it("shows an announced, actionable error even when no check-ins have loaded", () => {
    inbox.error = "private SQL / server detail";
    const body = markup(Inbox);
    expect(body).toContain('aria-live="polite"');
    expect(body).toContain("Couldn’t load your check-ins. Try again.");
    expect(body).toMatch(/<button[^>]*type="button"[^>]*>\s*Try again\s*</);
    expect(body).not.toContain(inbox.error);
  });

  it("keeps the retry button focusable while the state is read: busy, never natively disabled", () => {
    inbox.error = "failed";
    interactions.loading = true;
    const body = markup(Inbox);
    expect(body).toMatch(/<button[^>]*aria-busy="true"[^>]*>\s*Trying again…\s*</);
    expect(body).not.toMatch(/<button[^>]*\sdisabled[^>]*>\s*Trying again…/);
  });

  it("keeps existing check-ins visible beside the failure", () => {
    inbox.error = "failed";
    inbox.items = [checkIn()];
    expect(markup(Inbox)).toContain("Left knee pain 0-10?");
  });

  it("has no error or retry action after recovery", () => {
    const body = markup(Inbox);
    expect(body).not.toContain("Couldn’t load");
    expect(body).not.toContain("Try again");
  });
});

describe("a check-in", () => {
  it("says what it is and why it is asked, and promises no coach", () => {
    inbox.items = [checkIn()];
    const body = bare(markup(Inbox));
    expect(body).toMatch(/class="kicker[^"]*">Check-in</);
    expect(body).toMatch(/<h2 class="title[^"]*">Left knee pain 0-10\?</);
    expect(body).toContain("The knee swelled after the long run.");
    expect(body).not.toMatch(/coach/i);
  });

  it("takes a 0-10 score in eleven buttons that stay focusable while an answer is sent", () => {
    // aria-disabled, not disabled: a disabled button drops a keyboard user's focus to the
    // page while the answer is on its way (the phase 4 review, P4-06).
    inbox.items = [checkIn()];
    inbox.answering = { q_knee: true };
    const body = markup(Inbox);
    expect(body.match(/<button[^>]*class="sbtn[^"]*"/g)).toHaveLength(11);
    expect(body).toMatch(/<button[^>]*class="sbtn[^"]*"[^>]*aria-disabled="true"/);
    expect(body).not.toMatch(/<button[^>]*class="sbtn[^"]*"[^>]*\sdisabled/);
    expect(body).toMatch(/aria-live="polite">[\s\S]{0,200}data-inbox-status/);
  });

  it("takes yes or no", () => {
    inbox.items = [checkIn({ kind: "bool", title: "Slept well?" })];
    const body = bare(markup(Inbox));
    expect(body).toMatch(/aria-pressed="false"[^>]*>Yes</);
    expect(body).toMatch(/aria-pressed="false"[^>]*>No</);
  });

  it("takes the athlete's own words in a labelled field, and its Send says why it cannot send yet", () => {
    inbox.items = [checkIn({ kind: "text", title: "How did the long run feel?" })];
    const body = bare(markup(Inbox));
    expect(body).toContain('aria-label="Your answer to: How did the long run feel?"');
    expect(body).toMatch(/<button[^>]*class="send[^"]*"[^>]*aria-disabled="true"[^>]*aria-describedby="q_knee-send-why"/);
    expect(body).toContain("Write your answer first.");
  });

  it("says plainly why an answer was refused, not that the connection failed", () => {
    inbox.items = [checkIn()];
    inbox.errors = { q_knee: "HttpError: outside" };
    inbox.refused = { q_knee: "2026-10-28 is outside the check-in's window 2026-10-29..2026-11-04" };
    const body = bare(markup(Inbox));
    expect(body).toMatch(/role="alert"[^>]*>Not saved: 2026-10-28 is outside the check-in's window/);
    expect(body).not.toContain("check your connection");
  });

  it("still blames the connection for a save that failed without a refusal", () => {
    inbox.items = [checkIn()];
    inbox.errors = { q_knee: "NetworkError: could not reach the server" };
    expect(bare(markup(Inbox))).toContain("Couldn’t save that — check your connection and try again.");
  });

  it("folds once answered, showing the answer, and reopens to change it", () => {
    inbox.items = [checkIn({ answer: "3", answered: true })];
    const body = bare(markup(Inbox));
    expect(body).toMatch(/<button[^>]*class="foldrow[^"]*"[^>]*aria-expanded="false"/);
    expect(body).toMatch(/class="foldanswer[^"]*">3</);
    expect(body).not.toContain('class="sbtn');
  });
});

// A check-in answered on Today, mounted (the UI review of 2026-12-02): the card stays where the thumb
// left it, showing the saved answer, and folds on the next visit. Invented question, as the card holds it.
describe("a check-in answered here", () => {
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
