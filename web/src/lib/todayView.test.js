import { describe, expect, test } from "vitest";
import { COMING_UP, comingUp } from "./todayView.js";

// Invented payloads in TodayPlan's shape (traen/schemas/dashboard.py): the present week and the next session.
const s = (id, date, extra = {}) => ({ id, date, sport: "run", title: id, status: "planned", duration_min: 45, ...extra });
const plan = (sessions, extra = {}) => ({
  today: "2026-11-18", current_week: "2026-W47",
  weeks: [{ iso_week: "2026-W47", start_date: "2026-11-16", end_date: "2026-11-22", sessions }],
  next_session: null, ...extra,
});
const ids = (list) => list.map((x) => x.id);

describe("coming up", () => {
  test("is the week's sessions after today, in date order, never today's or before", () => {
    const week = [s("mon", "2026-11-16", { status: "completed" }), s("sat", "2026-11-21"), s("wed", "2026-11-18", { status: "today" }),
                  s("thu", "2026-11-19"), s("sun", "2026-11-22")];
    expect(ids(comingUp(plan(week)))).toEqual(["thu", "sat", "sun"]);
  });

  test("keeps the plan's order within a day", () => {
    expect(ids(comingUp(plan([s("b", "2026-11-20"), s("a", "2026-11-19"), s("c", "2026-11-20")])))).toEqual(["a", "b", "c"]);
  });

  test("adds the plan's next session when it falls in a later week, once", () => {
    const next = s("nextweek", "2026-11-23");
    expect(ids(comingUp(plan([s("sun", "2026-11-22")], { next_session: next })))).toEqual(["sun", "nextweek"]);
    // On the week's last day the next session is all the payload holds after today.
    expect(ids(comingUp(plan([], { today: "2026-11-22", next_session: next })))).toEqual(["nextweek"]);
    // The next session is the week's own when the week has one after today: not listed twice.
    const thu = s("thu", "2026-11-19");
    expect(ids(comingUp(plan([thu], { next_session: thu })))).toEqual(["thu"]);
  });

  test("holds the short daily work too, and leaves out a session already recorded ahead of its day", () => {
    const week = [s("mobility", "2026-11-19", { duration_min: 10 }), s("early", "2026-11-20", { status: "completed" }),
                  s("long", "2026-11-21")];
    expect(ids(comingUp(plan(week)))).toEqual(["mobility", "long"]);
  });

  test("lists at most five, the nearest", () => {
    const week = ["19", "19", "20", "20", "21", "21", "22"].map((d, i) => s(`s${i}`, `2026-11-${d}`));
    expect(COMING_UP).toBe(5);
    expect(ids(comingUp(plan(week)))).toEqual(["s0", "s1", "s2", "s3", "s4"]);
  });

  test("is empty without a plan, or with nothing after today", () => {
    expect(comingUp(null)).toEqual([]);
    expect(comingUp({ today: "2026-11-18", weeks: [] })).toEqual([]);
    expect(comingUp(plan([s("tue", "2026-11-17", { status: "missed" })]))).toEqual([]);
  });

  test("reads only the present week, as Today shows it", () => {
    const p = plan([s("thu", "2026-11-19")]);
    p.weeks.push({ iso_week: "2026-W48", sessions: [s("later", "2026-11-24")] });
    expect(ids(comingUp(p))).toEqual(["thu"]);
  });
});
