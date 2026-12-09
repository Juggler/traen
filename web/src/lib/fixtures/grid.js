// A Calendar grid payload for the components' tests (test-only: nothing the app ships imports it),
// shaped exactly like `CalendarGridPayload` (`traen/schemas/dashboard.py`; the server's own tests in
// `tests/traen/pages/dashboard/test_calendar_grid.py`): read on Wed 9 Dec 2026, the focus this week
// (2026-W50), so its rows are last week (past, every state a tile takes), this week (current), next
// week (drafted, its load projected) and week 52 (its role alone). Made-up athlete; synthetic numbers.

export const GRID_TODAY = "2026-12-09";

const session = (id, date, weekday, sport, title, status, extra = {}) => ({
  id, date, weekday, part: null, sport, title, purpose: "aerobic floor", description: "", workout_type: null,
  difficulty: null, status, key: false, export_to_garmin: true, duration_min: null, actual_duration_min: null,
  distance_label: null, estimated_distance_label: null, preview: { steps: [], profile_unresolved: "no_steps" },
  execution: null, activity_key: null, shoe: null, ...extra,
});
const done = (provenance = "garmin_matched") => ({ executed: true, provenance, no_device_data: false });
const role = (kind, intent, phase_week, extra = {}) => ({
  role: kind, intent, hours_min: null, hours_max: null, phase_title: "Base 2", phase_week, phase_weeks: 5, ...extra,
});
const rollup = (sessions) => ({
  total_hours: 0, session_count: sessions.length, key_count: sessions.filter((s) => s.key).length, by_sport: [],
  done_count: 0, missed_count: 0, executed_hours: null, mean_score: null,
});
const week = (iso_week, start_date, end_date, { sessions = [], ...rest }) => ({
  iso_week, start_date, end_date, notes: null, role: null, rollup: rollup(sessions), sessions, commitments: [],
  commitment_minutes: {}, unplanned: [], session_loads: {}, ...rest,
});
const commute = (date, count = 2) => ({
  commitment_id: "c_commute001", date, label: "Bike commute", sport: "bike", count, duration_min: 25 * count,
  distance_label: `${11 * count} km`, load_basis: "device",
});

/** The ids the tests read: one tile in each state. */
export const TILE = {
  strength: "s_grid000101", swim: "s_grid000102", partial: "s_grid000103", missedPast: "s_grid000104",
  modified: "s_grid000105", easy: "s_grid000106", missed: "s_grid000201", done: "s_grid000202",
  today: "s_grid000203", planned: "s_grid000204", hills: "s_grid000301",
};

const LAST = [
  session(TILE.strength, "2026-11-30", "Mon", "strength", "Strength A", "completed",
          { duration_min: 45, actual_duration_min: 45, execution: done("manual_logged") }),
  session(TILE.swim, "2026-12-01", "Tue", "swim", "CSS 8 × 200 m", "completed",
          { key: true, duration_min: 60, actual_duration_min: 58, distance_label: "2,900 m", execution: done(),
            activity_key: "g_swim0001" }),
  session(TILE.partial, "2026-12-02", "Wed", "run", "Threshold 5 × 6 min", "partial",
          { key: true, duration_min: 60, actual_duration_min: 48, execution: done(), activity_key: "g_run00001" }),
  session(TILE.missedPast, "2026-12-03", "Thu", "bike", "Endurance ride", "missed", { duration_min: 90 }),
  session(TILE.modified, "2026-12-05", "Sat", "bike", "Long ride", "modified",
          { key: true, duration_min: 150, actual_duration_min: 105, execution: done(), activity_key: "g_bike0001" }),
  session(TILE.easy, "2026-12-06", "Sun", "run", "Easy run", "completed",
          { duration_min: 45, actual_duration_min: 42, execution: done(), activity_key: "g_run00002" }),
];

const THIS = [
  session(TILE.missed, "2026-12-07", "Mon", "bike", "Endurance ride", "missed", { duration_min: 90 }),
  session(TILE.done, "2026-12-08", "Tue", "run", "Easy run", "completed",
          { duration_min: 50, actual_duration_min: 51, execution: done(), activity_key: "g_run00003" }),
  session(TILE.today, "2026-12-09", "Wed", "bike", "Sweet spot 3 × 12 min", "today",
          { key: true, duration_min: 75, estimated_distance_label: "36 km" }),
  session(TILE.planned, "2026-12-10", "Thu", "strength", "Strength B", "planned", { duration_min: 45 }),
  session("s_grid000205", "2026-12-11", "Fri", "swim", "CSS 10 × 100 m", "planned",
          { duration_min: 60, distance_label: "3,000 m" }),
  session("s_grid000206", "2026-12-12", "Sat", "bike", "Long ride", "planned",
          { key: true, duration_min: 180, estimated_distance_label: "85 km" }),
  session("s_grid000207", "2026-12-13", "Sun", "run", "Long run", "planned",
          { duration_min: 80, estimated_distance_label: "15 km" }),
];

const NEXT = [
  session(TILE.hills, "2026-12-16", "Wed", "run", "Hills 8 × 90 s with a long easy warm-up along the river path",
          "planned", { key: true, duration_min: 60, estimated_distance_label: "10.5 km" }),
  session("s_grid000302", "2026-12-17", "Thu", "bike", "Endurance ride", "planned",
          { duration_min: 105, estimated_distance_label: "50 km" }),
  session("s_grid000303", "2026-12-19", "Sat", "bike", "Long ride", "planned",
          { key: true, duration_min: 210, estimated_distance_label: "100 km" }),
  session("s_grid000304", "2026-12-20", "Sun", "run", "Long run", "planned",
          { duration_min: 90, estimated_distance_label: "17 km" }),
];

const BANDS = [
  { key: "far_below", range: "Above +25", words: "load far below average" },
  { key: "below", range: "+5 to +25", words: "load below average" },
  { key: "near", range: "−10 to +5", words: "load near average" },
  { key: "above", range: "−30 to −10", words: "load above average" },
  { key: "far_above", range: "Below −30", words: "load far above average" },
];

/** A fresh copy of the grid, so a test may change it. */
export function gridPayload() {
  return structuredClone({
    today: GRID_TODAY, current_week: "2026-W50", focus_week: "2026-W50",
    available_weeks: ["2026-W49", "2026-W50", "2026-W51"],
    role_weeks: ["2026-W49", "2026-W50", "2026-W51", "2026-W52"],
    note: "CTL, ATL and TSB describe training, not fitness. TSB's colour edges are Joe Friel's coaching ranges, "
      + "not tested thresholds",
    bands: BANDS,
    weeks: [
      week("2026-W49", "2026-11-30", "2026-12-06", {
        role: role("hold", "keep the volume; two quality days", 2),
        sessions: LAST,
        ill: [{ first: "2026-12-03", last: "2026-12-04" }],
        unplanned: [{ activity_key: "g_bike0002", date: "2026-12-06", sport: "bike", title: "Recovery spin",
                      duration_min: 30, distance_label: "12 km", load_label: "18", commitment_id: null,
                      commitment_label: null }],
        figures: { state: "past", trained_minutes: 328, trained_tss: 301, planned_minutes: 495, planned_tss: null,
                   load: { on: "2026-12-06", ctl: 61.2, atl: 47.4, tsb: 13.8, band: "below", projected: false } },
        session_loads: {
          [TILE.strength]: { done: null, planned: null }, [TILE.swim]: { done: 58, planned: null },
          [TILE.partial]: { done: 61, planned: null }, [TILE.missedPast]: { done: null, planned: null },
          [TILE.modified]: { done: 96, planned: null }, [TILE.easy]: { done: 38, planned: null },
        },
      }),
      week("2026-W50", "2026-12-07", "2026-12-13", {
        role: role("step", "longer long ride; sweet spot holds", 3),
        sessions: THIS,
        unplanned: [{ activity_key: "g_bike0003", date: "2026-12-08", sport: "bike", title: "Morning ride",
                      duration_min: 50, distance_label: "22 km", load_label: "24", commitment_id: "c_commute001",
                      commitment_label: "Bike commute" }],
        commitments: [commute("2026-12-10")],
        commitment_minutes: { bike: 150 },
        figures: { state: "current", trained_minutes: 101, trained_tss: 72.4, planned_minutes: 680, planned_tss: 531.2,
                   load: { on: "2026-12-09", ctl: 60.4, atl: 52.1, tsb: 8.3, band: "below", projected: false } },
        session_loads: {
          [TILE.missed]: { done: null, planned: 75.4 }, [TILE.done]: { done: 48.2, planned: 50 },
          [TILE.today]: { done: null, planned: 82.1 }, [TILE.planned]: { done: null, planned: 30 },
          s_grid000205: { done: null, planned: 55 }, s_grid000206: { done: null, planned: 160.4 },
          s_grid000207: { done: null, planned: 92 },
        },
      }),
      week("2026-W51", "2026-12-14", "2026-12-20", {
        role: role("step", "most volume of the block", 4),
        sessions: NEXT,
        commitments: [commute("2026-12-14", 1), commute("2026-12-16")],
        commitment_minutes: { bike: 75 },
        figures: { state: "drafted", trained_minutes: null, trained_tss: null, planned_minutes: 690, planned_tss: 623.4,
                   load: { on: "2026-12-20", ctl: 64.3, atl: 75.1, tsb: -10.8, band: null, projected: true } },
        session_loads: {
          [TILE.hills]: { done: null, planned: 70 }, s_grid000302: { done: null, planned: 90 },
          s_grid000303: { done: null, planned: 185 }, s_grid000304: { done: null, planned: 105 },
        },
      }),
      week("2026-W52", "2026-12-21", "2026-12-27", {
        role: role("unload", "absorb the block before Build 1", 5, { hours_min: 5, hours_max: 6 }),
        figures: { state: "undrafted", trained_minutes: null, trained_tss: null, planned_minutes: null,
                   planned_tss: null, load: null },
      }),
    ],
  });
}
