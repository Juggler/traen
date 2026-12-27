import { describe, expect, test } from "vitest";
import { CHARTS_FROM, COMING_UP, TODAY_LAYOUTS, afterToday, comingUp, dayCount, todayLayout } from "./todayView.js";
import { TODAY_QUERIES, todayColumns } from "./desk.js";

// Invented payloads in TodayPlan's shape (traen/schemas/dashboard.py): the present week and the sessions after
// today, which the server puts in date order.
const s = (id, date, extra = {}) => ({ id, date, sport: "run", title: id, status: "planned", duration_min: 45, ...extra });
const plan = (upcoming, extra = {}) => ({
  today: "2026-11-18", current_week: "2026-W47",
  weeks: [{ iso_week: "2026-W47", start_date: "2026-11-16", end_date: "2026-11-22", sessions: [] }],
  next_session: upcoming[0] ?? null, upcoming, ...extra,
});
const ids = (list) => list.map((x) => x.id);

describe("the day's count", () => {
  const today = (status, extra = {}) => s("x", "2026-11-18", { status, ...extra });
  const daily = (status) => today(status, { duration_min: 6 });

  // "4 of 4 done" stood over three cards, the fourth a daily task further down (the phone review of 2026-12-27).
  test("counts the cards under it, never the daily work, which it names once the cards are done", () => {
    const cards = [today("completed"), today("completed"), today("completed")];
    expect(dayCount(cards, [daily("completed")])).toBe("3 of 3 done");
    expect(dayCount(cards, [daily("today")])).toBe("3 of 3 done · daily work left");
    expect(dayCount([...cards, today("today")], [daily("today")])).toBe("3 of 4 done · 45 min left");
  });

  test("over a single card, says only that the daily work is left", () => {
    expect(dayCount([today("today")], [daily("today")])).toBe("");
    expect(dayCount([today("completed")], [daily("today")])).toBe("Daily work left");
    expect(dayCount([today("completed")])).toBe("");
  });
});

describe("after today", () => {
  const done = s("a", "2026-11-18", { status: "completed" });
  test("is the next session, once every session of the day is done", () => {
    const after = plan([s("thu", "2026-11-19"), s("fri", "2026-11-20")]);
    expect(afterToday(after, [done, s("b", "2026-11-18", { status: "partial" })]))
      .toEqual({ title: "Tomorrow", sessions: [after.upcoming[0]] });
    expect(afterToday(plan([s("fri", "2026-11-20")]), [done]).title).toBe("Next");
  });
  test("is nothing while a session is left, on a day without one, or with nothing planned after it", () => {
    const after = plan([s("thu", "2026-11-19")]);
    expect(afterToday(after, [done, s("b", "2026-11-18", { status: "today" })])).toBe(null);
    expect(afterToday(after, [])).toBe(null);
    expect(afterToday(plan([]), [done])).toBe(null);
  });
});

describe("coming up", () => {
  test("is the payload's sessions after today, on into the next week, in its order", () => {
    const after = [s("thu", "2026-11-19"), s("sat", "2026-11-21"), s("sun", "2026-11-22"), s("mon", "2026-11-23")];
    expect(ids(comingUp(plan(after)))).toEqual(["thu", "sat", "sun", "mon"]);
    // On the week's last day the next week is what comes up.
    expect(ids(comingUp(plan([s("mon", "2026-11-23"), s("tue", "2026-11-24")], { today: "2026-11-22" })))).toEqual(["mon", "tue"]);
  });

  test("never lists today's or an earlier session, should a stored page lag a day", () => {
    expect(ids(comingUp(plan([s("wed", "2026-11-18"), s("thu", "2026-11-19")])))).toEqual(["thu"]);
  });

  test("holds the short daily work too, and leaves out a session already recorded ahead of its day or missed", () => {
    const after = [s("mobility", "2026-11-19", { duration_min: 10 }), s("early", "2026-11-20", { status: "completed" }),
                   s("gone", "2026-11-20", { status: "missed" }), s("long", "2026-11-21")];
    expect(ids(comingUp(plan(after)))).toEqual(["mobility", "long"]);
  });

  test("lists at most five, the nearest", () => {
    const after = ["19", "19", "20", "20", "21", "21", "22"].map((d, i) => s(`s${i}`, `2026-11-${d}`));
    expect(COMING_UP).toBe(5);
    expect(ids(comingUp(plan(after)))).toEqual(["s0", "s1", "s2", "s3", "s4"]);
  });

  test("is empty without a plan, or with nothing after today", () => {
    expect(comingUp(null)).toEqual([]);
    expect(comingUp({ today: "2026-11-18", weeks: [] })).toEqual([]);
    expect(comingUp(plan([]))).toEqual([]);
  });
});

describe("Today's columns by the window's width", () => {
  test("two from 1280 px, then one more at 1600, 2080, 2560 and 3040, each at least about 410 px beside the navigation", () => {
    const px = (q) => Number(q.match(/(\d+)px/)[1]);
    const at = (width) => todayColumns((q) => width >= px(q));
    expect([1000, 1280, 1599, 1600, 2080, 2560, 3039, 3040, 3440, 5120].map(at)).toEqual([1, 2, 2, 3, 4, 5, 5, 6, 6, 6]);
    // The content beside the 232 px navigation, its 26 px padding each side and a scrollbar's gutter each side.
    TODAY_QUERIES.forEach((query, i) => {
      const n = i + 2;
      const content = px(query) - 232 - 52 - 34;
      expect((content - (n - 1) * 24) / n).toBeGreaterThan(405);
    });
  });

  test("each step keeps every card of the step before it, and the day leads with its check-ins", () => {
    // The phone's one next session is the desktop's Coming up.
    const cards = (n) => TODAY_LAYOUTS[n].flat().map((key) => (key === "next" ? "ahead" : key));
    for (const n of [2, 3, 4, 5, 6]) {
      expect(cards(n)).toEqual(expect.arrayContaining(cards(n - 1)));
      expect(TODAY_LAYOUTS[n][0].slice(0, 2)).toEqual(["day", "checkins"]);
      expect(TODAY_LAYOUTS[n]).toHaveLength(n);
    }
    expect(TODAY_LAYOUTS[todayColumns(() => true)]).toBeDefined();
  });

  test("Stats' cards start at CHARTS_FROM columns, the snapshot's read with them", () => {
    const charts = (n) => TODAY_LAYOUTS[n].flat().filter((key) => key.includes("."));
    for (let n = 1; n < CHARTS_FROM; n += 1) expect(charts(n)).toEqual([]);
    expect(charts(CHARTS_FROM).length).toBeGreaterThan(0);
    // Overnight says the HRV, so no step repeats it as a chart.
    expect(TODAY_LAYOUTS[6].flat()).not.toContain("well.hrv");
  });

  test("a card with nothing to show is left out, and a column left empty is not drawn", () => {
    expect(todayLayout(3, (k) => !["ahead", "season"].includes(k)))
      .toEqual([["day", "checkins", "daily", "overnight"], ["week", "recent"]]);
    expect(todayLayout(9, () => true)).toEqual(TODAY_LAYOUTS[1]);
  });
});
