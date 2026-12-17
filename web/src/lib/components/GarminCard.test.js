import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount, unmount } from "svelte";
import GarminCard from "./GarminCard.svelte";
import { addDays, localToday } from "../dates.js";
import { garminDay, NEW_SCRIPT_URL, RELAY_SCRIPT, yearFromToday } from "../garmin.js";
import { json } from "../testing.js";

// What GET /api/garmin serves: whether the scheduled sync reads Garmin through a key, what is known of a saved key
// (never the key), and Garmin's page that makes one. Days count from today, so no answer ages on the wall clock.
const PAGE = "https://connect.garmin.com/app/settings/personalApiToken";
const KEY = "gk-made-up-4f1c9a72e0b35d68";
const today = localToday();
const savedKey = (over = {}) => ({
  saved_on: addDays(today, -3), expires_on: addDays(today, 200), expires_in_days: 200, ...over,
});
const status = (route, key = null, relay = null) => ({ route, key, relay, create_key_url: PAGE });
// The token relay's address (WORKLOG D290): a capability, so the card never shows it once sent.
const RELAY = "https://script.google.com/macros/s/AKfycbMadeUpDeployment0042/exec";

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
});

const text = (el = target) => el.textContent.replace(/\s+/g, " ").trim();
const button = (label) => [...target.querySelectorAll("button")].find((b) => text(b) === label);
const keyField = () => target.querySelector('input[type="password"]');
const dateField = () => target.querySelector('input[type="date"]');
const form = () => target.querySelector("form");
function type(input, value) {
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}
/** The server: GET answers `read()`, PUT /api/garmin/key answers `write(body)` and /api/garmin/relay answers
 *  `relay(init)` (each a Response). */
function serve(read, write = () => json({}, 500), relay = () => json({}, 500)) {
  vi.stubGlobal("fetch", vi.fn((url, init = {}) => Promise.resolve(
    url === "/api/garmin/key" ? write(JSON.parse(init.body))
      : url === "/api/garmin/relay" ? relay(init) : json(read()),
  )));
}
const puts = () => fetch.mock.calls.filter(([url]) => url === "/api/garmin/key");
const relayCalls = () => fetch.mock.calls.filter(([url]) => url === "/api/garmin/relay");
const relayForm = () => target.querySelectorAll("form")[1];
const relayField = () => target.querySelector('input[type="url"]');
async function open(read, write, relay) {
  serve(read, write, relay);
  app = mount(GarminCard, { target });
  await vi.waitFor(() => expect(target.querySelector(".route")).not.toBeNull());
}
/** Nothing on the card holds the key: no text, no attribute, no field's value. */
function expectNoKey() {
  expect(target.textContent).not.toContain(KEY);
  expect(target.innerHTML).not.toContain(KEY);
  expect([...target.querySelectorAll("input")].map((i) => i.value)).not.toContain(KEY);
}

describe("Profile's Garmin card", () => {
  it.each([
    ["key", "Synced through your Garmin key"],
    ["none", "Garmin is not connected"],
  ])("says whether the sync reads Garmin through a key (%s)", async (route, line) => {
    await open(() => status(route));
    expect(target.querySelector("section.card > .sh h2").textContent).toBe("Garmin");
    expect(text(target.querySelector(".route"))).toBe(line);
  });

  it("with no key yet, holds the form open: the how-to, Garmin's page in a new tab, the key's field and a year's expiry", async () => {
    await open(() => status("none"));
    expect(form().hidden).toBe(false);
    expect(button("Replace key")).toBeUndefined();
    expect(text(target.querySelector(".how"))).toBe(
      "Create a key in Garmin Connect (opens in a new tab), choose one year, copy it and paste it here.");
    const link = target.querySelector(".how a");
    expect([link.href, link.target, link.rel]).toEqual([PAGE, "_blank", "noopener noreferrer"]);
    const field = keyField();
    expect([field.getAttribute("autocomplete"), field.getAttribute("spellcheck"), field.getAttribute("autocapitalize")])
      .toEqual(["off", "false", "off"]);
    expect(field.closest("label").querySelector(".flabel").textContent).toBe("Garmin key");
    expect(dateField().value).toBe(yearFromToday(today));
    expect(target.querySelector(".spec")).toBeNull();
  });

  it("with a key, shows the day it expires", async () => {
    await open(() => status("key", savedKey()));
    expect(text(target.querySelector(".route"))).toBe("Synced through your Garmin key");
    expect(text(target.querySelector(".spec"))).toBe(`Key expires ${garminDay(addDays(today, 200), today)}`);
    expect(target.querySelector(".warn")).toBeNull();
    // A key far from its end keeps the form folded behind Replace key.
    expect([button("Replace key").getAttribute("aria-expanded"), form().hidden]).toEqual(["false", true]);
    expect(button("Replace key").getAttribute("aria-controls")).toBe(form().id);
  });

  it("warns 30 days or less before the key expires, and opens the form by itself", async () => {
    await open(() => status("key", savedKey({ expires_on: addDays(today, 12), expires_in_days: 12 })));
    expect(text(target.querySelector(".warn"))).toBe("Your Garmin key expires in 12 days. Create a new one and paste it here.");
    expect([button("Replace key").getAttribute("aria-expanded"), form().hidden]).toEqual(["true", false]);
  });

  it.each([
    [30, "Your Garmin key expires in 30 days. Create a new one and paste it here."],
    [1, "Your Garmin key expires tomorrow. Create a new one and paste it here."],
    [0, "Your Garmin key expires today. Create a new one and paste it here."],
    [-2, "Your Garmin key has expired. Create a new one and paste it here."],
  ])("words the warning %i days from the end", async (days, line) => {
    await open(() => status("key", savedKey({ expires_on: addDays(today, days), expires_in_days: days })));
    expect(text(target.querySelector(".warn"))).toBe(line);
  });

  it("gives no warning 31 days from the end, nor for a key with no expiry", async () => {
    await open(() => status("key", savedKey({ expires_on: addDays(today, 31), expires_in_days: 31 })));
    expect(target.querySelector(".warn")).toBeNull();
    await unmount(app);
    app = null;
    await open(() => status("key", savedKey({ expires_on: null, expires_in_days: null })));
    expect(target.querySelector(".warn")).toBeNull();
    expect(text(target.querySelector(".spec"))).toBe("Key expires Not given");
  });

  it("sends the key once, empties the field, says Garmin accepted it and shows the status it answers", async () => {
    let current = status("none");
    await open(() => current, (body) => {
      current = status("key", savedKey({ saved_on: today, expires_on: body.expires_on, expires_in_days: 365 }));
      return json({ ...current, check: "accepted" });
    });
    type(keyField(), KEY);
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(text(target.querySelector(".ok"))).toBe("Garmin accepted the key."));
    const [[url, init]] = puts();
    expect([url, init.method]).toEqual(["/api/garmin/key", "PUT"]);
    expect(JSON.parse(init.body)).toEqual({ key: KEY, expires_on: yearFromToday(today) });
    expect(keyField().value).toBe("");
    expect(text(target.querySelector(".route"))).toBe("Synced through your Garmin key");
    expect(text(target.querySelector(".spec"))).toBe(`Key expires ${garminDay(yearFromToday(today), today)}`);
    // The key now saved, the form folds behind Replace key, which keeps the keyboard's place.
    expect([form().hidden, document.activeElement]).toEqual([true, button("Replace key")]);
    expectNoKey();
  });

  it("says a key stored but not yet checked will be checked at the next sync", async () => {
    await open(() => status("none"), () => json({ ...status("key", savedKey()), check: "unchecked" }));
    type(keyField(), KEY);
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(target.querySelector(".ok")).not.toBeNull());
    expect(text(target.querySelector(".ok"))).toBe(
      "Key saved. Garmin could not be reached to check it; it is checked at the next sync.");
    expect(keyField().value).toBe("");
    expectNoKey();
  });

  it("sends a cleared expiry as none", async () => {
    await open(() => status("none"), () => json({ ...status("key", savedKey({ expires_on: null, expires_in_days: null })), check: "accepted" }));
    type(keyField(), KEY);
    type(dateField(), "");
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(puts()).toHaveLength(1));
    expect(JSON.parse(puts()[0][1].body)).toEqual({ key: KEY, expires_on: null });
  });

  it("shows Garmin's refusal as the server words it, empties the field and keeps the form open", async () => {
    const refusal = "Garmin refused this key. Create a new one and paste it here.";
    await open(() => status("none"), () => json({ detail: refusal }, 422));
    type(keyField(), KEY);
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(target.querySelector(".err")).not.toBeNull());
    expect(text(target.querySelector(".err"))).toBe(refusal);
    expect(target.querySelector(".ok")).toBeNull();
    expect([keyField().value, form().hidden, document.activeElement]).toEqual(["", false, keyField()]);
    expect(keyField().getAttribute("aria-describedby")).toBe(target.querySelector(".err").id);
    expect(text(target.querySelector(".route"))).toBe("Garmin is not connected");
    expectNoKey();
  });

  it("never shows a refusal that repeats the key; a key the body check refuses reads as a paste slip", async () => {
    await open(() => status("none"), () => json({ detail: `Garmin refused ${KEY}.` }, 422));
    type(keyField(), KEY);
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(target.querySelector(".err")).not.toBeNull());
    expect(text(target.querySelector(".err"))).toBe("The server refused this request.");
    expectNoKey();

    await unmount(app);
    app = null;
    await open(() => status("none"), () => json({ detail: [{ loc: ["body", "key"], msg: "too short", type: "value_error" }] }, 422));
    type(keyField(), KEY);
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(target.querySelector(".err")).not.toBeNull());
    expect(text(target.querySelector(".err"))).toBe("That isn’t a whole Garmin key. Copy it again from Garmin Connect and paste it here.");
    expectNoKey();
  });

  it("pressed with an empty field, says what it needs and sends nothing", async () => {
    await open(() => status("none"));
    type(keyField(), "   ");
    target.querySelector("form button[type=submit]").click();
    await vi.waitFor(() => expect(target.querySelector(".err")).not.toBeNull());
    expect(text(target.querySelector(".err"))).toBe("Paste your Garmin key first.");
    expect([puts().length, document.activeElement]).toEqual([0, keyField()]);
  });

  it("opens Replace key on a press, and folding it empties the field", async () => {
    await open(() => status("key", savedKey()));
    button("Replace key").click();
    await vi.waitFor(() => expect(form().hidden).toBe(false));
    type(keyField(), KEY);
    button("Replace key").click();
    await vi.waitFor(() => expect(form().hidden).toBe(true));
    expect(keyField().value).toBe("");
    expectNoKey();
  });

  it("a failed read says it could not load the Garmin settings, with a Try again that reads them again", async () => {
    let fail = true;
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(fail ? json({ detail: "boom" }, 500) : json(status("key", savedKey())))));
    app = mount(GarminCard, { target });
    await vi.waitFor(() => expect(target.textContent).toContain("Couldn’t load your Garmin settings"));
    fail = false;
    button("Try again").click();
    await vi.waitFor(() => expect(text(target.querySelector(".route"))).toBe("Synced through your Garmin key"));
  });

  describe("the Google script that fetches Garmin's token", () => {
    /** Nothing on the card holds the relay's address once it is sent. */
    function expectNoRelay() {
      expect(target.innerHTML).not.toContain("AKfycbMadeUp");
      expect([...target.querySelectorAll("input")].map((i) => i.value)).not.toContain(RELAY);
    }

    it("is offered only once a key is saved", async () => {
      await open(() => status("none"));
      expect(button("Set up the Google script")).toBeUndefined();
      expect(relayField()).toBeNull();
    });

    it("with none set up, says what it is for and folds its steps", async () => {
      await open(() => status("key", savedKey()));
      expect(text(target.querySelector(".relay .how"))).toBe(
        "If Garmin refuses to give traen's server its sign-in token, a small Google script in your account can fetch it instead.");
      expect([button("Set up the Google script").getAttribute("aria-expanded"), relayForm().hidden]).toEqual(["false", true]);
      button("Set up the Google script").click();
      await vi.waitFor(() => expect(relayForm().hidden).toBe(false));
      expect(relayForm().querySelectorAll(".steps li")).toHaveLength(4);
      const link = relayForm().querySelector(".steps a");
      expect([link.href, link.target, link.rel]).toEqual([NEW_SCRIPT_URL, "_blank", "noopener noreferrer"]);
      expect(relayField().closest("label").querySelector(".flabel").textContent).toBe("Web app URL");
    });

    it("copies the script, or says the browser would not let it", async () => {
      const writeText = vi.fn(() => Promise.resolve());
      Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
      await open(() => status("key", savedKey()));
      button("Set up the Google script").click();
      button("Copy script").click();
      await vi.waitFor(() => expect(relayForm().textContent).toContain("Copied."));
      expect(writeText).toHaveBeenCalledWith(RELAY_SCRIPT);
      expect(RELAY_SCRIPT).toContain("traen-garmin-token-relay");
      writeText.mockImplementation(() => Promise.reject(new Error("denied")));
      button("Copy script").click();
      await vi.waitFor(() => expect(relayForm().textContent).toContain("Your browser didn't allow copying."));
    });

    it("sends the address once, says the script fetched a token, and never shows the address again", async () => {
      let current = status("key", savedKey());
      await open(() => current, undefined, () => {
        current = status("key", savedKey(), { saved_on: today });
        return json({ ...current, check: "accepted" });
      });
      button("Set up the Google script").click();
      type(relayField(), `  ${RELAY} `);
      relayForm().querySelector("button[type=submit]").click();
      await vi.waitFor(() => expect(text(target.querySelector(".relay .ok"))).toBe("Your script fetched a token from Garmin."));
      const [[url, init]] = relayCalls();
      expect([url, init.method, JSON.parse(init.body)]).toEqual(["/api/garmin/relay", "PUT", { url: RELAY }]);
      expect(text(target.querySelector(".relay .spec"))).toBe("Token fetched by Your Google script");
      expect([relayForm().hidden, button("Replace or remove the script")?.getAttribute("aria-expanded")]).toEqual([true, "false"]);
      expectNoRelay();
    });

    it("says a script Garmin gave no token just now is asked again at the next sync", async () => {
      await open(() => status("key", savedKey()), undefined,
        () => json({ ...status("key", savedKey(), { saved_on: today }), check: "unchecked" }));
      button("Set up the Google script").click();
      type(relayField(), RELAY);
      relayForm().querySelector("button[type=submit]").click();
      await vi.waitFor(() => expect(target.querySelector(".relay .ok")).not.toBeNull());
      expect(text(target.querySelector(".relay .ok"))).toBe(
        "Script saved. Garmin gave it no token just now; it is asked again at the next sync.");
    });

    it("shows the server's refusal, keeps the form open and the address in its field", async () => {
      const refusal = "The script didn't answer as traen's relay does.";
      await open(() => status("key", savedKey()), undefined, () => json({ detail: refusal }, 422));
      button("Set up the Google script").click();
      type(relayField(), RELAY);
      relayForm().querySelector("button[type=submit]").click();
      await vi.waitFor(() => expect(relayForm().querySelector(".err")).not.toBeNull());
      expect(text(relayForm().querySelector(".err"))).toBe(refusal);
      expect([relayForm().hidden, relayField().value, document.activeElement]).toEqual([false, RELAY, relayField()]);
      expect(target.querySelector(".relay .spec")).toBeNull();
    });

    it("pressed with an empty field, says what it needs and sends nothing", async () => {
      await open(() => status("key", savedKey()));
      button("Set up the Google script").click();
      relayForm().querySelector("button[type=submit]").click();
      await vi.waitFor(() => expect(relayForm().querySelector(".err")).not.toBeNull());
      expect(text(relayForm().querySelector(".err"))).toBe("Paste the web app URL first.");
      expect(relayCalls()).toHaveLength(0);
    });

    it("removes a saved script", async () => {
      await open(() => status("key", savedKey(), { saved_on: addDays(today, -1) }), undefined,
        () => json(status("key", savedKey())));
      button("Replace or remove the script").click();
      button("Remove the script").click();
      await vi.waitFor(() => expect(text(target.querySelector(".relay .ok"))).toBe("Script removed. Garmin is asked directly."));
      expect(relayCalls()[0][1].method).toBe("DELETE");
      expect(target.querySelector(".relay .spec")).toBeNull();
      expect(button("Set up the Google script")).toBeDefined();
    });
  });
});
