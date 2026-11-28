// A made-up Plan page payload (the server's PlanScreenPayload) for the Plan screen's tests.
export function fullPlan() {
  return {
    generated_at: "2026-11-25T09:00:00Z", today: "2026-11-25", has_plan: true, current_phase: "Base 2",
    due: [
      { kind: "gate", state: "overdue", label: "Base 2 exit", item_id: "i_g", due_on: "2026-11-20", days: -5 },
      { kind: "episode", state: "overdue", label: "Injury", item_id: "i_e", due_on: "2026-11-24", days: -1 },
      { kind: "rule", state: "today", label: "No downhill run repeats", item_id: "i_r", due_on: "2026-11-25", days: 0 },
      { kind: "hypothesis", state: "soon", label: "Two swims a week hold CSS.", item_id: "i_h", due_on: "2026-12-09", days: 14 },
      { kind: "week", state: "gap", label: "Week 51, 2026", iso_week: "2026-W51", due_on: "2026-12-14" },
      { kind: "uncovered", state: "gap", label: "Half-distance triathlon", item_id: "i_a", due_on: "2027-06-13" },
      { kind: "phase_gap", state: "gap", label: "No phase", gap_from: "2026-12-21", gap_to: "2026-12-27" },
    ],
    season: {
      starts_on: "2026-11-16", ends_on: "2027-06-13",
      phases: [
        { id: "i_p1", title: "Base 2", starts_on: "2026-11-16", ends_on: "2026-12-20", weeks: 5, current: true,
          purpose: "Raise the aerobic floor on the bike." },
        { id: "i_p2", title: "Build 1", starts_on: "2026-12-28", ends_on: "2027-02-14", weeks: 7, current: false, purpose: null },
      ],
      goals: [
        { id: "i_b", title: "10 km road race", on: "2026-12-06", priority: "B", target: "A pace check.", measures: [], after_the_fact: false },
        { id: "i_a", title: "Half-distance triathlon", on: "2027-06-13", priority: "A", target: "Bike at 78 to 80 % of FTP.",
          measures: [{ label: "FTP", then: "268 W", then_on: "2026-10-12", today: "272 W", today_on: "2026-11-09" }], after_the_fact: false },
      ],
    },
    weeks: [
      { iso_week: "2026-W47", start_date: "2026-11-16", end_date: "2026-11-22", number: 1, role: "step", intent: "More bike time.",
        hours_min: null, hours_max: null, sessions: 6, current: false },
      { iso_week: "2026-W48", start_date: "2026-11-23", end_date: "2026-11-29", number: 2, role: "hold",
        intent: "Travel: the step is held back.", hours_min: 7.5, hours_max: 8, sessions: 5, current: true },
      { iso_week: "2026-W49", start_date: "2026-11-30", end_date: "2026-12-06", number: 3, role: "step", intent: "Long ride to 3:30 h.",
        hours_min: 8, hours_max: 9.5, sessions: 0, current: false },
      { iso_week: "2026-W51", start_date: "2026-12-14", end_date: "2026-12-20", number: 5, role: null, intent: null,
        hours_min: null, hours_max: null, sessions: 0, current: false },
    ],
    rules: [
      { id: "i_r", title: "No downhill run repeats", rule_class: "restriction", set_by: "clinician", sports: ["run"],
        all_sports: false, lifts_when: "Two weeks of hill runs without pain.", review_on: "2026-11-25", review: "date", phase_title: null },
      { id: "i_r2", title: "Key sessions never on consecutive days", rule_class: "plan", set_by: "planner", sports: [],
        all_sports: true, lifts_when: "Not stated", review_on: null, review: "standing", phase_title: "Base 2" },
    ],
    gates: [
      { id: "i_g", title: "Base 2 exit", due_on: "2026-11-20", about: "Base 2", check: "CSS at 1:20 /100 m or faster.",
        if_pass: "Build 1 starts as written.", if_not: "One more base week.", after_the_fact: false,
        measures: [{ label: "CSS", then: "1:22 /100 m", then_on: "2026-11-12", today: "1:21 /100 m", today_on: "2026-11-09" },
                   { label: "Longest session, bike", then: "2:05 h", then_on: "2026-11-12", today: null, today_on: null }] },
    ],
    hypotheses: [
      { id: "i_h", claim: "Two swims a week hold CSS.", check_on: "2026-11-15", would_change: "CSS slower than 1:24 on a test.",
        measures: [{ label: "CSS", then: "1:22 /100 m", then_on: "2026-11-01", today: "1:21 /100 m", today_on: "2026-11-09" }], after_the_fact: false },
      { id: "i_h2", claim: "The lower saddle helps.", check_on: "2026-12-12", would_change: "Ache after two long rides.", measures: [], after_the_fact: false },
    ],
    changes: Array.from({ length: 12 }, (_, i) => ({
      on: "2026-11-21", author: "Your Claude", item_id: `i_c${i}`, kind: "week", label: `Week ${40 + i}`,
      reason: `Reason ${i}.`, created: i > 0,
      fields: i === 0 ? [{ field: "Role", before: "step", after: "hold" }, { field: "Starts", before: null, after: "2026-11-23" }] : [],
    })),
    changes_total: 12, unreadable: 0,
  };
}

export const emptyPlan = () => ({ generated_at: "2026-11-25T09:00:00Z", today: "2026-11-25", has_plan: false, current_phase: null,
  due: [], season: null, weeks: [], rules: [], gates: [], hypotheses: [], changes: [], changes_total: 0, unreadable: 0 });
