// The week the Calendar tab shows (m003 TASK-012). It lives outside the screen, so opening a
// session from next week and coming back lands on next week again, not on this one. `start` is
// the shown week's Monday; null is this week.
export const weekNav = $state({ start: null });

export function showWeek(start) {
  weekNav.start = start;
}
