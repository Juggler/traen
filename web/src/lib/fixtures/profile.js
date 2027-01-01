// A made-up Profile payload (the server's ProfilePayload, traen/schemas/dashboard.py) for the tests of the Profile's
// overview and its Zones: two races, two goals no race stands behind, a week with sessions tied to a weekday and trips
// ahead, a body measured by the watch, what they say of themselves, and the bike's tables.
const goal = (over) => ({ goal_type: "event", on: null, priority: null, review_on: null, revision: 1, target: null,
                          target_time_s: null, leads_to: null, role: null, measures: [],
                          touched: { by: "Your Claude", on: "2026-10-12", added: true, was: [], undo: false }, ...over });
const measure = (over) => ({ began: null, began_on: null, then: null, then_note: null, then_on: null, today: null,
                             today_on: null, ...over });
const row = (over) => ({ on: "2026-11-25", usual: null, stated: false, ...over });
const entry = (schedule_type, over) => ({ schedule_type, revision: 1, title: null, day_minutes: null, weekday: null, sport: null,
                                         minutes: null, coached: false, starts_on: null, ends_on: null, when: null, sports_closed: [],
                                         note: null, touched: { by: "You", on: "2026-11-20", added: true, was: [], undo: false }, ...over });
const scale = (over) => ({ on: null, per_kg: null, max_hr: null, note: null, flags: [], unavailable: null, zones: [], ...over });

const own = (profile_type, over) => ({ profile_type, revision: 1, note: null,
                                       touched: { by: "You", on: "2026-11-20", added: true, was: [], undo: false }, ...over });

/** What an athlete says of themselves (`ProfileEntries`): two limits, a preference, and two things they train with. */
export const fullEntries = () => ({
  standing: [
    own("limit", { id: "i_treadmill", title: "No treadmill runs", revision: 2, note: "It bores me. A trail or the track instead.",
                   touched: { by: "Your Claude", on: "2026-11-22", added: false, undo: true,
                              was: [{ label: "Note", text: "It bores me." }] } }),
    own("limit", { id: "i_late", title: "Nothing hard after 8 pm" }),
    own("preference", { id: "i_feel", title: "Long rides by feel", note: "No power targets, only how hard it should feel." }),
    own("equipment", { id: "i_boat", title: "Rowing machine", note: "In the basement, with a heart rate strap." }),
    own("equipment", { id: "i_tub", title: "Swim cord" }),
  ],
  removed: [], unreadable: 0,
});

/** An athlete's own week (`MyWeek`): 50 minutes on a working day and 4 h on a weekend's, two sessions tied to a weekday,
 *  and what lies ahead: a trip under way, a pool closed, a day of theirs, a change with a first day alone and two with none. */
export function fullWeek() {
  return {
    time: entry("time", { id: "i_time", revision: 2, note: "Longer on a Sunday when nobody needs the car.",
                          day_minutes: { mon: 50, tue: 50, wed: 90, thu: 50, fri: 50, sat: 240, sun: 240 },
                          touched: { by: "Your Claude", on: "2026-11-22", added: false, undo: true,
                                     was: [{ label: "Time per day", text: "Wed 50 min" }] } }),
    fixed: [
      entry("fixed", { id: "i_row", title: "Rowing club", weekday: "tue", sport: "other", minutes: 45, coached: true }),
      entry("fixed", { id: "i_track", title: "Track night", weekday: "wed", sport: "run", minutes: 60, note: "Every other week." }),
    ],
    dates: [
      entry("dates", { id: "i_cabin", title: "Cabin week", starts_on: "2026-11-23", ends_on: "2026-11-29", minutes: 45,
                       sports_closed: ["swim", "bike"] }),
      entry("dates", { id: "i_pool", title: "Pool closed", starts_on: "2026-12-14", ends_on: "2026-12-18", sports_closed: ["swim"] }),
      entry("dates", { id: "i_wedding", title: "A wedding", starts_on: "2026-12-19", ends_on: "2026-12-19", minutes: 0 }),
      entry("dates", { id: "i_job", title: "New job, shorter mornings", starts_on: "2027-02-01", minutes: "usual" }),
      entry("dates", { id: "i_lake", title: "Lake warm enough to swim", when: "some time in May", minutes: "usual" }),
    ],
    removed: [], unreadable: 0,
  };
}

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
    dropped: [], goals_unreadable: 0, thresholds_note: null, my_week: fullWeek(),
    body: [
      row({ label: "Weight", value: "72.4", unit: "kg", on: "2026-11-23" }),
      row({ label: "Resting HR, 7 nights", value: "47", unit: "bpm", usual: "49 bpm" }),
      row({ label: "HRV, 7 nights", value: "71", unit: "ms", usual: "66 ms" }),
    ],
    you: "Female, 37 years, 180 cm", born_on: "1989-03-14", height_cm: 180, weight_today: null,
    entries: fullEntries(),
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
  my_week: { time: null, fixed: [], dates: [], removed: [], unreadable: 0 }, body: [], you: null, born_on: null, height_cm: null,
  weight_today: null, entries: { standing: [], removed: [], unreadable: 0 }, zones: [], injuries: [] });
