import { describe, expect, it, test } from "vitest";
import {
  addDays, fmtDate, fullDate, isoWeekLabel, isoWeekNumber, localToday, mondayForWeek, mondayOf, shortDate, spanLabel,
  updatedStamp, weekLabel,
} from "./dates.js";

describe("updatedStamp", () => {
  test("same day: time only", () => {
    const now = new Date(2026, 6, 3, 9, 30);
    expect(updatedStamp("2026-07-03T07:07:15", now)).toBe("Updated 07:07");
  });

  test("older snapshot: day + time", () => {
    const now = new Date(2026, 6, 3, 9, 30);
    expect(updatedStamp("2026-07-01T16:24:19", now)).toBe("Updated Wed 1 Jul, 16:24");
  });

  test("garbage in, empty out", () => {
    expect(updatedStamp(null)).toBe("");
    expect(updatedStamp("not-a-date")).toBe("");
  });
});

describe("localToday", () => {
  test("returns a YYYY-MM-DD string", () => {
    expect(localToday()).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  test("uses local date components (zero-padded), not a UTC instant", () => {
    // A fixed local clock: 2026-03-09 00:30 local. toISOString() would report the
    // previous UTC day in positive-offset zones — localToday must report the 9th.
    const d = new Date(2026, 2, 9, 0, 30, 0);
    expect(localToday(d)).toBe("2026-03-09");
  });
});

describe("a day and a week as the screens label them", () => {
  it("labels days and weeks", () => {
    expect(fmtDate("2026-10-10")).toBe("Sat 10 Oct");
    expect(fmtDate("2026-10-10T23:30:00+02:00")).toBe("Sat 10 Oct");
    expect(fmtDate("2026-10-10", { year: true })).toBe("Sat 10 Oct 2026");
    expect(shortDate("2026-10-10")).toBe("10 Oct");
    expect(fullDate("2023-05-09")).toBe("9 May 2023");
    expect(weekLabel("2026-W41")).toBe("W41");
  });
});

describe("days and ISO weeks", () => {
  it("adds days across a month, a year and a leap day", () => {
    expect(addDays("2026-09-29", 3)).toBe("2026-10-02");
    expect(addDays("2026-12-28", 7)).toBe("2027-01-04");
    expect(addDays("2028-02-28", 1)).toBe("2028-02-29");
    expect(addDays("2026-03-30", -1)).toBe("2026-03-29");
  });

  it("starts a week on its Monday", () => {
    expect(mondayOf("2026-10-04")).toBe("2026-09-28"); // a Sunday
    expect(mondayOf("2026-10-05")).toBe("2026-10-05"); // a Monday
    expect(mondayOf("2027-01-01")).toBe("2026-12-28"); // across the year
  });

  it("names ISO weeks as the server does, week 53 and New Year included", () => {
    expect(isoWeekNumber("2026-09-28")).toBe(40);
    const weekOf = (iso) => isoWeekLabel(mondayOf(iso));
    expect(weekOf("2026-09-28")).toBe("2026-W40");
    expect(weekOf("2026-12-28")).toBe("2026-W53");
    expect(weekOf("2027-01-03")).toBe("2026-W53");
    expect(weekOf("2027-01-04")).toBe("2027-W01");
    expect(weekOf("2025-12-29")).toBe("2026-W01");
    expect(weekOf("2021-01-03")).toBe("2020-W53");
    expect(mondayForWeek("2026-W53")).toBe("2026-12-28");
  });
});

describe("spanLabel", () => {
  test("a span of this year names no year", () => {
    expect(spanLabel("2026-12-08", "2026-12-11", "2026-12-20")).toBe("8–11 Dec");
    expect(spanLabel("2026-11-28", "2026-12-02", "2026-12-20")).toBe("28 Nov – 2 Dec");
    expect(spanLabel("2026-12-08", "2026-12-08", "2026-12-20")).toBe("8 Dec");
  });

  test("a span of another year names it, as the server's day_span does", () => {
    expect(spanLabel("2025-03-08", "2025-03-11", "2026-12-20")).toBe("8–11 Mar 2025");
    expect(spanLabel("2025-11-28", "2025-12-02", "2026-12-20")).toBe("28 Nov – 2 Dec 2025");
    expect(spanLabel("2025-03-08", "2025-03-08", "2026-12-20")).toBe("8 Mar 2025");
  });

  test("a span over the turn of a year names its first year, and its last where it is not today's", () => {
    expect(spanLabel("2025-12-30", "2026-01-02", "2026-12-20")).toBe("30 Dec 2025 – 2 Jan");
    expect(spanLabel("2024-12-30", "2025-01-02", "2026-12-20")).toBe("30 Dec 2024 – 2 Jan 2025");
  });

  test("without today it names no year: the list names it", () => {
    expect(spanLabel("2025-03-08", "2025-03-11")).toBe("8–11 Mar");
    expect(spanLabel("2025-12-30", "2026-01-02")).toBe("30 Dec – 2 Jan");
  });
});
