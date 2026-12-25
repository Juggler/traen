// The desktop's widths (DESIGN.md, "Desktop"): what a screen lays out beside the side navigation once the
// window is wide enough. Below `DESK_QUERY` every screen is the phone's one column, centred (640 px); from it
// Today, the Plan, a session and an activity spread into columns. Today counts its columns by the window
// (`todayColumns`): two from 1280 px, then one more at each of `TODAY_QUERIES`' steps, so a column never reads
// narrower than about 410 px, and each step brings the cards its new column holds (todayView.js). The Plan
// keys its columns on its own width (Plan.svelte); the Calendar's grid has its own breakpoint (`gridView.js`,
// 1360 px), and Stats its own grid (Reel.svelte).
export const DESK_QUERY = "(min-width: 1280px)";
export const WIDE_QUERY = "(min-width: 1600px)";

/** Today's steps, narrowest first: from each, one more column. */
export const TODAY_QUERIES = [DESK_QUERY, WIDE_QUERY, "(min-width: 2080px)", "(min-width: 2560px)", "(min-width: 3040px)"];

/** Today's column count: one, the phone's, and one more for each of `TODAY_QUERIES` that matches, up to six.
 *  `matches` answers whether a query matches (a `MediaQuery`'s `current`). */
export function todayColumns(matches) {
  const reached = TODAY_QUERIES.findIndex((q) => !matches(q));
  return 1 + (reached === -1 ? TODAY_QUERIES.length : reached);
}

/** The column a screen reads in on a desktop: the top bar takes the same width, so Back, the title and Sync
 *  line up with the content's edges. `null` is the whole width (Stats, the Calendar's grid). `screen` is
 *  App's (an opened session or activity, the activity list, or the page itself); `grid` the Calendar's four
 *  weeks. Today and the Plan take the window's width up to 3600 px, where six columns stand about 590 px
 *  each; a session, an activity, the list and the Profile keep a reading width, and a done session with its
 *  recording ("recording") takes three columns' (DetailColumns). */
export function deskColumn(screen, { desk = false, grid = false } = {}) {
  if (screen === "stats") return null;
  if (screen === "calendar" && grid) return null;
  // Profile and its zones (App names both "profile"), its Memory and its settings, so the tabs stand still from
  // one to the next; its Suggest form ("suggest") is a 640 px page.
  if (["profile", "memory", "settings"].includes(screen)) return "1040px";
  // The Coach screen's reading column, the chat apps' measure (DESIGN.md, "Coach").
  if (screen === "coach") return "760px";
  if (!desk) return "640px";
  return DESK_COLUMNS[screen] ?? "640px";
}

const DESK_COLUMNS = {
  today: "3600px",
  plan: "3600px",
  session: "1280px",
  recording: "1760px",
  activity: "1280px",
  activities: "960px",
  strength: "1280px",
};
