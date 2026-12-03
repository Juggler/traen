import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import Scale from "./Scale.svelte";
import Inbox from "./Inbox.svelte";
import ReportFields from "./ReportFields.svelte";
import { _resetPending, inbox } from "../inbox.svelte.js";

// One scale for every numbered answer (the design audit of 2026-12-03 found the check-in's and the
// post-session record's built apart: five wide answers a row against six, a 1 px edge against 1.5 px).
let apps = [];
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  for (const app of apps) await unmount(app);
  apps = [];
  vi.unstubAllGlobals();
});
const show = (component, props, into = target) => {
  apps.push(mount(component, { target: into, props }));
  flushSync();
};
const answers = (root = target) => [...root.querySelectorAll(".sbtn")];

describe("the scale", () => {
  it("marks the chosen answer pressed and hands a tap to its parent", () => {
    const onpick = vi.fn();
    show(Scale, { values: [1, 2, 3], chosen: 2, label: "Effort, 1 to 3", onpick });
    expect(target.querySelector('[role="group"]').getAttribute("aria-label")).toBe("Effort, 1 to 3");
    expect(answers().map((b) => b.getAttribute("aria-pressed"))).toEqual(["false", "true", "false"]);
    answers()[2].click();
    expect(onpick).toHaveBeenCalledWith(3);
  });

  it("while an answer is sent, holds every answer focusable and says so", () => {
    show(Scale, { values: [0, 1], label: "Calf", busy: true });
    expect(answers().every((b) => !b.disabled && b.getAttribute("aria-disabled") === "true")).toBe(true);
  });

  it("puts a word under an answer and names the answer by it", () => {
    show(Scale, { values: [1, 2, 3], label: "Feel", words: { 1: "Poor", 3: "Great" },
                  nameOf: (n) => (n === 1 ? "1, poor" : `${n}`) });
    expect([...target.querySelectorAll(".ends span")].map((s) => s.textContent)).toEqual(["Poor", "", "Great"]);
    expect(target.querySelector(".ends").getAttribute("aria-hidden")).toBe("true");
    expect(answers()[0].getAttribute("aria-label")).toBe("1, poor");
  });

  it("is the one the check-in and the post-session record both ask on", () => {
    _resetPending();
    Object.assign(inbox, { items: [{ id: "q", kind: "scale_0_10", title: "Calf 0-10?", body: null, answer: null,
                                     answered: false }], date: "2026-12-03", answering: {}, errors: {}, refused: {},
                           error: null });
    vi.stubGlobal("CSS", { escape: (s) => s });
    target.innerHTML = '<div id="checkin"></div><div id="record"></div>';
    show(Inbox, {}, target.querySelector("#checkin"));
    show(ReportFields, { effort: "", feel: "", notes: "" }, target.querySelector("#record"));
    // Svelte scopes a component's styles by one class: the same class on every answer is the same component.
    const scoped = (b) => [...b.classList].filter((c) => c.startsWith("svelte-")).join(" ");
    const classes = new Set(answers().map(scoped));
    expect(answers(target.querySelector("#checkin"))).toHaveLength(11);
    expect(answers(target.querySelector("#record"))).toHaveLength(15);
    expect([...classes]).toHaveLength(1);
    expect([...classes][0]).toMatch(/^svelte-/);
  });
});
