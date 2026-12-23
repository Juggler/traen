import { describe, expect, test, vi } from "vitest";
import {
  createReportSaveQueue,
  emptyReportDraft,
  fuellingOffered,
  fuellingPlanLabel,
  hardestPartLine,
  hardestPartOffered,
  hydrateReportDraft,
  reportIsEditable,
  reportLoadState,
  reportPayload,
  shouldHydrate,
} from "./sessionReport.js";

const drafted = (fields) => Object.assign(emptyReportDraft(), fields);

// Every test in this file corresponds to a defect that shipped and that the REST
// suite could not see, because the REST suite starts from a body the card never
// managed to build.

describe("the JSON body", () => {
  test("sends exactly the three subjective fields when fuelling is not offered", () => {
    const body = reportPayload(drafted({ session_rpe: "7", feel: "4", notes: "legs ok" }));
    expect(body).toEqual({ session_rpe: 7, feel: 4, notes: "legs ok" });
    // Not merely absent-valued — the KEYS must be absent. The server's patch is
    // tri-state, so a null here would clear fuelling the athlete recorded on a
    // longer earlier version of the same session.
    expect(Object.keys(body)).toEqual(["session_rpe", "feel", "notes"]);
  });

  test("sends the fuelling half only when the card offered it", () => {
    const draft = drafted({ session_rpe: "6", carbs_g: "60", fluid_ml: "750", gi_severity: "2" });
    expect(reportPayload(draft, { fuellingOffered: true })).toEqual({
      session_rpe: 6, feel: null, notes: null,
      carbs_g: 60, fluid_ml: 750, sodium_mg: null, gi_severity: 2, gi_note: null,
    });
    expect(reportPayload(draft)).not.toHaveProperty("carbs_g");
  });

  test("sends the hardest part only once it is answered here, a no and a zero as answers", () => {
    const draft = drafted({ effort_label: "hard", fresh: false, minutes_in_reserve: 0 });
    expect(reportPayload(draft, { hardestEdited: true })).toEqual({
      session_rpe: null, feel: null, notes: null, effort_label: "hard", fresh: false, minutes_in_reserve: 0,
    });
    expect(reportPayload(drafted({}), { hardestEdited: true })).toMatchObject({ effort_label: null, fresh: null });
    expect(reportPayload(draft)).not.toHaveProperty("effort_label");
    expect(["run", "bike", "swim", "strength", "other"].filter(hardestPartOffered)).toEqual(["run", "bike"]);
  });

  test("a cleared field is an explicit null, and zero survives as zero", () => {
    const body = reportPayload(
      drafted({ session_rpe: "", notes: "", carbs_g: "0", gi_severity: "0" }),
      { fuellingOffered: true },
    );
    expect(body.session_rpe).toBeNull();   // the athlete cleared it — the server must act
    expect(body.notes).toBeNull();
    expect(body.carbs_g).toBe(0);          // "I took nothing" is the most informative record there is
    expect(body.gi_severity).toBe(0);
  });
});

describe("the fuelling trigger (gap 9 §2.7's two arms, second arm live since gap 12)", () => {
  test("duration arm: at and past the boundary, not below", () => {
    expect(fuellingOffered(60)).toBe(true);
    expect(fuellingOffered(59)).toBe(false);
    expect(fuellingOffered(null)).toBe(false);
  });

  test("prescription arm: a short session with a declared plan offers the block", () => {
    expect(fuellingOffered(45, { carbs_g_per_h: { min: 40, max: 40 } })).toBe(true);
    expect(fuellingOffered(45, null)).toBe(false);
    expect(fuellingOffered(45, undefined)).toBe(false);
  });
});

describe("the prescribed-plan label", () => {
  test("point, range, and one-open-side render distinctly", () => {
    expect(
      fuellingPlanLabel({
        carbs_g_per_h: { min: 60, max: 60 },
        fluid_ml_per_h: { min: 500, max: 750 },
        sodium_mg_per_h: { min: 300, max: null },
      }),
    ).toBe("60 g/h · 500-750 ml/h · sodium ≥300 mg/h");
    expect(fuellingPlanLabel(null)).toBe("");
    expect(fuellingPlanLabel({ fluid_ml_per_h: { min: null, max: 600 } })).toBe("≤600 ml/h");
  });
});

describe("the load state", () => {
  // The `?? null` bug: an unfetched record and a confirmed-absent one are opposite
  // instructions to the hydrator, and collapsing them erased real records.
  test("distinguishes not-yet-fetched from fetched-and-absent", () => {
    expect(reportLoadState(undefined)).toBe("loading");
    expect(reportLoadState(null)).toBe("empty");
    expect(reportLoadState({ session_rpe: 7 })).toBe("loaded");
  });

  test("a failed load is terminal, not a slower loading", () => {
    // It stayed "loading" forever: nothing re-requests on its own, so the card
    // sat disabled and the athlete could not record the session at all.
    expect(reportLoadState(undefined, "500 Server Error")).toBe("error");
    expect(reportIsEditable("error")).toBe(false);
    expect(reportIsEditable("loading")).toBe(false);
    expect(reportIsEditable("empty")).toBe(true);
    expect(reportIsEditable("loaded")).toBe(true);
  });

  test("a stale error does not override a record that has since arrived", () => {
    // Retry sets the record and leaves the old message behind for one tick; the
    // arrived value wins, or a successful retry would still read as failed.
    expect(reportLoadState({ session_rpe: 7 }, "500 Server Error")).toBe("loaded");
    expect(reportLoadState(null, "500 Server Error")).toBe("empty");
  });

  test("hydrates a stored record, opening fuelling on a recorded ZERO", () => {
    const draft = emptyReportDraft();
    const open = hydrateReportDraft(draft, {
      session_rpe: 8, feel: 3, notes: "hot",
      fuelling: { carbs_g: 0, fluid_ml: null, gi_severity: null },
    });
    expect(open).toBe(true);
    expect(draft.session_rpe).toBe(8);
    expect(draft.carbs_g).toBe(0);
    expect(draft.fluid_ml).toBe("");
  });

  test("a SLOW get still hydrates, and a record after an edit never overwrites it", () => {
    // The card's guard (SessionReportCard's hydrate effect), in the sequence that erased records:
    // the GET in flight must not hydrate, so the record that lands late still does.
    const draft = emptyReportDraft();
    const step = (stored, touched = false) => {
      if (shouldHydrate(reportLoadState(stored), touched)) hydrateReportDraft(draft, stored);
    };
    expect(shouldHydrate(reportLoadState(undefined), false)).toBe(false);  // GET still in flight
    expect(shouldHydrate(reportLoadState(null), false)).toBe(true);        // landed: no record

    step(undefined);
    expect(draft.session_rpe).toBe("");
    step({ session_rpe: 8, feel: 2, notes: "heavy" });                     // …lands late
    expect(draft.session_rpe).toBe(8);
    // And the first autosave therefore carries the record, not eight nulls.
    expect(reportPayload(draft)).toEqual({ session_rpe: 8, feel: 2, notes: "heavy" });

    draft.notes = "heavy legs";                                            // the athlete types
    step({ session_rpe: 6, feel: 3, notes: "from a refresh" }, true);
    expect(draft).toMatchObject({ session_rpe: 8, notes: "heavy legs" });
  });

  test("a stored hardest part fills the draft and reads as a line", () => {
    const draft = emptyReportDraft();
    hydrateReportDraft(draft, { effort_label: "race", fresh: false, minutes_in_reserve: 0 });
    expect(hardestPartLine(draft)).toBe("Hardest part: race, not fresh, nothing left");
    expect(hardestPartLine({ effort_label: "hard", fresh: "", minutes_in_reserve: 5 })).toBe("Hardest part: hard, 5 more minutes in you");
    expect(hardestPartLine({ effort_label: "all_out", fresh: true, minutes_in_reserve: 3 })).toBe("Hardest part: all out, fresh");
    expect(hardestPartLine({ minutes_in_reserve: 10 })).toBe("Hardest part: 10 more minutes in you");
    expect(hardestPartLine(emptyReportDraft())).toBe("");
  });

  test("an absent record leaves the draft blank and fuelling closed", () => {
    const draft = emptyReportDraft();
    expect(hydrateReportDraft(draft, null)).toBe(false);
    expect(draft).toEqual(emptyReportDraft());
  });
});

describe("the autosave queue", () => {
  const settle = () => new Promise((r) => setTimeout(r, 0));

  test("one edit sends the exact body once and reports saved", async () => {
    vi.useFakeTimers();
    const put = vi.fn().mockResolvedValue({});
    const states = [];
    const draft = drafted({ session_rpe: "7", feel: "4" });
    const queue = createReportSaveQueue({
      key: "man_abc", read: () => reportPayload(draft), put,
      onState: (s) => states.push(s),
    });

    queue.queue();
    expect(put).not.toHaveBeenCalled();     // debounced, not eager
    await vi.advanceTimersByTimeAsync(700);
    vi.useRealTimers();
    await settle();

    // This is the assertion the shipped card failed: it called save(undefined),
    // so the request carried no body at all.
    expect(put).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledWith("man_abc", { session_rpe: 7, feel: 4, notes: null });
    expect(states).toEqual(["saving", "saved"]);
  });

  test("a rejected save reports error and never claims saved", async () => {
    const put = vi.fn().mockRejectedValue(new Error("503"));
    const states = [];
    const draft = drafted({ notes: "gut went sideways" });
    const queue = createReportSaveQueue({
      key: "man_abc", read: () => reportPayload(draft), put,
      onState: (s) => states.push(s), delay: 0,
    });

    queue.queue();
    await queue.flush();

    expect(states).toEqual(["saving", "error"]);
    expect(states).not.toContain("saved");
    // The draft is untouched, so the athlete's text is still on screen to retry.
    expect(draft.notes).toBe("gut went sideways");
  });

  test("destroy() drains a pending save, to the activity the queue was built for", async () => {
    // Navigation with an autosave in flight: `destroy()` DRAINS, so the write lands after the
    // athlete has moved on. The queue holds its key as a value, and the card builds it with the key
    // it captured at construction (`ownKey`), so the drained save still addresses the first activity.
    const put = vi.fn().mockResolvedValue({});
    const draft = drafted({ session_rpe: "9" });
    const queue = createReportSaveQueue({ key: "man_first", read: () => reportPayload(draft), put, delay: 0 });

    queue.queue();
    await queue.destroy();

    expect(put).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledWith("man_first", { session_rpe: 9, feel: null, notes: null });
  });

  test("a cached record needs no write when nothing was edited", async () => {
    // The other half of navigating back: the store already holds the record, the
    // card rehydrates from cache, and no edit means no request. A card that saved
    // on mount would rewrite every session the athlete merely revisited.
    const put = vi.fn().mockResolvedValue({});
    const draft = emptyReportDraft();
    hydrateReportDraft(draft, { session_rpe: 7, feel: 4, notes: "steady" });
    const queue = createReportSaveQueue({
      key: "man_cached", read: () => reportPayload(draft), put, delay: 0,
    });

    await queue.destroy();
    expect(put).not.toHaveBeenCalled();
  });
});
