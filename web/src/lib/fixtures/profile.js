// A made-up Profile payload (the server's ProfilePayload, traen/schemas/dashboard.py) for the tests of the Profile's
// overview and its Zones: two races, two goals no race stands behind, a body measured by the watch, and the bike's tables.
const goal = (over) => ({ goal_type: "event", on: null, priority: null, review_on: null, revision: 1, target: null,
                          target_time_s: null, leads_to: null, role: null, measures: [],
                          touched: { by: "Your Claude", on: "2026-10-12", added: true, was: [], undo: false }, ...over });
const measure = (over) => ({ began: null, began_on: null, then: null, then_note: null, then_on: null, today: null,
                             today_on: null, ...over });
const row = (over) => ({ on: "2026-11-25", usual: null, stated: false, ...over });
const scale = (over) => ({ on: null, per_kg: null, max_hr: null, note: null, flags: [], unavailable: null, zones: [], ...over });

export function fullProfile() {
  return {
    today: "2026-11-25",
    goals: [
      goal({ id: "i_a", title: "Half-distance triathlon", on: "2027-06-13", priority: "A", target: "under 5 h", revision: 3,
             touched: { by: "Your Claude", on: "2026-11-18", added: false, undo: true,
                        was: [{ label: "Day", text: "Sat 12 Jun 2027" }, { label: "Target", text: null }] },
             measures: [measure({ label: "FTP", then: "268 W", then_on: "2026-10-12", today: "272 W", today_on: "2026-11-09" })] }),
      goal({ id: "i_b", title: "10 km road race", on: "2026-12-06", priority: "B", role: "a pace check for the spring",
             leads_to: "i_a" }),
      goal({ id: "i_pull", title: "Ten pull-ups in one set", goal_type: "performance", review_on: "2027-01-27",
             target: "From a dead hang, chin over the bar.",
             measures: [measure({ label: "Best logged set, pull up", began: "4 reps", began_on: "2026-10-12",
                                  then: "6 reps since", then_on: "2026-11-18" })] }),
      goal({ id: "i_habit", title: "Train three days a week", goal_type: "habit", review_on: "2027-02-03",
             measures: [measure({ label: "Weeks trained, at least 3 days", then: "5 of 8 weeks", then_on: "2026-11-18" })] }),
    ],
    dropped: [], goals_unreadable: 0, thresholds_note: null,
    body: [
      row({ label: "Weight", value: "72.4", unit: "kg", on: "2026-11-23" }),
      row({ label: "Resting HR, 7 nights", value: "47", unit: "bpm", usual: "49 bpm" }),
      row({ label: "HRV, 7 nights", value: "71", unit: "ms", usual: "66 ms" }),
    ],
    you: "Female, 37 years, 180 cm",
    zones: [
      scale({ sport: "bike", metric: "power", metric_label: "Power", anchor_label: "FTP 272 W", on: "2026-11-09",
              per_kg: { text: "3.76 W/kg", stated: false, stated_on: null },
              zones: [{ name: "Z1", label: "Active recovery", tone: 1, pct_range: "<55% FTP", abs_range: "<150 W" }] }),
      scale({ sport: "bike", metric: "heart_rate", metric_label: "Heart rate", anchor_label: "", max_hr: "184 bpm",
              unavailable: "No cycling LTHR anchor yet." }),
    ],
    injuries: [],
  };
}

/** The same athlete with nothing written or measured yet. */
export const newProfile = () => ({ today: "2026-11-25", goals: [], dropped: [], goals_unreadable: 0, thresholds_note: null,
  body: [], you: null, zones: [], injuries: [] });
