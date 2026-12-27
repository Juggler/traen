// The Stats screen's registry: its chapters, and each card with its chapter and title. Everything
// else a card shows comes from its payload (traen/schemas/dashboard.py): its chip rows and ranges, and
// an option per combination of chips, each with its number, its plot and its sentence. WORKLOG WP10 is
// the approved list, and WP24 its change: Weekly volume took Weekly load's id and Weekly hours' chips,
// and the Years chapter holds Year over year and two cards of its own. Illness closes Body (D221); a
// server whose role cannot read the plan store sends no such card, and the screen shows none. CTL year
// over year follows Year over year (the owner's ask, 12-20). Strength follows Personal bests (D317), and
// the AI agents' weekly estimates follow Best efforts, which draws traen's own (D318). Coach cost comes last, in a chapter of its own (the
// owner's ask, 12-20): the server adds it to the snapshot as it serves it (traen/app/coach_cost.py).
export const CATEGORIES = ["Training", "Progress", "Body", "Years", "Coach"];

export const VIEWS = [
  { id: "load.weekly", cat: "Training", title: "Weekly volume" },
  { id: "load.trajectory", cat: "Training", title: "CTL, ATL, TSB" },
  { id: "plan.completion", cat: "Training", title: "Plan completion" },
  { id: "int.weekly", cat: "Training", title: "Intensity" },
  { id: "vol.longest", cat: "Training", title: "Long sessions" },
  { id: "cons.heatmap", cat: "Training", title: "Consistency" },
  { id: "perf.threshold_history", cat: "Progress", title: "Thresholds" },
  { id: "perf.best_efforts", cat: "Progress", title: "Best efforts" },
  { id: "perf.ai_curve", cat: "Progress", title: "AI curve estimates" },
  { id: "perf.ai_zones", cat: "Progress", title: "AI zone estimates" },
  { id: "perf.efficiency", cat: "Progress", title: "Efficiency" },
  { id: "perf.aerobic", cat: "Progress", title: "Endurance score and VO2max" },
  { id: "tbl.bests", cat: "Progress", title: "Personal bests" },
  { id: "tbl.strength", cat: "Progress", title: "Strength" },
  { id: "well.hrv", cat: "Body", title: "HRV" },
  { id: "well.rhr", cat: "Body", title: "Resting heart rate" },
  { id: "well.sleep", cat: "Body", title: "Sleep" },
  { id: "well.weight", cat: "Body", title: "Weight" },
  { id: "well.illness", cat: "Body", title: "Illness" },
  { id: "vol.year_over_year", cat: "Years", title: "Year over year" },
  { id: "load.ctl_year_over_year", cat: "Years", title: "CTL year over year" },
  { id: "vol.year_by_year", cat: "Years", title: "Year by year" },
  { id: "vol.months_by_year", cat: "Years", title: "Months by year" },
  { id: "coach.cost", cat: "Coach", title: "Coach cost" },
];

/** The card a Stats visit lands on when the URL names none, or one that no longer exists. */
export const DEFAULT_VIEW = "load.weekly";
