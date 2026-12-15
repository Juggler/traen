import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, tick, unmount } from "svelte";
import Suggest from "./Suggest.svelte";
import { json } from "../testing.js";

// What /api/suggestions answers (traen/app/feedback_api.py): a stored row is its own four
// fields and nothing else. The box sends nowhere but the app, so it links nowhere either.
const row = (over = {}) => ({ id: 1, body: "The week strip lags.", kind: "bug",
                              created_at: "2026-11-09T08:00:00+00:00", ...over });

let app;
let target;

beforeEach(() => {
  try { localStorage.clear(); } catch { /* no storage: the draft is a nicety */ }
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

describe("the suggestion box", () => {
  it("lists the athlete's own suggestions with their kind, and links nowhere", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ suggestions: [row()] }))));
    app = mount(Suggest, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".item")).toHaveLength(1));
    expect(target.querySelector(".item .badge").textContent).toBe("Bug");
    expect(target.querySelector(".item .itembody").textContent).toBe("The week strip lags.");
    expect(target.querySelectorAll("a")).toHaveLength(0);
  });

  it("sends the text and kind, thanks the athlete and shows the saved row first", async () => {
    const saved = row({ id: 2, body: "Add week totals", kind: "idea", created_at: "2026-11-10T08:00:00+00:00" });
    vi.stubGlobal("fetch", vi.fn((url, init) => Promise.resolve(
      init?.method === "POST" ? json(saved, 201) : json({ suggestions: [row()] }),
    )));
    app = mount(Suggest, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".item")).toHaveLength(1));

    const ta = target.querySelector("textarea");
    ta.value = "  Add week totals  ";
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    await tick();
    target.querySelector(".send").click();

    await vi.waitFor(() => expect(target.querySelector(".msg.ok")).not.toBeNull());
    expect(target.querySelector(".msg.ok").textContent).toBe("✓ Sent — thank you. Feel free to add another.");
    const [, init] = fetch.mock.calls.find(([, i]) => i?.method === "POST");
    expect(JSON.parse(init.body)).toEqual({ body: "Add week totals", kind: "idea" });
    expect([...target.querySelectorAll(".item .itembody")].map((el) => el.textContent))
      .toEqual(["Add week totals", "The week strip lags."]);
    expect(target.querySelectorAll("a")).toHaveLength(0);
  });

  it("a suggestion taken but whose answer was cut off reads the list again", async () => {
    const saved = row({ id: 2, body: "Add week totals", kind: "idea" });
    let listed = [row()];
    vi.stubGlobal("fetch", vi.fn((url, init) => {
      if (init?.method !== "POST") return Promise.resolve(json({ suggestions: listed }));
      listed = [saved, row()];
      return Promise.resolve(new Response('{"id": 2, "bo', { status: 201 }));
    }));
    app = mount(Suggest, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".item")).toHaveLength(1));
    const ta = target.querySelector("textarea");
    ta.value = "Add week totals";
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    await tick();
    target.querySelector(".send").click();
    await vi.waitFor(() => expect(target.querySelector(".msg.ok")).not.toBeNull());
    await vi.waitFor(() => expect([...target.querySelectorAll(".item .itembody")].map((el) => el.textContent))
      .toEqual(["Add week totals", "The week strip lags."]));
  });

  it("Send stays in the keyboard's path with nothing to send and while it sends", async () => {
    let release;
    vi.stubGlobal("fetch", vi.fn((url, init) => (init?.method === "POST"
      ? new Promise((resolve) => { release = () => resolve(json(row({ id: 3 }), 201)); })
      : Promise.resolve(json({ suggestions: [] })))));
    app = mount(Suggest, { target });
    const send = target.querySelector(".send");
    expect(send.disabled).toBe(false);
    expect(send.getAttribute("aria-disabled")).toBe("true");
    send.click();
    await tick();
    expect(fetch.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);

    const ta = target.querySelector("textarea");
    ta.value = "Add week totals";
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    await tick();
    expect(send.getAttribute("aria-disabled")).toBeNull();
    send.focus();
    send.click();
    await vi.waitFor(() => expect(send.getAttribute("aria-busy")).toBe("true"));
    expect(send.disabled).toBe(false);
    expect(document.activeElement).toBe(send);
    send.click();  // a second press while it sends goes nowhere
    release();
    await vi.waitFor(() => expect(target.querySelector(".msg.ok")).not.toBeNull());
    expect(fetch.mock.calls.filter(([, i]) => i?.method === "POST")).toHaveLength(1);
  });

  // The send blames what the error's status says, as LoadError does (failureLine): a 5xx the server,
  // another status a refusal, none the connection. It never shows an exception's own text.
  it.each([
    ["a 5xx", () => Promise.resolve(json({ detail: "boom" }, 500)), "Couldn’t send. The server didn’t answer as it should. Try again in a moment."],
    ["a refusal", () => Promise.resolve(json({ detail: "body too long" }, 422)), "Couldn’t send. The server refused this request."],
    ["no answer", () => Promise.reject(new TypeError("Load failed")), "Couldn’t send. Check your connection and try again."],
  ])("a failed send after %s says who failed, in words", async (_, answer, words) => {
    vi.stubGlobal("fetch", vi.fn((url, init) => (init?.method === "POST" ? answer()
      : Promise.resolve(json({ suggestions: [] })))));
    app = mount(Suggest, { target });
    const ta = target.querySelector("textarea");
    ta.value = "Add week totals";
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    await tick();
    target.querySelector(".send").click();
    await vi.waitFor(() => expect(target.querySelector(".msg.err")).not.toBeNull());
    expect(target.querySelector(".msg.err").textContent).toBe(words);
  });

  it("titles itself under the top bar's heading, and stamps a suggestion on the viewer's own day", async () => {
    const zone = process.env.TZ;
    process.env.TZ = "Europe/Berlin";
    try {
      vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json({ suggestions: [row({ created_at: "2026-11-28T23:40:00+00:00" })] }))));
      app = mount(Suggest, { target });
      await vi.waitFor(() => expect(target.querySelectorAll(".item")).toHaveLength(1));
      expect(target.querySelector("h1")).toBeNull();
      expect(target.querySelector("h2").textContent).toBe("Found a bug, or have an idea?");
      expect(target.querySelector(".item .stamp").textContent).toBe("Sun 29 Nov 2026");
    } finally {
      if (zone === undefined) delete process.env.TZ;
      else process.env.TZ = zone;
    }
  });
});
