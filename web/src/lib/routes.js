// The dashboard's route table: every route's hash, read (`parseAppHash`) and written (`routeHash`)
// here and nowhere else, and the pages the navigation reaches (`PAGES`). Pure: it reads no window.
//
//   #/today · #/coach · #/calendar[/<monday>] · #/plan · #/stats[/<viewId>]
//   #/profile[/memory[/<group or entry id>]|/zones|/settings|/suggest] · #/session/<id>[/log]
//   #/activity/<key> · #/activities · #/strength[/<exercise key>]
//
// A query is split off BEFORE the path is split on "/", so a route that carries
// one ("#/stats/load.pmc?x=1") still parses by its path. Anything unrecognised
// lands on Today, among it the retired components page, #/design. Every #/coach…
// link opens the Coach page (the in-app coach chat, back on the owner's word of
// 2026-12-19), an old one with a thread or an ask ref too: the chat is one thread.
// A retired Profile page (the coach log, the wiki, the owner's admin page) lands on
// the Profile overview. #/reel is the legacy Stats URL.

/** The pages the navigation reaches, in its order, each with the name its tab and title say. Plan
 *  is shown only with a plan above the sessions (P3-SPEC decision 1), but always reachable by its link. */
export const PAGES = [
  { id: "today", label: "Today" },
  { id: "coach", label: "Coach" },
  { id: "calendar", label: "Calendar" },
  { id: "plan", label: "Plan" },
  { id: "stats", label: "Stats" },
  { id: "profile", label: "Profile" },
];

// The navigation's destinations; anything unrecognised lands on "today".
export const MODES = new Set(PAGES.map((p) => p.id));

const PROFILE_SUBS = ["memory", "zones", "settings", "suggest"];
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Parse a location hash into one route object.
 *
 * @param {string} hash e.g. "#/stats/load.pmc"
 * @returns {{kind:"activity",key:string}
 *          |{kind:"activities"}
 *          |{kind:"strength",key:string|null}
 *          |{kind:"session",id:string,log?:true}
 *          |{kind:"stats",viewId:string|null}
 *          |{kind:"profile",sub:string,at?:string|null}
 *          |{kind:"calendar",week:string}
 *          |{kind:"mode",mode:string}}
 */
export function parseAppHash(hash) {
  const [path] = (hash || "").split("?");
  const [seg, param, at] = path.replace(/^#\/?/, "").split("/");

  if (seg === "activity" && param) return { kind: "activity", key: param };
  if (seg === "activities") return { kind: "activities" };
  if (seg === "strength") return { kind: "strength", key: param ? decoded(param) : null };
  // …/log: a strength session's log one set at a time, over its screen (StrengthLive).
  if (seg === "session" && param) return { kind: "session", id: param, ...(at === "log" ? { log: true } : {}) };
  if (seg === "stats" || seg === "reel") {
    return { kind: "stats", viewId: (seg === "stats" && param) || null };
  }
  // #/calendar/2026-09-28: the Week screen on the week holding that date (m003 TASK-012), so a
  // refresh, a link or the way back from a session keeps the week. A bare #/calendar is this week.
  if (seg === "calendar" && ISO_DAY.test(param ?? "")) return { kind: "calendar", week: param };
  if (seg === "profile") {
    // Memory's own pages: a group's (#/profile/memory/rules), or an entry's by its id (memoryScreen.js, `pageAt`).
    if (param === "memory") return { kind: "profile", sub: "memory", at: at || null };
    return { kind: "profile", sub: PROFILE_SUBS.includes(param) ? param : "overview" };
  }
  return { kind: "mode", mode: MODES.has(seg) ? seg : "today" };
}

// An exercise's key holds the coach's own words, so it is escaped; a hash cut by hand reads as no exercise.
function decoded(param) {
  try { return decodeURIComponent(param); } catch { return null; }
}

/** The hash a route is written as: the one `parseAppHash` reads back. A Calendar route without a
 *  week is this week, a Profile route without a sub-page (or "overview") the overview. */
export function routeHash(route) {
  switch (route.kind) {
    case "activity": return `#/activity/${route.key}`;
    case "activities": return "#/activities";
    case "strength": return route.key ? `#/strength/${encodeURIComponent(route.key)}` : "#/strength";
    case "session": return `#/session/${route.id}${route.log ? "/log" : ""}`;
    case "stats": return route.viewId ? `#/stats/${route.viewId}` : "#/stats";
    case "profile": return ["#/profile", route.sub !== "overview" && route.sub, route.sub === "memory" && route.at]
      .filter(Boolean).join("/");
    case "calendar": return route.week ? `#/calendar/${route.week}` : "#/calendar";
    default: return `#/${route.mode}`;
  }
}

/** Go to a route: a real navigation, which the app's hash listener applies. */
export function goTo(route) {
  window.location.hash = routeHash(route);
}
