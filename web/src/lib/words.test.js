import { describe, expect, test } from "vitest";
import { athleteNotes, count, displayTitle, roleLabel } from "./words.js";

describe("displayTitle", () => {
  test("strips plan codenames and AM/PM halves", () => {
    expect(displayTitle("D03 AM — Rotation & Connection")).toBe("Rotation & Connection");
    expect(displayTitle("D13 PM — Farewell Run")).toBe("Farewell Run");
    expect(displayTitle("D01 — Baseline & Long-Axis")).toBe("Baseline & Long-Axis");
  });

  test("strips redundant duration suffixes", () => {
    expect(displayTitle("Daily foot/calf + nerve rehab (~10 min)")).toBe("Daily foot/calf + nerve rehab");
    expect(displayTitle("Nightly shoulder mobility (10 min)")).toBe("Nightly shoulder mobility");
  });

  test("leaves real titles alone", () => {
    expect(displayTitle("Threshold · 3 × 12 min")).toBe("Threshold · 3 × 12 min");
    expect(displayTitle("5 km time trial")).toBe("5 km time trial");
    expect(displayTitle("70.3 race simulation")).toBe("70.3 race simulation");
    expect(displayTitle("Club swim — easy/steady")).toBe("Club swim — easy/steady");
  });

  test("never returns empty for a codename-only title", () => {
    expect(displayTitle("D03 AM — ")).toBe("D03 AM — ");
    expect(displayTitle("")).toBe("");
  });
});

describe("athleteNotes", () => {
  test("strips trailing internal file references", () => {
    expect(athleteNotes("Swim easy, focus rotation. Full detail: camp/D03-AM-Swim.md")).toBe(
      "Swim easy, focus rotation."
    );
    expect(athleteNotes("Long ride, steady. Full detail: plans/w27-ride.md.")).toBe("Long ride, steady.");
  });

  test("leaves normal prose alone", () => {
    expect(athleteNotes("Keep the cadence at 88–92 and fuel every 20 min.")).toBe(
      "Keep the cadence at 88–92 and fuel every 20 min."
    );
  });
});

describe("count", () => {
  test("agrees with its number", () => {
    expect(count(1, "session")).toBe("1 session");
    expect(count(3, "session")).toBe("3 sessions");
    expect(count(2, "new activity", "new activities")).toBe("2 new activities");
  });
});

describe("roleLabel", () => {
  test("names a week's role, and says when it has none", () => {
    expect(roleLabel("off")).toBe("Off week");
    expect(roleLabel(null)).toBe("No role");
  });
});
