// The desktop's widths (DESIGN.md, "Desktop"): what a screen lays out beside the side navigation once the
// window is wide enough. Below `DESK_QUERY` every screen is the phone's one column, centred (640 px); from it
// Today, the Plan, a session and an activity spread into columns. Today counts its columns by the window
// (`todayColumns`): two from 1280 px, then one more at each step, so a column never reads narrower than
// about 410 px, and each step brings the cards its new column holds (Today.svelte). The Plan keys its
// columns on its own width (Plan.svelte); the Calendar's grid has its own breakpoint (`gridView.js`, 1360 px),
// and Stats its own grid (Reel.svelte).
export const DESK_QUERY = "(min-width: 1280px)";
export const WIDE_QUERY = "(min-width: 1600px)";
export const WIDER_QUERY = "(min-width: 2080px)";
export const WIDEST_QUERY = "(min-width: 2560px)";

/** Today's column count for the queries that match, widest first: 5, 4, 3, 2, else the phone's 1. `matches`
 *  answers whether a query matches (a `MediaQuery`'s `current`). */
export function todayColumns(matches) {
  if (matches(WIDEST_QUERY)) return 5;
  if (matches(WIDER_QUERY)) return 4;
  if (matches(WIDE_QUERY)) return 3;
  if (matches(DESK_QUERY)) return 2;
  return 1;
}

/** The column a screen reads in on a desktop: the top bar takes the same width, so Back, the title and Sync
 *  line up with the content's edges. `null` is the whole width (Stats, the Calendar's grid). `screen` is
 *  App's (an opened session or activity, the activity list, or the page itself); `grid` the Calendar's four
 *  weeks. Today and the Plan take the window's width up to 3600 px, where five columns stand about 700 px
 *  each; a session, an activity, the list and the Profile keep a reading width. */
export function deskColumn(screen, { desk = false, grid = false } = {}) {
  if (screen === "stats") return null;
  if (screen === "calendar" && grid) return null;
  // Profile and its zones (App names both "profile"); its Suggest form ("suggest") is a 640 px page.
  if (screen === "profile") return "1040px";
  if (!desk) return "640px";
  return DESK_COLUMNS[screen] ?? "640px";
}

const DESK_COLUMNS = {
  today: "3600px",
  plan: "3600px",
  session: "1280px",
  activity: "1280px",
  activities: "960px",
};
