import { describe, expect, test } from "vitest";
import { markup } from "../testing.js";
import TrainingWeekStrip from "./TrainingWeekStrip.svelte";

// The week strip draws what the rows under it say (m003 TASK-012, UX-009, UX-011): a day done in
// part is partial, a day with only an unplanned activity was trained, a day with only a standing
// commitment is expected; only an empty day is rest. Today's carries each day's time and a legend
// with the unit; Week's compact one is the shape alone, its rows carrying the times.
const week = {
  start_date: "2026-09-21",
  sessions: [
    { id: "a", date: "2026-09-21", duration_min: 45, status: "completed" },
    { id: "b", date: "2026-09-24", duration_min: 75, status: "partial", key: true },
  ],
  unplanned: [{ date: "2026-09-25", duration_min: 50 }],
  commitments: [{ date: "2026-09-23", duration_min: 50, count: 2 }],
};
/** The markup as elements to query. */
const parsed = (html) => Object.assign(document.createElement("div"), { innerHTML: html });
const spoken = (body) => [...body.matchAll(/<span class="sr[^"]*">([^<]*)<\/span>/g)].map((m) => m[1]);

describe("TrainingWeekStrip", () => {
  test("each day says what its rows hold", () => {
    const days = spoken(markup(TrainingWeekStrip, { week, today: "2026-10-05", compact: true }));
    expect(days[0]).toBe("Monday, 45 min, done");
    expect(days[1]).toBe("Tuesday, rest");
    expect(days[2]).toBe("Wednesday, 50 min, expected, a standing commitment");
    expect(days[3]).toBe("Thursday, 1:15 h, partly done, key session");
    expect(days[4]).toBe("Friday, 50 min, done, an unplanned activity");
  });

  // On Week the rows under the strip say Key and each state in words, and the figures above say the
  // unit, so the strip keeps each day's time (DESIGN.md: the minutes beside the marks) and drops its
  // legend and its key dots, a second look for Key (the design critic of 2026-12-03).
  test("compact keeps each day's time and mark, with no legend and no key dots", () => {
    const body = markup(TrainingWeekStrip, { week, today: "2026-10-05", compact: true });
    expect(spoken(body)[3]).toBe("Thursday, 1:15 h, partly done, key session");
    expect(body).toContain("1:15");
    expect(body).toContain("Rest");
    expect(body).not.toContain("h:mm per day");
    expect(body).not.toContain('class="legend');
    expect(body).not.toContain('class="kdot');
    const thursday = parsed(body).querySelectorAll(".time")[3];
    expect([thursday.classList.contains("partial"), thursday.firstElementChild.matches("svg.st.half")]).toEqual([true, true]);
  });

  // Today's full legend counts the key sessions at the key dot, the week's one key count (the UI review
  // of 2026-12-02), and says it once more for a screen reader, since the legend is drawn for the eye.
  test("the key dot counts the key sessions on Today", () => {
    const render_ = (w = week) => markup(TrainingWeekStrip, { week: w, today: "2026-10-05" });
    const legend = (body) => body.match(/<p class="legend[^"]*"[^>]*>(.*?)<\/p>/s)[1];
    expect(legend(render_())).toMatch(/<\/span>1 key session<\/span>/);
    expect(render_()).toContain('<p class="sr">1 key session this week</p>');
    // The figures above the strip say the unit, so the legend says only what its colours and dot mean.
    expect(render_()).not.toContain("h:mm per day");
    const two = { ...week, sessions: [...week.sessions, { id: "c", date: "2026-09-26", duration_min: 30, status: "planned", key: true }] };
    expect(legend(render_(two))).toMatch(/<\/span>2 key sessions<\/span>/);
  });

  // The legend counts sessions, so a day of two key sessions draws two dots: four dots under "5 key
  // sessions" read as a miscount (the design critic of 2026-12-02).
  test("draws a dot for each key session, so the dots add up to the legend's count", () => {
    const thursday = week.sessions.find((x) => x.key);
    const two = { ...week, sessions: [...week.sessions, { ...thursday, id: "k2", duration_min: 20 }] };
    const body = markup(TrainingWeekStrip, { week: two, today: "2026-10-05" });
    // One day's dots, two of them; the legend draws the third.
    expect(body.match(/class="kdots[ "]/g)).toHaveLength(1);
    expect(body.match(/class="kdot[ "]/g)).toHaveLength(3);
    expect(spoken(body)[3]).toContain("2 key sessions");
    expect(body).toMatch(/<\/span>2 key sessions<\/span>/);
  });
});

describe("today's bar, part done and part to do (the UI review of 2026-12-02)", () => {
  const day = "2026-09-23";
  const split = {
    start_date: "2026-09-21",
    sessions: [
      { id: "a", date: day, duration_min: 30, actual_duration_min: 28, status: "completed" },
      { id: "b", date: day, duration_min: 45, status: "today" },
    ],
    unplanned: [],
    commitments: [],
  };
  const body = (w = split) => markup(TrainingWeekStrip, { week: w, today: day });

  test("fills the done part from the foot and draws the rest to do", () => {
    const html = body();
    // 28 of the day's 73 minutes are done: 38 % of the bar from its foot, the rest to do above it.
    const bar = parsed(html).querySelector(".bar.split");
    expect(bar.style.height).toBe("100%");
    expect([...bar.children].map((part) => [part.className.split(" ").slice(0, 2).join(" "), part.style.height]))
      .toEqual([["part pending", ""], ["part done", "38%"]]);
    expect(html).toMatch(/<span class="lgdot done[^"]*"><\/span>Done<\/span>/);
    expect(html).toMatch(/<span class="lgdot pending[^"]*"><\/span>To do<\/span>/);
  });

  test("says both times to a screen reader", () => {
    expect(spoken(body())[2]).toBe("Wednesday, today, 1:13 h, 28 min done, 45 min to do");
  });

  test("a day all to do, or all done, draws one bar", () => {
    const todo = { ...split, sessions: split.sessions.map((s) => ({ ...s, status: "today" })) };
    expect(body(todo)).not.toContain("split");
    const done = { ...split, sessions: split.sessions.map((s) => ({ ...s, status: "completed" })) };
    expect(body(done)).not.toContain("split");
  });
});
