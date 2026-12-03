import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";
import ShoePick from "./ShoePick.svelte";
import { resetShoeWrites, shoeWrites } from "../shoes.svelte.js";
import { interactions } from "../interactions.svelte.js";
import { WARNING, grey, planned, recorded, soft } from "../fixtures/shoes.js";
import { json } from "../testing.js";

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  resetShoeWrites();
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const text = () => target.textContent.replace(/\s+/g, " ");
const button = (label) => [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === label);
function choose(value) {
  const select = target.querySelector("select");
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

describe("a planned run's shoe", () => {
  it("names the job's pick with its rule line, not confirmed, and the warning exactly as served", () => {
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    expect(target.querySelector(".name").textContent).toBe("Soft pair · Max-cushion shoe");
    expect(target.querySelector(".sub").textContent).toBe("Easy run → max-cushion shoe");
    expect(target.querySelector(".tag").textContent).toBe("Not confirmed");
    expect(target.querySelector(".warn").textContent).toBe(WARNING);
    expect(target.querySelector(".warn svg").innerHTML).not.toContain("M12 4 2.5 20h19z"); // no hazard sign
    expect(target.querySelector(".warn svg path")).not.toBeNull();
    // Change and Confirm, text buttons; the choice is behind Change, closed.
    expect([...target.querySelectorAll("button")].map((b) => b.textContent.trim())).toEqual(["Change", "Confirm"]);
    const change = button("Change");
    const choice = target.querySelector(`#${change.getAttribute("aria-controls")}`);
    expect([change.getAttribute("aria-expanded"), choice.hidden]).toEqual(["false", true]);
    change.click();
    flushSync();
    expect([change.getAttribute("aria-expanded"), choice.hidden, change.textContent.trim()]).toEqual(["true", false, "Done"]);
    expect(choice.querySelector("label").textContent).toContain("Shoe for this run");
  });

  it("confirms the pick with one tap: the athlete's choice at once, then the pages read again", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ session_id: "s_easy100042", shoe_id: "a",
                                                             chosen_by: "athlete", rule_row: null }))));
    const before = interactions.planVersion;
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    button("Confirm").click();
    flushSync();
    expect(target.querySelector(".tag")).toBeNull(); // no longer "not confirmed", before the server answers
    const [url, init] = fetch.mock.calls[0];
    expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/sessions/s_easy100042/shoe", "PUT", { shoe_id: "a" }]);
    await vi.waitFor(() => expect(interactions.planVersion).toBe(before + 1));
  });

  // A reviewer saw the controls vanish and the rows under them jump about 90 px once Confirm was pressed
  // (UI review 2026-12-02): the state now changes in place.
  it("shows Confirmed in place: the rule line, the state's line and Change all stay", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    const change = button("Change");
    const line = target.querySelector(".line");
    button("Confirm").focus();
    button("Confirm").click();
    flushSync();
    expect(target.querySelector(".ok").textContent.trim()).toBe("Confirmed");
    expect(target.querySelector(".ok").getAttribute("role")).toBe("status");
    // The line that held the tag and Confirm holds the state now, and Change is the same control.
    expect(target.querySelector(".line")).toBe(line);
    expect(line.contains(target.querySelector(".ok"))).toBe(true);
    expect(button("Change")).toBe(change);
    expect(button("Confirm")).toBeUndefined();
    // The rule line the athlete confirmed stays where it was, though an athlete's own pick carries none.
    expect(target.querySelector(".sub").textContent).toBe("Easy run → max-cushion shoe");
    // A keyboard keeps its place: the focus moves to Change, not to the page.
    expect(document.activeElement).toBe(change);
  });

  it("changes the shoe at once and takes it back, with the server's sentence, when refused", async () => {
    let answer;
    vi.stubGlobal("fetch", vi.fn(() => new Promise((resolve) => { answer = resolve; })));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view: planned() } });
    choose("b");
    flushSync();
    expect(target.querySelector(".name").textContent).toBe("Grey pair · Daily shoe");
    answer(json({ detail: "That shoe is retired: bring it back before you plan a run in it." }, 409));
    await vi.waitFor(() => expect(target.querySelector(".err")?.textContent)
      .toBe("That shoe is retired: bring it back before you plan a run in it."));
    expect(target.querySelector(".name").textContent).toBe("Soft pair · Max-cushion shoe");
    expect(target.querySelector(".tag").textContent).toBe("Not confirmed");
  });

  it("says No shoe yet quietly, offers the active shoes and no shoe, and takes a shoe off", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({}))));
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042",
                                              view: planned({ shoe: null, chosen_by: null, rule_line: null, warning: null }) } });
    expect(target.querySelector(".none").textContent).toBe("No shoe yet");
    expect([...target.querySelectorAll("option")].map((o) => o.textContent))
      .toEqual(["No shoe", "Soft pair (max-cushion shoe)", "Grey pair (daily shoe)"]);
    expect(button("Pick a shoe").getAttribute("aria-expanded")).toBe("false"); // the row's control says what it does
    expect(target.querySelector("label").textContent).toContain("Shoe for this run"); // the choice is labelled
    expect(target.querySelector(".line")).toBeNull(); // no shoe, no state to confirm
    choose("a");
    await tick();
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ shoe_id: "a" });
  });

  it("shows a later server value once a payload carried the choice", async () => {
    // The page re-renders with each payload read again; here a fresh mount per payload.
    const show = (view) => { app = mount(ShoePick, { target, props: { kind: "session", id: "s_easy100042", view } }); };
    const again = async (view) => { await unmount(app); show(view); flushSync(); };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ session_id: "s_easy100042", shoe_id: "b",
                                                             chosen_by: "athlete", rule_row: null }))));
    show(planned());
    choose("b");
    await vi.waitFor(() => expect(shoeWrites.busy).toEqual({}));
    await again(planned()); // a read issued before the write landed: the choice still shows
    expect(target.querySelector(".name").textContent).toBe("Grey pair · Daily shoe");
    await again(planned({ shoe: grey, chosen_by: "athlete", rule_line: null, warning: null })); // carried
    // Changed on the phone: Soft pair, the athlete's.
    await again(planned({ shoe: soft, chosen_by: "athlete", rule_line: null }));
    expect(target.querySelector(".name").textContent).toBe("Soft pair · Max-cushion shoe");
    expect(target.querySelector(".tag")).toBeNull();
  });

  it("asks for the shoe you test in on a test with none", () => {
    app = mount(ShoePick, { target, props: { kind: "session", id: "s_test000042", view: planned({
      shoe: null, chosen_by: null, rule_line: null, warning: null, prompt: "Pick the shoe you test in." }) } });
    expect(target.querySelector(".none").textContent).toBe("Pick the shoe you test in.");
  });
});

describe("a recorded run's shoe", () => {
  it("says where the shoe came from, and offers retired shoes apart", () => {
    app = mount(ShoePick, { target, props: { kind: "activity", id: "7300000001", view: recorded() } });
    expect(target.querySelector(".sub").textContent).toBe("From the planned session, not confirmed");
    expect(target.querySelector(".tag")).toBeNull(); // the line says it once
    expect(target.querySelector("optgroup").label).toBe("Retired");
    expect(target.querySelector("optgroup option").textContent).toBe("Old racer (race shoe)");
  });

  // Round 18 of the redesign: the activity page drew the shoe as an icon, "Shoe", the name, then "Pick a shoe"
  // beside an open select reading the same name; it is now the session's kit row.
  it("is the session's kit row: the name with Change beside it, the choice behind Change, Confirm a text button", () => {
    app = mount(ShoePick, { target, props: { kind: "activity", id: "7300000001", view: recorded() } });
    const row = target.querySelector(".kitrow");
    expect(row.querySelector(".cap").textContent).toBe("Shoe");
    expect(row.querySelector(".name").textContent).toBe("Soft pair · Max-cushion shoe");
    expect([...row.querySelectorAll("button")].map((b) => b.textContent.trim())).toEqual(["Change", "Confirm"]);
    expect(row.querySelector(".choice").hidden).toBe(true);
    button("Change").click();
    flushSync();
    expect(row.querySelector(".choice").hidden).toBe(false);
    expect(row.querySelector(".choice select").getAttribute("aria-label")).toBeNull();
    expect(row.querySelector(".choice .lbl").textContent).toBe("Shoe for this run");
    expect(target.querySelector(".ic")).toBeNull();
  });

  it("says a run before the shoe was added adds nothing to its distance", () => {
    app = mount(ShoePick, { target, props: { kind: "activity", id: "7300000001",
                                              view: recorded({ source: "athlete", adds_nothing: true }) } });
    expect(target.querySelector(".sub").textContent).toBe("Your choice");
    expect(text()).toContain("This run is dated before Soft pair was added, so it adds nothing to its distance.");
  });

  it("puts a shoe on the run through the activity's route", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activity_key: "7300000001", shoe_id: "b" }))));
    app = mount(ShoePick, { target, props: { kind: "activity", id: "7300000001", view: recorded() } });
    choose("b");
    await tick();
    expect(fetch.mock.calls[0][0]).toBe("/api/activities/7300000001/shoe");
    expect(target.querySelector(".sub").textContent).toBe("Your choice");
  });

  it("puts the activity's key into the route encoded", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ activity_key: "man_1/2", shoe_id: "b" }))));
    app = mount(ShoePick, { target, props: { kind: "activity", id: "man_1/2", view: recorded() } });
    choose("b");
    await tick();
    expect(fetch.mock.calls[0][0]).toBe("/api/activities/man_1%2F2/shoe");
  });

  it("names no shoe when the run has none", () => {
    app = mount(ShoePick, { target, props: { kind: "activity", id: "7300000001",
                                              view: recorded({ shoe: null, source: null }) } });
    expect(target.querySelector(".none").textContent).toBe("No shoe");
    expect(target.querySelector(".sub")).toBeNull();
  });
});
