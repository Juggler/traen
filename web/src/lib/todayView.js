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
