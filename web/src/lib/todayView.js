// What Today reads out of its payload (`TodayPlan`, traen/schemas/dashboard.py): the present week, its
// sessions, and the sessions after today (`upcoming`, from the present week, the next and the next session's).
import { addDays } from "./dates.js";
import { fmtDuration } from "./durations.js";
import { doneAsPlanned, isExecuted } from "./status.js";
import { capitalised } from "./words.js";

/** Whether a session of today's is still to be done. */
const open = (s) => !isExecuted(s.status) && s.status !== "missed";

/**
 * What the day's head says beside its date, of the cards right under it: "1 of 3 done · 1:45 h left". The daily work
 * is a list of its own with its own ticks, further down on a phone, so it is not in the count ("4 of 4 done" stood over
 * three cards, the phone review of 12-27); once the cards are done and it is not, it is what is left. The week's meter
 * counts both. Empty over a single card, which says its own time and state.
 */
export function dayCount(cards, daily = []) {
  const left = cards.filter(open);
  const minutes = left.reduce((t, s) => t + (s.duration_min ?? 0), 0);
  return capitalised([
    cards.length > 1 ? `${cards.filter(doneAsPlanned).length} of ${cards.length} done` : null,
    cards.length > 1 && minutes ? `${fmtDuration(minutes)} left` : null,
    !left.length && daily.some(open) ? "daily work left" : null,
  ].filter(Boolean).join(" · "));
}

/** The next session, once every session of today's is done, for a phone's Today: `{ title, sessions }`, one session
 *  under "Tomorrow" or "Next"; null while there is something left to do, and on a day with no sessions. */
export function afterToday(plan, sessions) {
  const [next] = sessions.length && !sessions.some(open) ? comingUp(plan, 1) : [];
  return next ? { title: next.date === addDays(plan.today, 1) ? "Tomorrow" : "Next", sessions: [next] } : null;
}

/** How many sessions "Coming up" lists: about as tall as the recent activities' five rows beside it. */
export const COMING_UP = 5;

/**
 * The sessions coming up after `today`, for the desktop's "Coming up" card (DESIGN.md, "Desktop"): the
 * payload's sessions after today, which run on into the next week on the present week's last days, the short
 * daily work too (the rest day's "Next" names it as well), less one already recorded ahead of its day or
 * missed. In date order, the plan's own order within a day; at most `limit`.
 */
export function comingUp(plan, limit = COMING_UP) {
  const today = plan?.today;
  if (!today) return [];
  return (plan.upcoming ?? [])
    .filter((s) => s.date > today && !isExecuted(s.status) && s.status !== "missed")
    .slice(0, limit);
}

/**
 * What each column of Today holds, top to bottom, by its count of columns (`todayColumns`, desk.js): the
 * phone's one column, where the next session stands under a day that is done, then the desktop's stacks (DESIGN.md,
 * "Desktop"), which have Coming up for it. The day's column always leads,
 * the day and its check-ins first, so they never move between layouts and an answer being written there
 * survives a window resized across one. On a desktop the day's column closes with Overnight, and each
 * wider step adds a column, in the order of what a day's glance is worth: three, the season under Coming up;
 * four, the load's curve (Stats' CTL, ATL and TSB) and the weekly volume; five, the intensity and the long
 * sessions; six, the plan's completion and the thresholds. Overnight already says the HRV, so its chart
 * stays on Stats. A card is its key: one of Today's own, or a Stats view's id.
 */
const DAY = ["day", "checkins", "daily", "overnight"];
/** The column count from which Today holds Stats' cards, so a narrower window never reads Stats' snapshot. */
export const CHARTS_FROM = 4;
const NEXT = [DAY, ["week", "recent"], ["ahead", "season"]];
export const TODAY_LAYOUTS = {
  1: [["day", "checkins", "next", "week", "daily", "recent", "overnight"]],
  2: [DAY, ["week", "ahead", "recent"]],
  3: NEXT,
  4: [...NEXT, ["load.trajectory", "load.weekly"]],
  5: [...NEXT, ["load.trajectory", "load.weekly"], ["int.weekly", "vol.longest"]],
  6: [...NEXT, ["load.trajectory", "load.weekly"], ["int.weekly", "vol.longest"], ["plan.completion", "perf.threshold_history"]],
};

/** Today's columns for `count` columns, each card kept only where `shown(key)` says it has something to show,
 *  and a column left with none not drawn, so no empty track squeezes the rest. */
export function todayLayout(count, shown) {
  return (TODAY_LAYOUTS[count] ?? TODAY_LAYOUTS[1]).map((col) => col.filter(shown)).filter((col) => col.length);
}
