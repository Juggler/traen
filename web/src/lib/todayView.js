// What Today reads out of its payload (`TodayPlan`, traen/schemas/dashboard.py): the present week, its
// sessions, and the plan's next session after today.
import { isExecuted } from "./status.js";

/** How many sessions "Coming up" lists: about as tall as the recent activities' five rows beside it. */
export const COMING_UP = 5;

/**
 * The sessions coming up after `today`, for the desktop's "Coming up" card (DESIGN.md, "Desktop"): the
 * present week's sessions after today, then the plan's next session when it falls in a later week (the
 * payload holds that one week and that one session, so on the week's last day the card holds one). Every
 * session the plan has there, the short daily work too (the rest day's "Next" names it as well), less one
 * already recorded ahead of its day. In date order, the plan's own order within a day; at most `limit`.
 */
export function comingUp(plan, limit = COMING_UP) {
  const today = plan?.today;
  if (!today) return [];
  const week = (plan.weeks ?? []).find((w) => w.iso_week === plan.current_week);
  const after = [...(week?.sessions ?? [])];
  const next = plan.next_session;
  if (next && !after.some((s) => s.id === next.id)) after.push(next);
  return after
    .filter((s) => s.date > today && !isExecuted(s.status) && s.status !== "missed")
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))
    .slice(0, limit);
}

/**
 * What each column of Today holds, top to bottom, by its count of columns (`todayColumns`, desk.js): the
 * phone's one column, then the desktop's stacks (DESIGN.md, "Desktop"). The day's column always leads,
 * the day and its check-ins first, so they never move between layouts and an answer being written there
 * survives a window resized across one. On a desktop the day's column closes with Overnight, and each
 * wider step adds a column with the cards it brings: three, the load's curve (Stats' CTL, ATL and TSB)
 * under Coming up; four, the season under Coming up and the weekly volume under the load; five, the
 * intensity and the HRV. A card is its key: one of Today's own, or a Stats view's id.
 */
export const TODAY_LAYOUTS = {
  1: [["day", "checkins", "week", "daily", "recent", "overnight"]],
  2: [["day", "checkins", "daily", "overnight"], ["week", "ahead", "recent"]],
  3: [["day", "checkins", "daily", "overnight"], ["week", "recent"], ["ahead", "load.trajectory"]],
  4: [["day", "checkins", "daily", "overnight"], ["week", "recent"], ["ahead", "season"],
      ["load.trajectory", "load.weekly"]],
  5: [["day", "checkins", "daily", "overnight"], ["week", "recent"], ["ahead", "season"],
      ["load.trajectory", "load.weekly"], ["int.weekly", "well.hrv"]],
};

/** Today's columns for `count` columns, each card kept only where `shown(key)` says it has something to show,
 *  and a column left with none not drawn, so no empty track squeezes the rest. */
export function todayLayout(count, shown) {
  return (TODAY_LAYOUTS[count] ?? TODAY_LAYOUTS[1]).map((col) => col.filter(shown)).filter((col) => col.length);
}
