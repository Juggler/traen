import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SessionAssessment from "./SessionAssessment.svelte";
import { auth } from "../auth.svelte.js";
import { json } from "../testing.js";
import { liveProps } from "../testing.svelte.js";

// What the coach made of a done session, and its key part's facts, as the session page draws them.
const FACTS = { evidence: "measured", work: ["4 of 4 planned reps found."], held: ["Pace fell 2.1 %."],
                recoveries: null, strength: ["Completed 5 of 6 sets."], effort: ["The whole session was rated 8 of 10."],
                not_observed: ["Heart rate came from the wrist."] };
const VIEW = { outcome: "Partly achieved", why: "The last effort faded.", next: "Repeat", next_note: "Start slower.",
               on: "2027-01-11", came_in_since: [] };

let app;
let target;
let answer;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  auth.email = "someone@example.com";
  answer = () => json({ assessment: VIEW, key_part: FACTS });
  vi.stubGlobal("fetch", vi.fn(async () => answer()));
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  auth.email = null;
  vi.unstubAllGlobals();
});

const show = async (props = { id: "s_done100001" }) => {
  app = mount(SessionAssessment, { target, props });
  await settled();
};
const settled = async () => { for (let i = 0; i < 6; i += 1) await Promise.resolve(); await new Promise((r) => setTimeout(r, 0)); flushSync(); };
const words = () => target.textContent.replace(/\s+/g, " ").trim();

describe("the coach's assessment on the session page", () => {
  it("leads with the outcome, then why and what follows, and the facts below", async () => {
    await show();
    expect(fetch.mock.calls[0][0]).toContain("/api/plan/sessions/s_done100001/assessment");
    expect(target.querySelector(".outcome").textContent).toBe("Partly achieved");
    expect(words()).toMatch(/Partly achieved The last effort faded\. Next time: Repeat\. Start slower\./);
    expect([...target.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Work", "Early to late", "Not known"]);
  });

  it("leaves the effort and the sets to the athlete's own record, which this screen shows", async () => {
    await show();
    expect(words()).not.toContain("rated 8 of 10");
    expect(words()).not.toContain("5 of 6 sets");
  });

  it("says what came in after it was written", async () => {
    answer = () => json({ assessment: { ...VIEW, came_in_since: ["another recording", "a comment"] }, key_part: FACTS });
    await show();
    expect(words()).toContain("New since then: another recording, a comment");
  });

  it("shows the facts alone where nobody has assessed it, without what was not measured", async () => {
    answer = () => json({ assessment: null, key_part: FACTS });
    await show();
    expect(target.querySelector(".outcome")).toBeNull();
    expect([...target.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Work", "Early to late"]);
  });

  it("draws nothing for the session's length alone, which its card says, or for a session only ticked", async () => {
    for (const part of [{ work: ["The whole recording is 45 min against 45 planned."], held: [] }, { work: [], held: [] }]) {
      answer = () => json({ assessment: null, key_part: { ...FACTS, ...part } });
      await show();
      expect(words()).toBe("");
      await unmount(app);
      app = null;
    }
  });

  it("asks again when a note is added", async () => {
    const props = liveProps({ id: "s_done100001", notes: 0 });
    await show(props);
    answer = () => json({ assessment: { ...VIEW, came_in_since: ["a comment"] }, key_part: FACTS });
    props.notes = 1;
    flushSync();
    await settled();
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(words()).toContain("New since then: a comment");
  });

  it("says that it could not be loaded, and tries again", async () => {
    answer = () => json({ error: "The assessment could not be loaded." }, 500);
    await show();
    expect(words()).toContain("could not be loaded");
    answer = () => json({ assessment: VIEW, key_part: FACTS });
    target.querySelector("button").click();
    flushSync();
    await settled();
    expect(target.querySelector(".outcome").textContent).toBe("Partly achieved");
    expect(words()).not.toContain("could not be loaded");
  });
});
