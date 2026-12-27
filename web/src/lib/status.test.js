import { describe, test, expect } from "vitest";
import { completionLocked, dayStatus, effectiveStatus, mergePlanCompletions, outcomeTone, sessionState, weekCompletion } from "./status.js";

describe("effectiveStatus", () => {
  test("falls back to snapshot status when overlay has no entry", () => {
    const s = { id: "s_1", status: "missed" };
    expect(effectiveStatus(s, {})).toBe("missed");
    expect(effectiveStatus(s, undefined)).toBe("missed");
  });

  test("overlay completion wins over a snapshot 'missed' status", () => {
    const s = { id: "s_1", status: "missed" };
    expect(effectiveStatus(s, { s_1: true })).toBe("completed");
  });

  test("overlay completion wins over a snapshot 'planned' status", () => {
    const s = { id: "s_1", status: "planned" };
    expect(effectiveStatus(s, { s_1: true })).toBe("completed");
  });

  test("overlay completion wins over a snapshot 'today' status", () => {
    const s = { id: "s_1", status: "today" };
    expect(effectiveStatus(s, { s_1: true })).toBe("completed");
  });

  test("overlay false does not override a snapshot 'completed' (Garmin-matched) status", () => {
    const s = { id: "s_1", status: "completed" };
    expect(effectiveStatus(s, { s_1: false })).toBe("completed");
  });

  test("a session under way is still to do, whatever its first sets made of it, and never missed at midnight", () => {
    const s = { id: "s_1", date: "2026-06-29", status: "partial", execution: { executed: true, provenance: "manual_logged" } };
    expect(effectiveStatus(s, { s_1: "live" }, "2026-06-29")).toBe("today");
    expect(effectiveStatus(s, { s_1: "live" }, "2026-06-30")).toBe("today");
    expect(effectiveStatus({ ...s, execution: { provenance: "garmin_matched" } }, { s_1: "live" }, "2026-06-29")).toBe("partial");
  });

  test("only the matching id's overlay entry is consulted", () => {
    const s = { id: "s_1", status: "missed" };
    expect(effectiveStatus(s, { s_2: true })).toBe("missed");
  });
});

describe("effectiveStatus — live date recompute", () => {
  // The snapshot bakes status at push time; passing the viewing date recomputes
  // today/missed/planned from the session's absolute date instead of trusting it.
  test("a session dated today reads as 'today'", () => {
    const s = { id: "s_1", date: "2026-06-29", status: "planned" };
    expect(effectiveStatus(s, {}, "2026-06-29")).toBe("today");
  });

  test("a past, not-executed session reads as 'missed'", () => {
    const s = { id: "s_1", date: "2026-06-28", status: "today" };
    expect(effectiveStatus(s, {}, "2026-06-29")).toBe("missed");
  });

  test("a future session reads as 'planned'", () => {
    const s = { id: "s_1", date: "2026-06-30", status: "today" };
    expect(effectiveStatus(s, {}, "2026-06-29")).toBe("planned");
  });

  test("a Garmin-executed past session stays 'completed', not 'missed'", () => {
    const s = { id: "s_1", date: "2026-06-28", status: "completed", completed: { executed: true } };
    expect(effectiveStatus(s, {}, "2026-06-29")).toBe("completed");
  });

  test("overlay completion still wins over a recomputed date status", () => {
    const s = { id: "s_1", date: "2026-06-28", status: "today" };
    expect(effectiveStatus(s, { s_1: true }, "2026-06-29")).toBe("completed");
  });

  test("an explicit overlay false demotes a manual completion (untoggle = delete)", () => {
    const s = {
      id: "s_1", date: "2026-06-28", status: "completed",
      execution: { executed: true, provenance: "manual_logged" },
    };
    expect(effectiveStatus(s, { s_1: false }, "2026-06-29")).toBe("missed");
  });

  test("an explicit overlay false never demotes a device-recorded completion", () => {
    const s = {
      id: "s_1", date: "2026-06-28", status: "completed",
      execution: { executed: true, provenance: "garmin_matched" },
    };
    expect(effectiveStatus(s, { s_1: false }, "2026-06-29")).toBe("completed");
  });

  test("without a viewing date, falls back to the baked snapshot status", () => {
    const s = { id: "s_1", date: "2026-06-28", status: "today" };
    expect(effectiveStatus(s, {})).toBe("today");
  });
});

describe("sessionState", () => {
  test("every state has a mark and a word", () => {
    expect(sessionState({ status: "completed" })).toEqual({ mark: "done", label: "Done" });
    expect(sessionState({ status: "modified" })).toEqual({ mark: "modified", label: "Modified" });
    expect(sessionState({ status: "missed" }).label).toBe("Missed");
    expect(sessionState({ status: "today" }).label).toBe("To do");
    expect(sessionState({ status: "anything else" }).label).toBe("Planned");
  });
});

describe("completionLocked", () => {
  // Only a Garmin match locks the completion toggle — a synced activity claimed
  // the session and you can't un-happen a recorded activity. The Python side keeps
  // "garmin_matched" and "manual_logged" distinct precisely so the UI can tell
  // them apart (see traen/analytics/execution.py).
  test("a Garmin-matched session is locked (device-owned completion)", () => {
    const s = { id: "s_1", status: "completed", execution: { executed: true, provenance: "garmin_matched" } };
    expect(completionLocked(s)).toBe(true);
  });

  test("a Garmin match classified partial/modified is still locked", () => {
    expect(completionLocked({ id: "s_1", status: "partial", execution: { executed: true, provenance: "garmin_matched" } })).toBe(true);
    expect(completionLocked({ id: "s_1", status: "modified", execution: { executed: true, provenance: "garmin_matched" } })).toBe(true);
  });

  test("a manually-logged session stays unlocked so a mistaken mark can be undone", () => {
    const s = { id: "s_1", status: "completed", execution: { executed: true, provenance: "manual_logged" } };
    expect(completionLocked(s)).toBe(false);
  });

  test("a not-yet-executed session is not locked", () => {
    expect(completionLocked({ id: "s_1", status: "planned" })).toBe(false);
    expect(completionLocked({ id: "s_1", status: "today", execution: null })).toBe(false);
    expect(completionLocked({ id: "s_1", status: "missed" })).toBe(false);
  });

  test("tolerates a missing session or execution view", () => {
    expect(completionLocked(undefined)).toBe(false);
    expect(completionLocked({ id: "s_1", status: "completed" })).toBe(false);
  });
});

describe("dayStatus", () => {
  test("no sessions is a rest day", () => {
    expect(dayStatus([])).toBe("rest");
    expect(dayStatus(undefined)).toBe("rest");
  });

  test("every session completed is a done day", () => {
    expect(dayStatus([{ status: "completed" }, { status: "completed" }])).toBe("done");
  });

  test("a session done in part makes the day partial, never done", () => {
    expect(dayStatus([{ status: "partial" }])).toBe("partial");
    expect(dayStatus([{ status: "completed" }, { status: "partial" }])).toBe("partial");
    expect(dayStatus([{ status: "modified" }])).toBe("modified");
    expect(dayStatus([{ status: "completed" }, { status: "modified" }])).toBe("modified");
  });

  test("a completed session beside a missed one is a partial day, not missed", () => {
    // The bug: a completed swim + a not-done strength session used to collapse
    // the whole day to "missed", contradicting the per-session Calendar view.
    expect(dayStatus([{ status: "completed" }, { status: "missed" }])).toBe("partial");
  });

  test("all sessions missed is a missed day", () => {
    expect(dayStatus([{ status: "missed" }, { status: "missed" }])).toBe("missed");
  });

  test("a completed session beside an upcoming one is in-progress (pending), not partial", () => {
    expect(dayStatus([{ status: "completed" }, { status: "planned" }])).toBe("pending");
    expect(dayStatus([{ status: "completed" }, { status: "today" }])).toBe("pending");
  });

  test("only upcoming/planned sessions is a pending day", () => {
    expect(dayStatus([{ status: "planned" }])).toBe("pending");
    expect(dayStatus([{ status: "today" }])).toBe("pending");
  });
});

describe("weekCompletion", () => {
  test("weekCompletion counts the sessions done as planned", () => {
    const week = { sessions: [{ status: "completed" }, { status: "missed" }, { status: "partial" }, { status: "modified" }] };
    expect(weekCompletion(week)).toMatchObject({ done: 1, total: 4 });
  });
});

describe("mergePlanCompletions", () => {
  const plan = {
    today: "2026-06-26",
    weeks: [
      { iso_week: "2026-W26", sessions: [
        { id: "s_1", status: "missed" },
        { id: "s_2", status: "planned" },
      ] },
    ],
  };

  test("folds the overlay into each session status", () => {
    const out = mergePlanCompletions(plan, { s_1: true });
    expect(out.weeks[0].sessions[0].status).toBe("completed");
    expect(out.weeks[0].sessions[1].status).toBe("planned");
  });

  test("folds it into Today's sessions after today too, so one ticked ahead of its day reads done there", () => {
    // The review of D284: Coming up read `upcoming`, which kept the server's status after a tick.
    const ahead = { id: "s_sat", date: "2026-06-27", status: "planned" };
    const out = mergePlanCompletions({ ...plan, upcoming: [ahead], next_session: ahead }, { s_sat: true }, "2026-06-26");
    expect(out.upcoming[0].status).toBe("completed");
    expect(out.next_session.status).toBe("completed");
    expect(ahead.status).toBe("planned");
  });

  test("does not mutate the input plan", () => {
    mergePlanCompletions(plan, { s_1: true });
    expect(plan.weeks[0].sessions[0].status).toBe("missed");
  });

  test("returns the plan unchanged when falsy", () => {
    expect(mergePlanCompletions(null, { s_1: true })).toBeNull();
  });

  test("skipped-push: a stale snapshot is relabeled against the viewing date", () => {
    // Snapshot built Fri 2026-06-26 (today=Fri). No push since. Viewing Mon 2026-06-29:
    // the Fri session is now in the past (missed unless done), and the Mon session is today.
    const stale = {
      today: "2026-06-26",
      current_week: "2026-W26",
      weeks: [
        { iso_week: "2026-W26", sessions: [
          { id: "s_fri", date: "2026-06-26", status: "today" },
          { id: "s_mon", date: "2026-06-29", status: "planned" },
        ] },
      ],
    };
    const out = mergePlanCompletions(stale, {}, "2026-06-29");
    expect(out.today).toBe("2026-06-29");
    expect(out.weeks[0].sessions[0].status).toBe("missed"); // Fri, not done
    expect(out.weeks[0].sessions[1].status).toBe("today");  // Mon
  });

  test("the week shown stays the server's present week, never a later week the payload carries", () => {
    // Package 3: the present ISO week has no row and no sessions; a later week holds the next one.
    const plan = {
      today: "2026-12-21",
      current_week: "2026-W52",
      weeks: [
        { iso_week: "2026-W52", start_date: "2026-12-21", end_date: "2026-12-27", sessions: [] },
        { iso_week: "2027-W01", start_date: "2027-01-04", end_date: "2027-01-10", sessions: [
          { id: "s_next", date: "2027-01-04", status: "planned" },
        ] },
      ],
    };
    expect(mergePlanCompletions(plan, {}, "2026-12-21").current_week).toBe("2026-W52");
    expect(mergePlanCompletions({ ...plan, weeks: [plan.weeks[1]] }, {}, "2026-12-21").current_week).toBe("2026-W52");
  });

  test("without a viewing date, plan.today and statuses are left as baked", () => {
    const out = mergePlanCompletions(plan, { s_1: true });
    expect(out.today).toBe("2026-06-26");
    expect(out.weeks[0].sessions[1].status).toBe("planned");
  });
});

describe("outcomeTone", () => {
  test("is the one colour of a set's outcome, a rep's, a bout's and a strength set's alike", () => {
    const tones = Object.fromEntries(["on_target", "under", "over", "adjusted", "missed", "skipped", "not_reached",
                                      "pending", "extra"].map((o) => [o, outcomeTone(o)]));
    expect(tones).toEqual({
      on_target: "var(--done)", under: "var(--partial)", over: "var(--partial)", adjusted: "var(--partial)",
      missed: "var(--missed)", skipped: "var(--missed)", not_reached: "var(--pending-bar)", pending: "var(--pending-bar)",
      extra: "var(--ink-3)",
    });
  });
});
