import { describe, expect, test } from "vitest";
import { render } from "svelte/server";
import TrainingWeekStrip from "./TrainingWeekStrip.svelte";

// The week strip draws what the rows under it say (m003 TASK-012, UX-009, UX-011): a day done in
// part is partial, a day with only an unplanned activity was trained, a day with only a standing
// commitment is expected; only an empty day is rest. Compact or not, it carries its values and a
// legend with the unit.
const week = {
  start_date: "2026-09-21",
  sessions: [
    { id: "a", date: "2026-09-21", duration_min: 45, status: "completed" },
    { id: "b", date: "2026-09-24", duration_min: 75, status: "partial", key: true },
  ],
  unplanned: [{ date: "2026-09-25", duration_min: 50 }],
  commitments: [{ date: "2026-09-23", duration_min: 50, count: 2 }],
};
const spoken = (body) => [...body.matchAll(/<span class="sr[^"]*">([^<]*)<\/span>/g)].map((m) => m[1]);

describe("TrainingWeekStrip", () => {
  test("each day says what its rows hold", () => {
    const days = spoken(render(TrainingWeekStrip, { props: { week, today: "2026-10-05", compact: true } }).body);
    expect(days[0]).toBe("Monday, 45 min, done");
    expect(days[1]).toBe("Tuesday, rest");
    expect(days[2]).toBe("Wednesday, 50 min, expected, a standing commitment");
    expect(days[3]).toBe("Thursday, 1:15 h, partly done, key session");
    expect(days[4]).toBe("Friday, 50 min, done, an unplanned activity");
  });

  test("compact keeps each day's value and a legend with the unit and the marks", () => {
    const { body } = render(TrainingWeekStrip, { props: { week, today: "2026-10-05", compact: true } });
    expect(body).toContain("1:15");
    expect(body).toContain("Rest");
    expect(body).toContain("Time per day, h:mm");
    expect(body).toContain("Standing, expected");
  });

  // Week's legend stays one line (UX-009's fit), so its key dot is named as the rows' tag names it;
  // Today's full legend keeps the longer words.
  test("the key dot is Key on Week and Key session on Today", () => {
    const legend = (compact) => render(TrainingWeekStrip, { props: { week, today: "2026-10-05", compact } }).body
      .match(/<p class="legend[^"]*"[^>]*>(.*)<\/p>/s)[1];
    expect(legend(true)).toMatch(/<\/span>Key<\/span>/);
    expect(legend(false)).toMatch(/<\/span>Key session<\/span>/);
  });
});
