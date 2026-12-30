// A made-up Plan page payload (the server's PlanScreenPayload) for the Plan screen's tests.
export function fullPlan() {
  return {
    generated_at: "2026-11-25T09:00:00Z", today: "2026-11-25", has_plan: true, current_phase: "Base 2",
    due: [
      { kind: "hypothesis", state: "overdue", label: "Base 2 exit", item_id: "i_g", due_on: "2026-11-20", days: -5 },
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
        { id: "i_b", title: "10 km road race", goal_type: "event", on: "2026-12-06", priority: "B", target: "A pace check.", measures: [], after_the_fact: false },
        { id: "i_a", title: "Half-distance triathlon", goal_type: "event", on: "2027-06-13", priority: "A", target: "Bike at 78 to 80 % of FTP.",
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
      { id: "i_r", title: "No downhill run repeats", limit: "Flat or uphill repeats only." },
      { id: "i_r2", title: "Friday evenings stay free", limit: null },
    ],
    unreadable: 0,
  };
}

/** The same plan with two goals no race stands behind: a set of pull-ups, written again since it began, and a habit. */
export function ongoingPlan() {
  const plan = fullPlan();
  const ongoing = { on: null, priority: null, after_the_fact: false };
  plan.season.goals.push(
    { ...ongoing, id: "i_pull", title: "Ten pull-ups in one set", goal_type: "performance", review_on: "2027-01-27",
      target: "From a dead hang, chin over the bar.",
      measures: [{ label: "Best logged set, pull up", began: "4 reps", began_on: "2026-10-12", then: "6 reps since",
                   then_on: "2026-11-18", today: null, today_on: null }] },
    { ...ongoing, id: "i_habit", title: "Train three days a week", goal_type: "habit", review_on: "2027-02-03",
      target: "Three days with a session in most weeks, whatever the sport.",
      measures: [{ label: "Weeks trained, at least 3 days", began: null, then: "5 of 8 weeks", then_on: "2026-11-18",
                   today: null, today_on: null }] },
  );
  plan.due.splice(3, 0, { kind: "goal_review", state: "soon", label: "Learn to breathe on both sides", item_id: "i_skill",
                          due_on: "2026-12-01", days: 6 });
  return plan;
}

export const emptyPlan = () => ({ generated_at: "2026-11-25T09:00:00Z", today: "2026-11-25", has_plan: false, current_phase: null,
  due: [], season: null, weeks: [], rules: [], unreadable: 0 });
