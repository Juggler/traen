// The desktop's widths (DESIGN.md, "Desktop"): what a screen lays out beside the side navigation once the
// window is wide enough. Below `DESK_QUERY` every screen is the phone's one column, centred (640 px); from it
// Today, the Plan, a session and an activity spread into columns, and from `WIDE_QUERY` Today takes three.
// The Calendar's grid has its own breakpoint (`gridView.js`, 1360 px), and Stats its own grid.
export const DESK_QUERY = "(min-width: 1280px)";
export const WIDE_QUERY = "(min-width: 1600px)";

/** The column a screen reads in on a desktop: the top bar takes the same width, so Back, the title and Sync
 *  line up with the content's edges. `null` is the whole width (Stats). `screen` is App's (an opened session
 *  or activity, the activity list, or the page itself); `grid` the Calendar's four weeks. */
export function deskColumn(screen, { desk = false, grid = false } = {}) {
  if (screen === "stats") return null;
  if (screen === "calendar" && grid) return "1840px";
  // Profile and its zones (App names both "profile"); its Suggest form ("suggest") is a 640 px page.
  if (screen === "profile") return "1040px";
  if (!desk) return "640px";
  return DESK_COLUMNS[screen] ?? "640px";
}

const DESK_COLUMNS = {
  today: "1840px",
  plan: "1440px",
  session: "1280px",
  activity: "1280px",
  activities: "960px",
};
