import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushSync, mount, tick, unmount } from "svelte";
import Coach from "./Coach.svelte";
import CoachMessage from "./CoachMessage.svelte";
import Composer from "./Composer.svelte";
import ToolCalls from "./ToolCalls.svelte";
import { coach } from "../../coachStore.svelte.js";
import { bare, json, markup } from "../../testing.js";

// The Coach screen's components (components/coach/). Invented messages throughout.
const at = "2026-12-19T09:00:00Z";
const athlete = (id, seq, text) => ({ id, seq, role: "athlete", created_at: at, turn_id: null, state: "complete",
                                     parts: [{ type: "text", text }] });
const coachMsg = (id, seq, parts, extra = {}) => ({ id, seq, role: "coach", created_at: at, turn_id: "t1",
                                                   state: "complete", parts, ...extra });
const text = (t) => ({ type: "text", text: t });
const tool = (label, status = "done") => ({ type: "tool", name: "week_review", label, status });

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

/** A touch screen: the composer's Enter is a new line there. */
function touchScreen() {
  vi.stubGlobal("matchMedia", vi.fn((query) => ({
    matches: query.includes("coarse"), addEventListener() {}, removeEventListener() {},
  })));
}
const key = (el, init) => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...init }));
function type(field, value) {
  field.value = value;
  field.dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
}

describe("the composer", () => {
  function composer(props = {}) {
    const onsend = vi.fn();
    const onstop = vi.fn();
    app = mount(Composer, { target, props: { value: "", onsend, onstop, ...props } });
    flushSync();
    return { onsend, onstop, field: target.querySelector("textarea"), button: target.querySelector("button.act") };
  }

  it("sends on Enter on a desktop, and starts a new line on Shift+Enter", () => {
    const { onsend, field } = composer();
    type(field, "How was my week?");
    expect(key(field, { shiftKey: true })).toBe(true);
    expect(onsend).not.toHaveBeenCalled();
    expect(key(field)).toBe(false);
    expect(onsend).toHaveBeenCalledOnce();
  });

  it("never sends from an input method's composition", () => {
    const { onsend, field } = composer();
    type(field, "練習");
    key(field, { isComposing: true });
    key(field, { keyCode: 229 });
    expect(onsend).not.toHaveBeenCalled();
  });

  it("keeps Enter a new line on a touch screen, where the button sends", () => {
    touchScreen();
    const { onsend, field, button } = composer();
    type(field, "Line one");
    expect(key(field)).toBe(true);
    expect(onsend).not.toHaveBeenCalled();
    expect(field.getAttribute("enterkeyhint")).toBe("enter");
    button.click();
    expect(onsend).toHaveBeenCalledOnce();
  });

  it("is never disabled: pressed with nothing written it says so and puts the cursor in the field", () => {
    const { onsend, field, button } = composer();
    expect(button.getAttribute("aria-label")).toBe("Send");
    expect(button.hasAttribute("disabled")).toBe(false);
    button.click();
    flushSync();
    expect(onsend).not.toHaveBeenCalled();
    expect(target.querySelector(".said").textContent).toBe("Write a message first.");
    expect(document.activeElement).toBe(field);
    type(field, "Now something");
    expect(target.querySelector(".said")).toBeNull();
  });

  it("becomes Stop while the coach answers, and Enter waits for the answer to end", () => {
    const { onsend, onstop, field, button } = composer({ value: "Next question", busy: true });
    expect(button.getAttribute("aria-label")).toBe("Stop");
    expect(button.classList.contains("stop")).toBe(true);
    key(field);
    expect(onsend).not.toHaveBeenCalled();
    button.click();
    expect(onstop).toHaveBeenCalledOnce();
    expect(field.value).toBe("Next question");
  });

  it("says how many characters are left near the limit, and how many too many past it", () => {
    const { field } = composer({ max: 20 });
    type(field, "a".repeat(19));
    expect(target.querySelector(".said").textContent).toBe("1 character left");
    type(field, "a".repeat(23));
    expect(target.querySelector(".said").textContent).toBe("3 characters too many");
  });
});

describe("a message", () => {
  it("sets the athlete's words in a bubble, as text", () => {
    const html = bare(markup(CoachMessage, { message: athlete("a1", 1, "Is **this** <b>bold</b>?") }));
    expect(html).toContain('class="bubble');
    expect(html).toContain("Is **this** &lt;b&gt;bold&lt;/b&gt;?");
    expect(html).toContain('datetime="2026-12-19T09:00:00Z"');
  });

  it("sets the coach's words full width, as Markdown, with Copy and its time once finished", () => {
    const html = bare(markup(CoachMessage, { message: coachMsg("c1", 2, [text("Keep it **easy**.")]) }));
    expect(html).not.toContain('class="bubble');
    expect(html).toContain("<strong>easy</strong>");
    expect(html).toContain('aria-label="Copy"');
    expect(html).not.toContain('class="caret"');
  });

  it("shows a caret and no Copy while the words arrive, and the thinking line between steps", () => {
    const streaming = markup(CoachMessage, { message: coachMsg("c1", null, [text("Keep it")], { state: "streaming" }) });
    expect(streaming).toContain('class="caret"');
    expect(streaming).not.toContain('aria-label="Copy"');
    const between = markup(CoachMessage, { message: coachMsg("c1", null, [text("Let me look."), tool("Read your week")], { state: "streaming" }),
                                           note: { turnId: "t1", text: "Looking at last week" } });
    expect(between).toContain("Looking at last week");
    const running = markup(CoachMessage, { message: coachMsg("c1", null, [tool("Reading your week", "running")], { state: "streaming" }) });
    expect(running).not.toContain("Thinking");
  });

  it("says the coach could not answer, with Retry when it is the last, and Stopped for a stopped answer", () => {
    const onretry = vi.fn();
    app = mount(CoachMessage, { target, props: { message: coachMsg("c1", 2, [tool("Reading your plan", "error")], { state: "failed" }), onretry } });
    flushSync();
    expect(target.querySelector(".ended.failed").textContent).toContain("The coach could not answer.");
    target.querySelector(".ended.failed button").click();
    expect(onretry).toHaveBeenCalledOnce();
    expect(target.querySelector('[aria-label="Copy"]')).toBeNull();
    const stopped = markup(CoachMessage, { message: coachMsg("c2", 3, [text("Half an answer")], { state: "stopped" }) });
    expect(stopped).toContain(">Stopped<");
    expect(stopped).toContain('aria-label="Copy"');
  });

  it("copies its words", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    app = mount(CoachMessage, { target, props: { message: coachMsg("c1", 2, [text("First."), tool("Read"), text("Second.")]) } });
    flushSync();
    target.querySelector("button.copy").click();
    await vi.waitFor(() => expect(target.querySelector("button.copy").getAttribute("aria-label")).toBe("Copied"));
    expect(writeText).toHaveBeenCalledWith("First.\n\nSecond.");
  });
});

describe("the tool calls", () => {
  it("draws one call as its line, settled with a tick once done", () => {
    const html = markup(ToolCalls, { tools: [tool("Read your week")] });
    expect(html).toContain("Read your week");
    expect(html).toContain("glyph done");
    expect(html).not.toContain("<button");
  });

  it("folds a run into one line that opens to each call", () => {
    app = mount(ToolCalls, { target, props: { tools: [tool("Read your week"), tool("Read your plan"), tool("Checked thresholds", "error")] } });
    flushSync();
    const head = target.querySelector("button.head");
    expect(head.textContent).toContain("Used 3 tools");
    expect(head.getAttribute("aria-expanded")).toBe("false");
    expect(target.querySelector(".calls")).toBeNull();
    head.click();
    flushSync();
    expect(head.getAttribute("aria-expanded")).toBe("true");
    expect([...target.querySelectorAll(".calls li")].map((li) => li.textContent.trim())).toEqual(
      ["Read your week", "Read your plan", "Checked thresholds, failed"]);
  });

  it("shows the running call under its light while the answer is written, and as ended once it is not", () => {
    const live = markup(ToolCalls, { tools: [tool("Read your week"), tool("Reading your plan", "running")], live: true });
    expect(live).toContain('class="shimmer');
    expect(live).toContain("Reading your plan");
    const ended = markup(ToolCalls, { tools: [tool("Reading your plan", "running")], live: false });
    expect(ended).not.toContain('class="shimmer');
    expect(ended).toContain("glyph ended");
  });
});

describe("a subagent's call", () => {
  const call = (status, more = {}) => ({ type: "tool", name: "run_subagent", label: "Research: Drift on long runs", status,
                                         brief: "Look at **five** runs.", ...more });
  const opened = (props) => {
    app = mount(ToolCalls, { target, props });
    flushSync();
    const head = target.querySelector("button.head");
    expect(head.textContent).toContain("Research: Drift on long runs");
    expect(target.querySelector(".calls")).toBeNull();
    head.click();
    flushSync();
    expect(head.getAttribute("aria-expanded")).toBe("true");
    return target.querySelector(".calls").textContent.replace(/\s+/g, " ").trim();
  };

  it("opens to what the coach asked and the report, each as Markdown", () => {
    expect(opened({ tools: [call("done", { report: "Less drift: `3 %`." })] })).toBe(
      "What the coach asked Look at five runs. Report Less drift: 3 %.");
    expect(target.querySelector(".calls strong").textContent).toBe("five");
  });

  it("opens to the question alone while it runs", () => {
    expect(opened({ tools: [call("running")], live: true })).toBe("What the coach asked Look at five runs.");
  });

  it("says so when no report came back", () => {
    expect(opened({ tools: [call("error")] })).toBe("What the coach asked Look at five runs. No report came back.");
  });
});

describe("the Coach screen", () => {
  // A message `minutes` ago: the screen folds what came before an hour's quiet.
  const ago = (message, minutes = 5) => ({ ...message, created_at: new Date(Date.now() - minutes * 60_000).toISOString() });
  class FakeSource {
    static all = [];
    constructor(url) { this.url = url; this.readyState = 0; this.listeners = {}; FakeSource.all.push(this); }
    addEventListener(name, fn) { (this.listeners[name] ??= []).push(fn); }
    close() { this.readyState = 2; }
    emit(name, data) { for (const fn of this.listeners[name] ?? []) fn({ data: JSON.stringify(data), lastEventId: "" }); }
  }
  let thread;
  beforeEach(() => {
    coach.reset();
    FakeSource.all = [];
    vi.stubGlobal("EventSource", FakeSource);
    thread = { messages: [ago(athlete("a1", 1, "Hello")), ago(coachMsg("c1", 2, [text("Hi. **Ready** when you are.")]))],
               has_more: false, turn: null };
    vi.stubGlobal("fetch", vi.fn((url, init = {}) => Promise.resolve(
      url === "/api/coach" ? json(thread)
        : url === "/api/coach/messages" && init.method === "POST"
          ? json({ message: ago(athlete("a3", 3, JSON.parse(init.body).text), 0),
                   turn: { id: "t2", status: "queued", error: null } }, 202)
          : url === "/api/coach/turns/t1/retry" ? json({ id: "t1", status: "queued", error: null }, 202)
            : json({}))));
  });
  afterEach(() => coach.reset());

  it("draws the thread as a log, its stream open, and closes the stream when it is left", async () => {
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector('[role="log"]')).not.toBeNull());
    const log = target.querySelector('[role="log"]');
    expect(log.getAttribute("aria-live")).toBe("off");
    expect(log.querySelector(".day").textContent).toBeTruthy();
    expect(log.querySelector(".bubble").textContent).toBe("Hello");
    expect(log.querySelector(".md strong").textContent).toBe("Ready");
    await vi.waitFor(() => expect(FakeSource.all).toHaveLength(1));
    expect(FakeSource.all[0].url).toBe("/api/coach/stream?last_event_id=2");
    await unmount(app);
    app = null;
    expect(FakeSource.all[0].readyState).toBe(2);
  });

  it("invites a first message in an empty thread", async () => {
    thread = { messages: [], has_more: false, turn: null };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".empty")).not.toBeNull());
    expect(target.querySelector(".empty").textContent).toBe("Ask about your training, your plan or a session.");
  });

  it("sends with Enter, draws the athlete's words at once and waits for the coach, which then streams in", async () => {
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".bubble")).not.toBeNull());
    type(target.querySelector("textarea"), "What about tomorrow?");
    key(target.querySelector("textarea"));
    flushSync();
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["Hello", "What about tomorrow?"]);
    expect(target.querySelector("textarea").value).toBe("");
    expect(target.querySelector(".thinking")).not.toBeNull();
    expect(target.querySelector("button.act").getAttribute("aria-label")).toBe("Stop");
    await vi.waitFor(() => expect(coach.thread.turn?.id).toBe("t2"));
    const [, init] = fetch.mock.calls.find(([url, i]) => url === "/api/coach/messages" && i?.method === "POST");
    expect(JSON.parse(init.body)).toEqual({ text: "What about tomorrow?" });
    const es = FakeSource.all.at(-1);
    es.emit("turn", { id: "t2", status: "running", error: null });
    es.emit("delta", { turn_id: "t2", message_id: "c4", part_index: 0, text: "Tomorrow is **easy**" });
    flushSync();
    expect(target.querySelector(".thinking")).toBeNull();
    expect([...target.querySelectorAll(".md strong")].at(-1).textContent).toBe("easy");
    es.emit("message", { message: { ...ago(coachMsg("c4", 4, [text("Tomorrow is **easy**.")]), 0), turn_id: "t2" } });
    es.emit("turn", { id: "t2", status: "done", error: null });
    flushSync();
    expect(target.querySelector("button.act").getAttribute("aria-label")).toBe("Send");
    await tick();
    expect(target.querySelector("p.sr[aria-live='polite']").textContent).toBe("Tomorrow is easy.");
  });

  it("offers Retry on the last answer that failed", async () => {
    thread = { messages: [ago(athlete("a1", 1, "Hello")), ago(coachMsg("c1", 2, [], { state: "failed" }))], has_more: false,
               turn: null };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".ended.failed button")).not.toBeNull());
    target.querySelector(".ended.failed button").click();
    await vi.waitFor(() => expect(fetch.mock.calls.some(([url]) => url === "/api/coach/turns/t1/retry")).toBe(true));
    await vi.waitFor(() => expect(target.querySelector(".ended.failed")).toBeNull());
    expect(target.querySelector(".thinking")).not.toBeNull();
  });

  it("folds the conversation before an hour's quiet under one row, and opens it again", async () => {
    thread = { messages: [ago(athlete("a1", 1, "Last week?"), 180), ago(coachMsg("c1", 2, [text("Solid.")]), 179),
                          ago(athlete("a2", 3, "And tomorrow?"), 10), ago(coachMsg("c2", 4, [text("Easy.")]), 9)],
               has_more: true, turn: null };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".earlier button")).not.toBeNull());
    const row = target.querySelector(".earlier button");
    expect(row.getAttribute("aria-expanded")).toBe("false");
    expect(row.textContent).toContain("Earlier conversation");
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["And tomorrow?"]);
    expect(target.querySelector(".older")).toBeNull(); // nothing older loads while it is folded
    row.click();
    await vi.waitFor(() => expect(target.querySelector(".earlier")).toBeNull());
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["Last week?", "And tomorrow?"]);
  });

  it("opens as a fresh start an hour after the last message, the history folded above", async () => {
    thread = { messages: [ago(athlete("a1", 1, "Hello"), 120), ago(coachMsg("c1", 2, [text("Hi.")]), 119)],
               has_more: false, turn: null };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".earlier button")).not.toBeNull());
    expect(target.querySelector(".empty")).not.toBeNull();
    expect(target.querySelector(".bubble")).toBeNull();
    type(target.querySelector("textarea"), "New week, new plan?");
    key(target.querySelector("textarea"));
    flushSync();
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["New week, new plan?"]);
    expect(target.querySelector(".earlier button")).not.toBeNull();
  });

  it("names the weekly review in a row of its own and keeps it open, with the reply to it, until it is answered", async () => {
    const review = (id, seq) => ({ id, seq, role: "review", created_at: at, turn_id: "t2", state: "complete", parts: [] });
    thread = { messages: [ago(athlete("a1", 1, "Hello"), 600), ago(coachMsg("c1", 2, [text("Hi.")]), 599),
                          ago(review("r1", 3), 240), ago(coachMsg("c2", 4, [text("The week **stands**.")], { turn_id: "t2" }), 230)],
               has_more: false, turn: { id: "t2", status: "done", error: null } };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".review")).not.toBeNull());
    expect(target.querySelector(".review").textContent).toContain("Weekly review");
    expect(target.querySelector(".earlier button")).not.toBeNull();
    expect(target.querySelector(".bubble")).toBeNull(); // the review is no words of the athlete's
    expect(target.querySelector(".md strong").textContent).toBe("stands");
    type(target.querySelector("textarea"), "Agreed");
    key(target.querySelector("textarea"));
    flushSync();
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["Agreed"]);
    expect(target.querySelector(".review")).not.toBeNull();
  });

  it("names the check of a review in the same quiet row, with the coach's answer to it under it", async () => {
    const sent = (role, id, seq, turn) => ({ id, seq, role, created_at: at, turn_id: turn, state: "complete", parts: [] });
    thread = { messages: [ago(sent("review", "r1", 1, "t1"), 240), ago(coachMsg("c1", 2, [text("The week stands.")]), 235),
                          ago(sent("check", "k1", 3, "t2"), 230),
                          ago(coachMsg("c2", 4, [text("One figure corrected.")], { turn_id: "t2" }), 225)],
               has_more: false, turn: { id: "t2", status: "done", error: null } };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelectorAll(".review").length).toBe(2));
    expect([...target.querySelectorAll(".review span:first-of-type")].map((name) => name.textContent)).toEqual(
      ["Weekly review", "Review check"]);
    expect([...target.querySelectorAll(".md")].map((answer) => answer.textContent.trim())).toEqual(
      ["The week stands.", "One figure corrected."]);
    expect(target.querySelector(".bubble")).toBeNull();
    expect(target.querySelector(".earlier button")).toBeNull(); // one conversation, still open
  });

  it("names a look between two reviews in the same quiet row, its answer folded when it has nothing to tell", async () => {
    const look = (id, seq, turn, quiet) => ({ id, seq, role: "look", created_at: at, turn_id: turn, state: "complete",
                                              parts: [], about: ["your comment", "your test"], quiet });
    thread = { messages: [ago(look("l1", 1, "t1", false), 240), ago(coachMsg("c1", 2, [text("Moved to Friday.")]), 235),
                          ago(look("l2", 3, "t2", true), 230),
                          ago(coachMsg("c2", 4, [text("The days stand.")], { turn_id: "t2" }), 225)],
               has_more: false, turn: { id: "t2", status: "done", error: null } };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".look button")).not.toBeNull());
    expect(target.querySelector(".review").textContent).toContain("Looked at your comment and your test");
    const answers = () => [...target.querySelectorAll(".md")].map((answer) => answer.textContent.trim());
    expect(answers()).toEqual(["Moved to Friday."]);
    const button = target.querySelector(".look button");
    expect(button.textContent).toContain("no change");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    button.click();
    flushSync();
    expect(answers()).toEqual(["Moved to Friday.", "The days stand."]);
    expect(button.getAttribute("aria-expanded")).toBe("true");
  });

  it("keeps an earlier conversation the athlete opened when they leave the screen and come back", async () => {
    thread = { messages: [ago(athlete("a1", 1, "Hello"), 120), ago(coachMsg("c1", 2, [text("Hi.")]), 119)],
               has_more: false, turn: null };
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".earlier button")).not.toBeNull());
    target.querySelector(".earlier button").click();
    await vi.waitFor(() => expect(target.querySelector(".bubble")).not.toBeNull());
    type(target.querySelector("textarea"), "Back again");
    key(target.querySelector("textarea"));
    flushSync();
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toEqual(["Hello", "Back again"]);
    await unmount(app);
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".bubble")).not.toBeNull());
    expect(target.querySelector(".earlier")).toBeNull();
    expect([...target.querySelectorAll(".bubble")].map((b) => b.textContent)).toContain("Hello");
  });

  it("folds an opened conversation again when the athlete comes back an hour after anything happened", async () => {
    thread = { messages: [ago(athlete("a1", 1, "Hello"), 180), ago(coachMsg("c1", 2, [text("Hi.")]), 179)],
               has_more: false, turn: null };
    coach.view.unfolded = { through: "c1", at: Date.now() - 120 * 60_000 }; // opened two hours ago
    app = mount(Coach, { target });
    await vi.waitFor(() => expect(target.querySelector(".earlier button")).not.toBeNull());
    expect(target.querySelector(".bubble")).toBeNull();
  });
});
