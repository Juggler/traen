import { describe, expect, it, test } from "vitest";
import { durationParts, fmtDuration, hhmm, hm, hms, hoursText, stepDuration, timeParts, timeText } from "./durations.js";

describe("fmtDuration (m003 UX-002)", () => {
  test("carries its unit: minutes under an hour, h:mm from an hour", () => {
    expect(fmtDuration(45)).toBe("45 min");
    expect(fmtDuration(59.6)).toBe("1:00 h");
    expect(fmtDuration(90)).toBe("1:30 h");
    expect(fmtDuration(255)).toBe("4:15 h");
    expect(durationParts(45)).toEqual({ value: "45", unit: "min" });
  });

  test("is empty for no time at all", () => {
    expect(fmtDuration(0)).toBe("");
    expect(fmtDuration(null)).toBe("");
    expect(durationParts(undefined)).toBeNull();
  });
});

describe("a duration in each of its other forms", () => {
  it("a chart's: as on its own, and a dash where there is no number", () => {
    expect(hm(45)).toBe("45 min");
    expect(hm(146)).toBe("2:26 h");
    expect(hm(0)).toBe("0 min");
    expect(hm(null)).toBe("—");
  });

  it("a chart's bare h:mm: whole minutes first, never 0:60", () => {
    expect(hhmm(45)).toBe("0:45");
    expect(hhmm(59.6)).toBe("1:00");
    expect(hhmm(119.7)).toBe("2:00");
    expect(hhmm(90.2)).toBe("1:30");
    expect(hhmm(0)).toBe("Rest");
  });

  it("a recording's clock, h:mm:ss", () => {
    expect(hms(3661)).toBe("1:01:01");
    expect(hms(125)).toBe("2:05");
    expect(hms(null)).toBe("—");
  });

  it("a step's: seconds under a minute, then minutes and seconds, never a decimal minute", () => {
    expect(stepDuration(45)).toBe("45 s");
    expect(stepDuration(0.3333 * 60)).toBe("20 s");
    expect(stepDuration(59.6)).toBe("1 min");
    expect(stepDuration(90)).toBe("1:30 min");
    expect(stepDuration(80)).toBe("1:20 min");
    expect(stepDuration(600)).toBe("10 min");
    expect(stepDuration(630)).toBe("10:30 min");
    expect(stepDuration(275 * 60)).toBe("4:35 h");
  });

  it("the most a day holds: whole hours bare, and no time at all is said", () => {
    expect([0, 45, 60, 90, 240].map(timeText)).toEqual(["0 min", "45 min", "1 h", "1:30 h", "4 h"]);
    expect(timeParts(90)).toEqual({ value: "1:30", unit: "h" });
  });

  it("the hours a week aims for", () => {
    expect(hoursText(8, 9.5)).toBe("8–9:30 h");
    expect(hoursText(8, 8)).toBe("8 h");
    expect(hoursText(null, 8)).toBe("");
  });
});

describe("one hours format", () => {
  test("whole minutes first: never 8:60", () => {
    expect(hoursText(8.999, 9.5)).toBe("9–9:30 h");
    expect(hoursText(7.999, 8)).toBe("8 h");
    expect(hoursText(7.99, 8)).toBe("7:59–8 h");
    expect(hoursText(2 + 5 / 60, 2 + 5 / 60)).toBe("2:05 h");
  });

  test("a single figure once, and nothing for no hours", () => {
    expect(hoursText(7.25, 7.25)).toBe("7:15 h");
    expect(hoursText(null, null)).toBe("");
  });
});
