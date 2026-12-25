// The Strength screen's words and order (`#/strength`), from `/api/strength` (traen/schemas/strength_page.py).
// Every number is the server's.
import { fetchJson } from "./api.js";
import { addDays, fmtDate } from "./dates.js";

/** The body parts, in the list's order, each a card. */
export const PARTS = [
  { id: "lower", label: "Lower body" }, { id: "upper", label: "Upper body" }, { id: "core", label: "Core" },
  { id: "other", label: "Other" },
];
/** An exercise done within this many days is listed; an earlier one is under its card's fold. */
export const RECENT_DAYS = 92;
/** An estimate is the last one, not today's, when nothing in this many days said more of it. */
const STALE_DAYS = 28;

/** The exercises as the list shows them: a card a body part, the ones with a rep max first, then the latest
 *  done, and those not done in three months apart. A body part with nothing is left out. */
export function partsOf(exercises, today) {
  const since = addDays(today, -RECENT_DAYS);
  return PARTS.map((part) => {
    const held = exercises.filter((e) => e.body_part === part.id);
    const rows = [...held.filter((e) => e.one), ...held.filter((e) => !e.one)];
    const recent = rows.filter((e) => e.sessions[0].date >= since);
    return { ...part, recent, earlier: rows.filter((e) => !recent.includes(e)) };
  }).filter((part) => part.recent.length || part.earlier.length);
}

/** An estimate to the whole unit, a lifted weight as it was: "118", "102.5". */
export const about = (load) => String(Math.round(load));
export const lifted = (load) => String(Math.round(load * 10) / 10);

/** "Tue 3 Dec", with its year when that is not today's. */
export const dayOf = (date, today) => fmtDate(date, { year: date.slice(0, 4) !== today.slice(0, 4) });

/** "likely 107–130": the estimate's 80 % range. */
export const range = (max) => `likely ${about(max.low)}–${about(max.high)}`;

const FROM = {
  tested: "from the max you lifted", stated: "from the reps you said were left",
  planned: "from the reps your plan asked you to leave",
};

/** Where the estimate comes from: "As of Tue 3 Dec, from the reps you said were left." */
export function basis(exercise, today) {
  const stale = exercise.est_on < addDays(today, -STALE_DAYS);
  const typed = exercise.est_from === "stated" && exercise.maxes.some((m) => m.date === exercise.est_on && m.reps > 1);
  return `${stale ? "Last estimate" : "As of"} ${dayOf(exercise.est_on, today)}, ${typed ? "from the set you typed in" : FROM[exercise.est_from]}.`;
}

/** Store a max the athlete typed in, and take one back. */
export const saveMax = (body) => fetchJson("/api/strength/maxes", {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
export const removeMax = (id) => fetchJson(`/api/strength/maxes/${id}`, { method: "DELETE" });
