// A session's status, the one set of rules every screen judges it by: which statuses are done, a
// status read on the athlete's day with the live completion overlay folded in, a day's verdict from
// its sessions, a week's count, the word and mark each status is shown with (never colour alone,
// UX-014) and the tone a set's outcome is drawn in.

import { count } from "./words.js";

// Statuses meaning "this session was executed". The status ladder's
// variants (partial / modified) are richer forms of done —
// treat them as done everywhere completion is counted or colored.
export const EXECUTED_STATUSES = new Set(["completed", "partial", "modified"]);
export const isExecuted = (status) => EXECUTED_STATUSES.has(status);

// Whether a session's completion is device-owned and therefore NOT the athlete's
// to toggle. Only a Garmin match locks it: a synced activity claimed the session,
// and you can't un-happen a recorded activity (effectiveStatus won't demote it
// either). A manual row (provenance "manual_logged" — dashboard tap or log_activity)
// stays an interactive toggle: un-marking deletes the row server-side. The two
// provenances are kept distinct on the Python side precisely so the UI can make
// this call — see traen/analytics/execution.py. Shared by every place that renders
// the "Mark completed" control (SessionDetail button, Today's daily-work
// checklist) so they can't drift.
export const completionLocked = (session) => session?.execution?.provenance === "garmin_matched";

// Set-capture progress for a strength session, or null when there is nothing to
// count. The first logged set materialises the manual activity, so a strength
// session reads "completed" from the moment capture starts — this is what lets
// the detail view say "logging 12/19" instead of claiming a finished session.
// Server-side counts, so it trails the live draft by one autosave; the sticky
// bar inside the log carries the instant number.
export function strengthCapture(session) {
  const strength = session?.execution?.strength;
  if (!strength?.planned_set_count) return null;
  // A skipped set is resolved — there is nothing left to do on it — but
  // logged_set_count counts only sets actually performed. Count both, or the
  // header reads 6/19 while the log's own counter reads 7/19 and a session with
  // a skip can never finish.
  const planned = strength.planned_set_count;
  const logged = strength.logged_set_count + strength.skipped_count;
  return { logged, planned, complete: logged >= planned };
}

// Display status for a session, resolved against two live inputs the baked
// snapshot status can't see:
//   1. the optimistic completion overlay — the just-clicked "Mark completed"
//      toggle, bridging the moment until a page read that holds it lands (the mark
//      itself is a real manual activity row server-side; `completionsFor`);
//   2. `todayIso`, the athlete's day as the page states it (never the browser's clock).
// When `todayIso` is given we recompute today/missed/planned labels from the
// session's absolute `date`. An executed session (baked executed status, device
// execution data, or overlay true) wins over a date label — and a richer baked
// status (partial/modified) wins over a plain overlay "completed". An explicit
// overlay `false` (the athlete just un-marked it) demotes a manual completion —
// the row is being deleted server-side — but never a device-recorded one.
export function effectiveStatus(session, completions, todayIso) {
  const overlay = completions?.[session.id];
  const bakedExecuted = isExecuted(session.status);
  let done = bakedExecuted || session.execution?.executed === true || overlay === true;
  if (overlay === false && session.execution?.provenance !== "garmin_matched") done = false;
  if (done) return bakedExecuted ? session.status : "completed";
  if (!todayIso || !session.date) return session.status;
  if (session.date === todayIso) return "today";
  return session.date < todayIso ? "missed" : "planned"; // ISO dates compare lexically
}

// Fold the live completion overlay AND the viewing date into a plan's
// date-relative fields, once, at the data boundary — so every component reads
// session.status / plan.today without re-deriving. Pass `todayIso` (the day the
// page states) to recompute an un-marked session's label; omit it to keep the
// baked snapshot values. The week shown stays the server's `current_week`, the
// athlete's present ISO week, with or without a stored row: the client never
// moves on to a later week. A day that crosses into a new week refetches
// (App.svelte's midnight check), which brings that week.
export function mergePlanCompletions(plan, completions, todayIso) {
  if (!plan) return plan;
  // Every session the payload carries: the week's, and Today's sessions after today (`upcoming`, the next
  // session among them), so a session ticked ahead of its day leaves Coming up at once.
  const merged = (s) => ({ ...s, status: effectiveStatus(s, completions, todayIso) });
  const out = {
    ...plan,
    weeks: (plan.weeks ?? []).map((w) => ({ ...w, sessions: (w.sessions ?? []).map(merged) })),
  };
  if (plan.upcoming) out.upcoming = plan.upcoming.map(merged);
  if (plan.next_session) out.next_session = merged(plan.next_session);
  if (!todayIso) return out;
  out.today = todayIso;
  return out;
}

// Day-level completion status for the week strip, folding a day's sessions into
// one verdict. A day can mix outcomes — a completed swim beside a not-done
// strength session — so "partial" exists to keep an honest day from reading as a
// flat "missed" (which silently contradicts the per-session Calendar view).
// Precedence: rest → done (all completed) → partial (some done, some missed, or one
// done only in part) → modified (all done, one other than planned) →
// missed (none done, some missed) → pending (in progress / only upcoming).
export function dayStatus(sessions) {
  const ss = sessions ?? [];
  if (ss.length === 0) return "rest";
  // A day done in part is partial, never "done": a session the athlete cut short says so on its row.
  if (ss.every((s) => isExecuted(s.status))) {
    if (ss.some((s) => s.status === "partial")) return "partial";
    // Done, but not as planned: its own mark, never a plain tick.
    if (ss.some((s) => s.status === "modified")) return "modified";
    return "done";
  }
  const anyDone = ss.some((s) => isExecuted(s.status));
  const anyMissed = ss.some((s) => s.status === "missed");
  if (anyDone && anyMissed) return "partial";
  if (anyMissed) return "missed";
  return "pending";
}


// A set's outcome → the colour token its dot is drawn in, on every set table: a rep's or a bout's
// (SetTableCompare, SwimReportTable, EffortTable) and a strength set's (SetDots, which adds the live
// log's `adjusted`, `skipped` and `pending`).
export function outcomeTone(outcome) {
  switch (outcome) {
    case "on_target":
      return "var(--done)";
    case "under":
    case "over":
    case "adjusted": // a strength set off its prescription both ways (dose and load)
      return "var(--partial)";
    case "missed":
    case "skipped":
      return "var(--missed)";
    case "not_reached":
      // A graded protocol's rungs above its stop criterion: prescribed,
      // unexecuted, and NOT a failure — the protocol said stop. Pending-grey,
      // deliberately not the missed red.
    case "pending": // a strength set not logged yet
      return "var(--pending-bar)";
    default: // "extra" — beyond plan, neutral
      return "var(--ink-3)";
  }
}

// What "done" counts in every "N of M done" (Today's day, the week meter, the Week screen's
// "Sessions done"): the sessions done as planned. Partial and modified ones are executed
// (`isExecuted`) but said apart, on their rows and beside the count.
export const doneAsPlanned = (session) => session.status === "completed";

// Per-week completion stats from its sessions (rest days carry no session).
// Reads session.status directly — mergedPlan (App.svelte) has already folded
// in any live completion overlay before the week data reaches this function.
export function weekCompletion(week) {
  const ss = week?.sessions ?? [];
  return { done: ss.filter(doneAsPlanned).length, total: ss.length };
}

/** A session's status in words, with the mark its row draws and the tone its tag takes (the word
 *  says it, never the colour alone, UX-009 and UX-014). One vocabulary for Week's rows, Session's
 *  tag and Today's "N of M done": Done, To do, Planned. */
const STATUS = {
  completed: { label: "Done", mark: "done", tone: "done" },
  partial: { label: "Partial", mark: "partial", tone: "partial" },
  modified: { label: "Modified", mark: "modified", tone: "partial" },
  missed: { label: "Missed", mark: "missed", tone: "missed" },
  today: { label: "To do", mark: "todo", tone: "neutral" },
  planned: { label: "Planned", mark: "planned", tone: "neutral" },
};

/** A session's state on its row: a mark and a word. */
export function sessionState(session) {
  const { mark, label } = STATUS[session?.status] ?? STATUS.planned;
  return { mark, label };
}

/** A session's status as a tag: its word and its tone; a strength log in progress says its count. */
export function statusTag(status, logging = null) {
  if (logging) return { label: `Logging, ${logging.logged} of ${count(logging.planned, "set")}`, tone: "partial" };
  const { label, tone } = STATUS[status] ?? STATUS.planned;
  return { label, tone };
}
