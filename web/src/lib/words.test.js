import { describe, expect, test } from "vitest";
import { asLine, athleteNotes, count, displayTitle, noneOf, roleLabel, rowTitle, unbroken, withoutIds } from "./words.js";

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

describe("noneOf", () => {
  test("says what can't be done, however many sports that is", () => {
    expect([["swim"], ["swim", "bike"], ["swim", "bike", "run"], ["strength", "other"]].map(noneOf)).toEqual([
      "No swimming", "No swimming or cycling", "No swimming, cycling or running", "No strength work or other training"]);
  });
});

describe("unbroken", () => {
  test("keeps a number with what it counts, and lets the rest break", () => {
    expect(unbroken("4 reps at the start")).toBe("4\u00a0reps at the start");
    expect(unbroken(", was 268 W on 12 Nov")).toBe(", was 268\u00a0W on 12\u00a0Nov");
    expect(unbroken("no figure yet")).toBe("no figure yet");
    expect(unbroken(null)).toBe("");
  });
});

describe("roleLabel", () => {
  test("names a week's role, and says when it has none", () => {
    expect(roleLabel("off")).toBe("Off week");
    expect(roleLabel(null)).toBe("No role");
  });
});

describe("withoutIds", () => {
  test("drops the store's ids Claude cites, and keeps the words around them", () => {
    expect(withoutIds("R37 (i_3660alfntw4v) runs Wednesday's run")).toBe("R37 runs Wednesday's run");
    expect(withoutIds("The athlete's correction (fact i_2zto0qwn524): the foot")).toBe("The athlete's correction: the foot");
    expect(withoutIds("small nuisance (facts i_g23957m978w1, i_fop45y9ygh6q). Before")).toBe("small nuisance. Before");
  });
  // The Calendar's week read "(R19)" and "fact i_…" aloud (the phone review of 2026-12-27).
  test("drops a rule's number and an episode's id too, and an id outside brackets", () => {
    expect(withoutIds("Hold the hours (R19). Ease the calf (episode i_a1b2)")).toBe("Hold the hours. Ease the calf");
    expect(withoutIds("One step up (rule R7; facts i_g2 and i_fo).")).toBe("One step up.");
    expect(withoutIds("As fact i_g2 says, no hills")).toBe("As fact says, no hills");
  });
  test("leaves text without ids, and brackets that hold words, alone", () => {
    expect(withoutIds("2 × 20 min (sweet spot)")).toBe("2 × 20 min (sweet spot)");
    expect(withoutIds("Easy (Z2), then rest (R19 allows it)")).toBe("Easy (Z2), then rest (R19 allows it)");
    expect(withoutIds(null)).toBe("");
  });
  test("is part of a line as the screens shape it", () => {
    expect(asLine("hold the foot (fact i_abc123)")).toBe("Hold the foot.");
  });
});

describe("rowTitle", () => {
  const title = (sport, t) => rowTitle({ sport, title: t });
  test("parts a strength session's name from the exercises it names", () => {
    expect(title("strength", "Strength A - squat, bench and pull-ups (28 min)"))
      .toEqual({ name: "Strength A", holds: "Squat, bench and pull-ups" });
    expect(title("strength", "Strength B: deadlift")).toEqual({ name: "Strength B", holds: "Deadlift" });
  });
  test("keeps a title that names none, or of another sport, whole", () => {
    expect(title("strength", "Warm-up and mobility")).toEqual({ name: "Warm-up and mobility", holds: null });
    expect(title("run", "Long run - flat course")).toEqual({ name: "Long run - flat course", holds: null });
  });
});
