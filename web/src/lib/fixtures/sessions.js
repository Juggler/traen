// Fixture sessions for the components' tests (test-only: nothing the app ships imports them):
// shaped exactly like the snapshot's SessionView and StepView, with the gallery athlete's
// numbers (threshold pace 4:30 /km, FTP 250 W, CSS 1:50 /100 m). Synthetic. They served the
// components page too (#/design, m003 ARCH-013) until it went in the final-design cleanup.

const pace = (value, relative = "Z2") => ({
  of: "threshold_pace", relative, is_relative: false, value, unit: "/km", threshold: "Threshold pace 4:30 /km",
});
const watts = (value, relative) => ({ of: "ftp", relative, is_relative: false, value, unit: "W", threshold: "FTP 250 W" });
const step = (name, seconds, intensity, target = null, kind = "work") => ({
  kind, name, intensity_target: target, profile: { duration_s: seconds, intensity, unresolved: null },
  targets: [], equipment: [], children: [],
});

// `description` holds the plan author's notes on a session, which "Why?" opens beside its purpose: the
// reason for it this week and what to watch, never the purpose again.
export const EASY_RUN = {
  id: "s_fixeasyrun", date: "2026-10-03", weekday: "Sat", sport: "run", title: "Easy aerobic run",
  purpose: "build aerobic endurance with a steady, easy effort", workout_type: "easy", difficulty: 3,
  status: "today", key: false, duration_min: 45, distance_label: null,
  description: "Easy running builds your aerobic base without adding fatigue you would carry into tomorrow's "
    + "sweet-spot ride, the week's key session. Keep the steady part conversational. If your heart rate "
    + "climbs above Z2 on a hill, slow down until it settles.",
  structure: {
    kind: "endurance", profile_unresolved: null,
    steps: [step("Warm-up", 480, null), step("Steady run", 1920, 0.83, pace("5:07–5:46")), step("Cool-down", 300, null)],
  },
};

export const SWEET_SPOT = {
  id: "s_fixsweetspt", date: "2026-10-04", weekday: "Sun", sport: "bike", title: "Sweet-spot intervals",
  purpose: "accumulate controlled work at a steady power", workout_type: "sweet_spot", difficulty: 6,
  status: "planned", key: true, duration_min: 60, distance_label: null,
  description: "Three 10-minute blocks just under your threshold build the power you can hold for an hour. "
    + "Hold 245 W from the first minute rather than building into it. If the third block drops below "
    + "235 W, end it there and spin the cool-down easy.",
  structure: {
    kind: "endurance", profile_unresolved: null,
    steps: [
      step("Warm-up", 600, 0.6, watts("150", "60% FTP")),
      { kind: "group", name: "Main set", count: 1, label: null, targets: [], equipment: [], children: [
        step("Work 1", 600, 0.98, watts("245", "98% FTP")),
        step("Recovery", 300, 0.52, watts("130", "52% FTP"), "rest"),
        step("Work 2", 600, 0.98, watts("245", "98% FTP")),
        step("Recovery", 300, 0.52, watts("130", "52% FTP"), "rest"),
        step("Work 3", 600, 0.98, watts("245", "98% FTP")),
      ] },
      step("Cool-down", 600, 0.5, watts("125", "50% FTP")),
    ],
  },
};

// A step the server could not time: an open step, or a distance with no pace to turn it into
// seconds. `measure` is what the plan wrote ("300 m", or "open" for an open step).
const unresolvedStep = (name, reason, measure) => ({
  kind: "work", name, measure, intensity_target: null,
  profile: { duration_s: null, intensity: null, unresolved: reason },
  targets: [], equipment: [], children: [],
});

export const OPEN_RUN = {
  ...EASY_RUN, id: "s_fixopenrun", title: "Run by feel", key: false, duration_min: null,
  structure: {
    kind: "endurance", profile_unresolved: null,
    steps: [step("Warm-up", 600, null), unresolvedStep("Run by feel", "open_step", "open"), step("Cool-down", 300, null)],
  },
};

// No CSS yet, so no distance has a time: 300 m, 4 × 300 m and 300 m, 1.8 km in all.
const swimDistance = (name, metres) => unresolvedStep(name, "distance_without_speed_anchor", `${metres} m`);

export const SWIM_WITHOUT_CSS = {
  id: "s_fixswimnocs", date: "2026-10-05", weekday: "Mon", sport: "swim", title: "Technique swim",
  purpose: "keep the stroke controlled through the main set", workout_type: "drill", difficulty: 4,
  status: "planned", key: false, duration_min: null, distance_label: "1.8 km", description: "",
  structure: {
    kind: "endurance", profile_unresolved: null,
    steps: [
      swimDistance("Warm-up", 300),
      { kind: "group", name: "Main set", count: 4, label: "4 × 300", set_total: "1,200 m", targets: [], equipment: [],
        children: [swimDistance("Pull", 300)] },
      swimDistance("Cool-down", 300),
    ],
  },
};

export const MOBILITY = {
  id: "s_fixmobility", date: "2026-10-06", weekday: "Tue", sport: "strength", title: "Mobility",
  purpose: "keep the hips and ankles moving", workout_type: null, difficulty: 2, status: "planned", key: false,
  duration_min: 15, distance_label: null, description: "",
  structure: { kind: "strength", steps: [], blocks: [], profile_unresolved: "strength" },
};
