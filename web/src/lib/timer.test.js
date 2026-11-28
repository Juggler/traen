import { describe, expect, test } from "vitest";
import { elapsedMinutes, elapsedSeconds, formatElapsed } from "./timer.js";

const running = (seconds, receivedAt) => ({
  session_id: "s_abc123",
  started_at: "2026-07-28T17:00:00+00:00",
  ended_at: null,
  running: true,
  elapsed_seconds: seconds,
  received_at: receivedAt,
});

describe("elapsedSeconds", () => {
  test("no timer reads as no clock", () => {
    expect(elapsedSeconds(null, 1000)).toBe(null);
  });

  test("a running clock adds the time the browser has watched pass", () => {
    expect(elapsedSeconds(running(120, 10_000), 40_000)).toBe(150);
  });

  test("a finished clock holds its frozen total", () => {
    const stopped = { ...running(3600, 10_000), running: false, ended_at: "2026-07-28T18:00:00+00:00" };
    expect(elapsedSeconds(stopped, 99_999_999)).toBe(3600);
  });

  test("a clock that jumps backwards never runs the count down", () => {
    expect(elapsedSeconds(running(120, 10_000), 5_000)).toBe(120);
  });
});

describe("formatElapsed", () => {
  test("under the hour", () => {
    expect(formatElapsed(0)).toBe("0:00");
    expect(formatElapsed(64)).toBe("1:04");
    expect(formatElapsed(3599)).toBe("59:59");
  });

  test("over the hour", () => {
    expect(formatElapsed(3600)).toBe("1:00:00");
    expect(formatElapsed(4024)).toBe("1:07:04");
  });

  test("nothing to show", () => {
    expect(formatElapsed(null)).toBe("—");
  });
});

describe("elapsedMinutes", () => {
  test("rounds to the nearest minute", () => {
    expect(elapsedMinutes(150)).toBe(3);
    expect(elapsedMinutes(3480)).toBe(58);
  });

  test("clamps into the range the save accepts", () => {
    expect(elapsedMinutes(5)).toBe(1); // a session that just started is 1 min, not 0
    expect(elapsedMinutes(60 * 60 * 20)).toBe(600); // left running overnight
  });

  test("nothing to propose", () => {
    expect(elapsedMinutes(null)).toBe(null);
  });
});
