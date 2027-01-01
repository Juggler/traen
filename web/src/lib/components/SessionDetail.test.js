import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, unmount } from "svelte";
import SessionDetail from "./SessionDetail.svelte";
import { interactions } from "../interactions.svelte.js";
import { json } from "../testing.js";
import { liveProps } from "../testing.svelte.js";
import { EASY_RUN, MOBILITY } from "../fixtures/sessions.js";

// The session screen's own writes, mounted: a comment and the completion tick that did not land say so
// beside their control (interactions.writeErrors), and a failed comment keeps the athlete's text.
const run = () => ({
  id: "s_easy100042", date: "2026-11-28", sport: "run", title: "Easy run", status: "today", duration_min: 40,
  structure: { kind: "endurance", steps: [] }, activity_key: null, execution: null,
});

// A done session's recording, on the page with it (traen/schemas/activity_detail.py), cut to what is drawn.
const recording = (over = {}) => ({
  key: "a_1", sport: "run", date: "2026-10-03", start: "07:05", duration_min: 41, session_id: "s_easy100042",
  headline: { duration_s: 2460, distance_km: 8, avg_hr: 141, max_hr: 156, load_score: 44, location_name: "Lakeside" },
  weather: { temp_c: 6, description: "Overcast" }, zones: { hr: { Z2: 40 } }, parts: [], peaks: [],
  laps: [{ duration_s: 300, distance_m: 1000 }, { duration_s: 310, distance_m: 1000 }],
  streams: { step_s: 5, channels: { hr: [130, 140, 150], speed: [3, 3.2, 3.3] } }, ...over,
});
const done = (over = {}) => ({
  ...structuredClone(EASY_RUN), status: "completed", activity_key: "a_1", recording: recording(),
  execution: { executed: true, provenance: "device", status: "completed", adherence_verdict: "yes", deltas: [], zones: [], sets: [] }, ...over,
});

let app;
let target;
beforeEach(() => {
  document.body.innerHTML = '<div id="page"></div>';
  target = document.querySelector("#page");
  interactions.comments = {};
  interactions.completions = {};
  interactions.writeErrors = {};
});
afterEach(async () => {
  if (app) await unmount(app);
  app = null;
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const show = () => {
  app = mount(SessionDetail, { target, props: { session: run(), embedded: true } });
  flushSync();
};
const box = () => target.querySelector("textarea[name=comment]");
const button = (label) => [...target.querySelectorAll("button")].find((b) => b.textContent.trim() === label);
const errorLine = () => target.querySelector(".writeerror")?.textContent ?? null;
const write = (text) => {
  box().value = text;
  box().dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
};

describe("the record card's note", () => {
  const row = () => button("Add a note");

  it("opens its box from the row, and the box takes the focus", () => {
    show();
    const note = target.querySelector(`#${row().getAttribute("aria-controls")}`);
    expect([row().getAttribute("aria-expanded"), note.hidden, note.contains(box())]).toEqual(["false", true, true]);
    row().click();
    flushSync();
    expect([row().getAttribute("aria-expanded"), note.hidden, document.activeElement]).toEqual(["true", false, box()]);
    row().click();
    flushSync();
    expect(note.hidden).toBe(true);
  });

  // The bug (UI review 2026-12-02): "Add" did nothing with the box empty, and nothing said why. It is never
  // drawn disabled (DESIGN.md, "Disabled buttons"): pressed empty, it says what it needs and focuses the box.
  it("says what Add needs when pressed with the box empty, sends nothing, and acts once there is a note", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    show();
    row().click();
    flushSync();
    const add = button("Add");
    const need = () => target.querySelector('.note [role="alert"]');
    expect([add.getAttribute("aria-disabled"), need()]).toEqual([null, null]);
    add.click();
    flushSync();
    expect(fetch).not.toHaveBeenCalled();
    expect(need().textContent).toBe("Write a note first.");
    expect(document.activeElement).toBe(target.querySelector("textarea[name=comment]"));
    write("Felt fine");
    expect(need()).toBe(null);
    add.click();
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

describe("finishing", () => {
  it("never calls a session done in part completed, beside its card's Partial", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), status: "partial" }, embedded: true } });
    flushSync();
    expect(button("Logged in part").getAttribute("aria-pressed")).toBe("true");
    expect(button("Completed")).toBeUndefined();
  });

  it("keeps a hand mark's pressed toggle first, calm, and the same button once its activity is read back", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ report: null })));
    const marked = { ...run(), status: "completed", activity_key: "m_1",
                     execution: { executed: true, provenance: "manual_logged", no_device_data: true } };
    const props = liveProps({ session: { ...run(), status: "completed" }, embedded: true });
    app = mount(SessionDetail, { target, props });
    flushSync();
    const toggle = button("Completed");
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    // Nothing orange lands where the thumb pressed: the only primary is the pressed toggle.
    expect([...target.querySelectorAll(".btn.primary")]).toEqual([toggle]);
    // The page answers with the logged activity, which turns the screen to the done one around the button.
    toggle.focus();
    props.session = { ...marked, recording: recording({ key: "m_1", streams: null, laps: [] }) };
    flushSync();
    expect(target.querySelector(".cols").classList.contains("spread")).toBe(true);
    expect(button("Completed")).toBe(toggle);
    expect(document.activeElement).toBe(toggle);
    const result = target.querySelector('[aria-labelledby$="-result"]');
    expect(toggle.compareDocumentPosition(result) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("finishes a swim in one card: the report, its Send saying what it needs, and marking it done without the sets", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null })));
    app = mount(SessionDetail, { target, props: { session: { ...run(), id: "s_swim000042", sport: "swim", title: "Pool swim" },
                                                  embedded: true } });
    flushSync();
    const card = target.querySelector('[aria-label="Log what you swam"]');
    expect(card.querySelector("h2").textContent.trim()).toBe("Log what you swam");
    const send = button("Send");
    const mark = button("Mark completed");
    expect([card.contains(send), card.contains(mark)]).toEqual([true, true]);
    expect([send.classList.contains("primary"), mark.classList.contains("secondary")]).toEqual([true, true]);
    // Never drawn disabled: pressed with the box empty, Send says what it needs and focuses the box.
    expect(send.getAttribute("aria-disabled")).toBe(null);
    expect(card.textContent).not.toContain("Write what you swam first.");
    send.click();
    flushSync();
    expect(card.querySelector('[role="alert"]').textContent).toBe("Write what you swam first.");
    expect(document.activeElement).toBe(card.querySelector("textarea"));
  });
});

describe("a comment", () => {
  const listed = () => [...target.querySelectorAll(".comment .cbody")].map((c) => c.textContent);
  const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };

  it("shows once while it sends: in the list, out of the box", async () => {
    const answer = deferred();
    vi.stubGlobal("fetch", vi.fn(() => answer.promise));
    show();
    write("Legs heavy for the first 2 km");
    button("Add").click();
    flushSync();
    expect(listed()).toEqual(["Legs heavy for the first 2 km"]);
    expect(box().value).toBe("");
    answer.resolve(json({ id: "c1", body: "Legs heavy for the first 2 km", created_at: "2026-11-28T08:00:00Z" }));
    await vi.waitFor(() => expect(button("Add").getAttribute("aria-busy")).toBeNull());
    expect([listed(), box().value, errorLine()]).toEqual([["Legs heavy for the first 2 km"], "", null]);
  });

  it("that did not land comes back to the box and says so; sent again, it lands", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "boom" }, 500)));
    show();
    write("Legs heavy for the first 2 km");
    button("Add").click();
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t save your note. Try again."));
    expect(box().value).toBe("Legs heavy for the first 2 km");
    expect(listed()).toEqual([]);

    fetch.mockResolvedValueOnce(json({ id: "c1", body: "Legs heavy for the first 2 km", created_at: "2026-11-28T08:00:00Z" }));
    button("Add").click();
    await vi.waitFor(() => expect(errorLine()).toBeNull());
    expect(box().value).toBe("");
    expect(listed()).toEqual(["Legs heavy for the first 2 km"]);
  });

  it("that did not land comes back as it was typed, ahead of a new note the athlete started", async () => {
    const answer = deferred();
    vi.stubGlobal("fetch", vi.fn(() => answer.promise));
    show();
    write("  First note\n");
    button("Add").click();
    flushSync();
    write("Second note");
    answer.resolve(json({ detail: "boom" }, 500));
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t save your note. Try again."));
    // Neither is lost: the failed note keeps its own spacing, the new one follows it.
    expect(box().value).toBe("  First note\nSecond note");
  });

  it("is sent once while its send is on its way", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    show();
    write("Felt fine");
    button("Add").click();
    flushSync();
    write("Felt fine");
    button("Add").click();
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

// The design audit of 12-03: traen sends no session to a watch, so the plan's flag drew a line ("Not sent to
// your watch") that said something of no session, and on a ride or a swim it was the Kit section's one row.
describe("the kit", () => {
  it("draws no watch line, and no Kit section with nothing else in it", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), sport: "bike" }, embedded: true } });
    flushSync();
    expect(target.textContent).not.toContain("watch");
    expect([...target.querySelectorAll("h2")].map((h) => h.textContent.trim())).not.toContain("Kit");
  });

  it("keeps the gear the session needs", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), equipment: ["mat"] },
                                                  embedded: true } });
    flushSync();
    const kit = [...target.querySelectorAll("h2")].find((h) => h.textContent.trim() === "Kit")?.closest("section");
    expect([...kit.querySelectorAll("dt, dd")].map((el) => el.textContent.trim())).toEqual(["Gear", "mat"]);
    expect(kit.textContent).not.toContain("watch");
  });
});

describe("the completion tick", () => {
  it("that did not land is taken back and says so beside the button", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "boom" }, 500)));
    show();
    button("Mark completed").click();
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t mark it completed. Try again."));
    expect(button("Mark completed").getAttribute("aria-pressed")).toBe("false");
  });
});

describe("a swim", () => {
  const swim = (status) => ({ ...run(), id: "s_swim000042", sport: "swim", title: "Pool swim", status });

  it("dated after today offers no report to send, which the server would refuse (BH-49)", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null })));
    app = mount(SessionDetail, { target, props: { session: swim("planned"), embedded: true } });
    flushSync();
    expect(target.querySelector('[aria-label="Log what you swam"]')).toBeNull();
    expect(fetch).not.toHaveBeenCalled(); // nor asks for a parse in flight
  });

  it("on its day offers the report", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null })));
    app = mount(SessionDetail, { target, props: { session: swim("today"), embedded: true } });
    flushSync();
    expect(target.querySelector('[aria-label="Log what you swam"]')).not.toBeNull();
  });

  // Read on a real swim: its empty "Log what you swam" stood over how it went.
  it("done with its sets logged, says how it went first and keeps writing it again in a fold", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ job: null, report: null })));
    const recorded = { ...swim("completed"), activity_key: "m_1", recording: recording({ key: "m_1", sport: "swim", streams: null, laps: [], zones: {} }),
                       execution: { executed: true, provenance: "manual_logged", status: "completed", deltas: [] } };
    const report = { text: "10x100", sets: [{ order: 1, intent: "work", reps: 10, rep_distance_m: 100, rep_seconds: 90 }] };
    const props = liveProps({ session: recorded, embedded: true });
    app = mount(SessionDetail, { target, props });
    flushSync();
    const log = () => target.querySelector('[aria-label="Log what you swam"], [aria-label="Change what you swam"]');
    const box = () => target.querySelector("textarea[name=swim-report]");
    const before = box();
    expect([log().classList.contains("later"), box().closest("[hidden]")]).toEqual([false, null]);

    props.session = { ...recorded, swim_report: report };
    flushSync();
    expect([log().ariaLabel ?? log().getAttribute("aria-label"), log().classList.contains("later")]).toEqual(["Change what you swam", true]);
    // The same box, so what is in it and a reading under way are kept.
    expect([box() === before, box().closest("[hidden]") === null]).toEqual([true, false]);
    button("Change what you swam").click();
    flushSync();
    expect(box().closest("[hidden]")).toBeNull();
    button("Change what you swam").click();
    interactions.swimJobs = { [recorded.id]: { id: "j1", status: "draft", report, gate: { flags: [] } } };
    flushSync();
    expect(box().closest("[hidden]")).toBeNull(); // a reading that asks something is never folded away
    interactions.swimJobs = {}; // cancelled, it hands the words back to a box still on the screen
    flushSync();
    expect(box().closest("[hidden]")).toBeNull();
    props.session = { ...recorded, swim_report: { ...report, text: "12x100" } };
    flushSync();
    expect(box().closest("[hidden]")).not.toBeNull(); // logged, what was swum leads again
  });
});

// The design audit of 2026-12-03: "Session structure" and "Kit" were headings, while the purpose, the why,
// the note and the changes were rows behind a glyph, three systems on one sheet. Now two tiers: each section
// of the session opens with the one heading, the why folds under the purpose it explains, and the foot (the
// note and the changes) is quiet, below the headings' weight (the design critic of 2026-12-03).
describe("the sheet's sections", () => {
  const session = { ...run(), purpose: "Build aerobic endurance.", description: "Keep it conversational.",
                    changes: [{ kind: "created", author: "Claude", day: "2026-11-27", time: "08:00", reason: "Base week." }] };
  const words = (el) => el.textContent.replace(/\s+/g, " ").trim();

  it("each open with one heading, the why folded under the purpose, and no section leads with a glyph", () => {
    app = mount(SessionDetail, { target, props: { session, embedded: true } });
    flushSync();
    const sections = [...target.querySelectorAll("section.card")];
    const headed = sections.filter((s) => s.querySelector("h2.h"));
    expect(headed.map((s) => words(s.querySelector("h2.h")))).toEqual(["Session structure", "Purpose"]);
    expect(headed.filter((s) => !words(s).startsWith(words(s.querySelector("h2.h"))))).toEqual([]);
    const purpose = headed[1];
    expect(purpose.querySelector("button[aria-expanded]").textContent.trim()).toBe("Why this session?");
    expect(target.querySelectorAll("section.card svg.ic")).toHaveLength(0);
  });

  it("ends in a quiet foot: the note an underlined word, then the changes, neither a heading", () => {
    // The session's own day: a change from another year than today's names its year.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-28T12:00:00"));
    app = mount(SessionDetail, { target, props: { session, embedded: true } });
    flushSync();
    const foot = target.querySelector("section.card.foot");
    expect(foot.querySelector("h2.h")).toBeNull();
    expect([...foot.querySelectorAll("button[aria-expanded]")].map((b) => words(b)))
      .toEqual(["Add a note", "1 change to this session Fri 27 Nov, by Claude"]);
    expect(foot.querySelector(".addnote").textContent).toBe("Add a note");
  });

  it("with no purpose, heads the why on its own", () => {
    app = mount(SessionDetail, { target, props: { session: { ...session, purpose: null }, embedded: true } });
    flushSync();
    expect([...target.querySelectorAll("section.card h2.h")].map(words)).toEqual(["Session structure", "Why this session?"]);
  });
});

// A desktop's two columns (DESIGN.md, "Desktop"): the card in the column held in view, every section in the
// sheet beside it, so the CSS sets them side by side from the page's own width; a session the plan no
// longer holds is its one card. The layout itself is measured in a browser (test_desk_detail_screens.py).
describe("the columns", () => {
  it("hold the card on its own and every section in the sheet beside it", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), purpose: "Build aerobic endurance." } } });
    flushSync();
    const cols = target.querySelector(".detail > .cols");
    expect([...cols.children].map((el) => el.className.split(" ")[0])).toEqual(["held", "sheet"]);
    expect(cols.querySelector(".held > article.hero")).not.toBeNull();
    expect(cols.querySelector(".held section")).toBeNull();
    expect(cols.querySelectorAll(".sheet > .part > section.card").length).toBeGreaterThan(1);
  });

  it("are not drawn for a session the plan no longer holds", () => {
    app = mount(SessionDetail, { target, props: { session: null } });
    flushSync();
    expect(target.querySelector(".cols")).toBeNull();
    expect(target.querySelector(".detail > section.gone")).not.toBeNull();
  });
});

describe("why this session", () => {
  it("opens and closes the plan's notes from one fold, its chevron turning with it", () => {
    app = mount(SessionDetail, { target, props: { session: { ...run(), description: "Keep it conversational." }, embedded: true } });
    flushSync();
    const fold = button("Why this session?");
    const notes = target.querySelector(`#${fold.getAttribute("aria-controls")}`);
    expect([fold.getAttribute("aria-expanded"), notes.hidden, notes.textContent]).toEqual(["false", true, "Keep it conversational."]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), notes.hidden, fold.querySelector(".chev").classList.contains("open")])
      .toEqual(["true", false, true]);
    fold.click();
    flushSync();
    expect([fold.getAttribute("aria-expanded"), notes.hidden]).toEqual(["false", true]);
  });
});

// The redesign of 12-02 (DESIGN.md, principle 6): once a session is done its result leads and its step list
// folds to one line, its count beside its name; before, the list stands open with no fold.
describe("the step list", () => {
  const heading = () => target.querySelector('[id$="-structure"]');
  it("stands open before the session and after it", () => {
    for (const session of [structuredClone(EASY_RUN), done()]) {
      app = mount(SessionDetail, { target, props: { session, embedded: true } });
      flushSync();
      expect(heading().querySelector("button")).toBeNull();
      expect(target.querySelector(".structure").textContent).toContain("Warm-up");
      unmount(app);
    }
    app = null;
  });
});

// The done session is one screen (WORKLOG D305): the recording was a second one behind "View activity data".
describe("a done session", () => {
  const text = (el) => el.textContent.replace(/\s+/g, " ").trim();
  const sections = () => [...target.querySelectorAll(".sheet h2")].map(text);
  const draw = (session) => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ report: null })));
    app = mount(SessionDetail, { target, props: { session, embedded: true } });
    flushSync();
  };

  it("shows its recording at once: no button leads to another screen", () => {
    draw(done());
    expect(target.querySelector(".chart svg")).not.toBeNull();
    expect(button("View activity data")).toBeUndefined();
    expect(sections()).toEqual(["How it went", "Figures", "Laps 2", "After the session", "Purpose", "Session structure"]);
  });

  it("says on its card what was done, when, where, and the plan in one line", () => {
    draw(done());
    const card = target.querySelector(".hero");
    expect(text(card.querySelector(".eyebrow"))).toBe("Sat 3 Oct, 07:05, Run");
    expect(text(card.querySelector(".details"))).toBe("Lakeside, 6 °C, overcast");
    expect([...card.querySelectorAll(".fig")].map(text)).toEqual(["41min Duration", "8km Distance", "5:08/km Avg pace", "141bpm Avg HR", "44 Load"]);
    expect(text(card.querySelector(".planned"))).toMatch(/^Planned /);
    // The planned profile stands with the plan, not on what was done.
    expect(card.querySelector(".profile")).toBeNull();
  });

  it("asks for one note, the record's, and keeps the ones already written", () => {
    const session = done();
    interactions.comments = { [session.id]: [{ id: "c1", body: "Windy on the way out", created_at: "2026-10-03T10:00:00Z" }] };
    draw(session);
    expect(button("Add a note")).toBeUndefined();
    expect([...target.querySelectorAll("textarea")]).toHaveLength(1);
    expect(text(target.querySelector(".notes"))).toContain("Windy on the way out");
  });

  // The box left the screen as the watch's activity arrived, and took an unsent note with it.
  it("keeps the box of a note not sent yet when the watch's recording arrives, until it is", async () => {
    const answer = {};
    vi.stubGlobal("fetch", vi.fn((url, init) => (init?.method === "POST"
      ? new Promise((resolve) => { answer.resolve = resolve; }) : Promise.resolve(json({ report: null })))));
    const props = liveProps({ session: done({ status: "today", activity_key: null, recording: null, execution: null }), embedded: true });
    app = mount(SessionDetail, { target, props });
    flushSync();
    write("Felt fine");
    props.session = done();
    flushSync();
    expect(box().value).toBe("Felt fine");
    button("Add").click();
    flushSync();
    answer.resolve(json({ detail: "boom" }, 500));
    await vi.waitFor(() => expect(errorLine()).toBe("Couldn’t save your note. Try again."));
    expect(box().value).toBe("Felt fine");
    button("Add").click();
    flushSync();
    answer.resolve(json({ id: "c1", body: "Felt fine", created_at: "2026-10-03T10:00:00Z" }));
    await vi.waitFor(() => expect(button("Add a note")).toBeUndefined());
    expect(text(target.querySelector(".notes"))).toContain("Felt fine");
  });

  it("logged by hand says so, and has no chart to draw", () => {
    draw(done({ activity_key: "m_1", recording: recording({ key: "m_1", streams: null, laps: [], zones: {} }),
                execution: { executed: true, provenance: "manual_logged", no_device_data: true, deltas: [] } }));
    expect(target.querySelector(".chart")).toBeNull();
    expect(text(target.querySelector('[aria-labelledby$="-result"]'))).toContain("Logged manually");
  });

  it("a strength session keeps its log as the screen, the watch's recording after it", () => {
    draw({ ...structuredClone(MOBILITY), status: "completed", activity_key: "a_1", recording: recording({ sport: "strength", laps: [] }),
           execution: { executed: true, provenance: "device", status: "completed", deltas: [] } });
    expect(target.querySelector(".cols").classList.contains("spread")).toBe(false);
    const at = (name) => sections().findIndex((s) => s.startsWith(name));
    expect(at("Exercises")).toBeGreaterThan(-1);
    expect(at("Figures")).toBeGreaterThan(at("Exercises"));
    expect(button("Add a note")).toBeDefined();
  });
});

// A done strength card's counts are the plan's, labelled so as the main set's are; before the session
// they need no label (the design audit of 2026-12-03 read "4 Exercises, 8 Sets" as done figures).
describe("a strength session's counts", () => {
  const set = { block_index: 0, item_index: 0, set_index: 1, title: "Split squat", mode: "reps", target_reps_min: 6,
                target_reps_max: 8, load_unit: "kg", outcome: "pending", actual: null };
  const strength = (extra = {}) => ({
    ...structuredClone(MOBILITY), status: "today", duration_min: 30,
    structure: { kind: "strength", steps: [], blocks: [{ items: [
      { kind: "exercise", sets: [set, { ...set, set_index: 2 }] },
      { kind: "exercise", sets: [{ ...set, item_index: 1, title: "Calf raise" }] },
    ] }] },
    ...extra,
  });
  const counts = () => target.querySelector('section.mainset[aria-label="Exercises"]');

  it("says the plan's counts bare before the session and as Planned once it is done", () => {
    app = mount(SessionDetail, { target, props: { session: strength(), embedded: true } });
    flushSync();
    expect(counts().querySelector(".ms-name")).toBeNull();
    expect(counts().textContent.replace(/\s+/g, " ").trim()).toBe("2 Exercises 3 Sets");
    unmount(app);

    const done = strength({ status: "completed", activity_key: "a_1",
                            execution: { executed: true, provenance: "device", status: "completed" } });
    app = mount(SessionDetail, { target, props: { session: done, embedded: true } });
    flushSync();
    expect(counts().querySelector(".ms-name").textContent).toBe("Planned");
  });
});
