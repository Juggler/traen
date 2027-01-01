// Words the screens share (DESIGN.md, Copy): a sport's one name, a count that agrees with its
// noun, a phrase as a sentence, a name inside one, a plan title and its notes as the athlete reads
// them, a week's role and a target in words.

// One name per sport on every screen (m003 TASK-010): the bike is "Bike" everywhere.
export const SPORT_LABEL = { run: "Run", bike: "Bike", swim: "Swim", strength: "Strength", other: "Session" };

const DOING = { swim: "swimming", bike: "cycling", run: "running", strength: "strength work", other: "other training" };
/** What the athlete can't do while these sports are closed to them: "No swimming", "No swimming, cycling or running". */
export function noneOf(sports) {
  const words = sports.map((sport) => DOING[sport]);
  return `No ${words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} or ${words.at(-1)}`}`;
}

/** "1 session", "3 sessions" (the copy rules' count rule): the noun agrees with its number. */
export function count(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** Text whose numbers keep what they count on their line: "4 reps", "268 W" and "12 Nov" never break in two. */
export function unbroken(text) {
  return String(text ?? "").replace(/(\d) (?=\S)/gu, "$1\u00a0");
}

/** A word or label with its first letter capitalised: "flow" reads "Flow", "not reached" "Not reached". */
export function capitalised(text) {
  const t = String(text ?? "");
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}

// A source the coach cites for itself: an item's id or a rule's number, with or without its kind before it.
const SOURCE = "(?:(?:facts?|episodes?|rules?|hypothes[ei]s|phases?|goals?|weeks?|notes?|reviews?|tests?)\\s+)?(?:i_[a-z0-9]+|R\\d{1,3})";
const SOURCES = new RegExp(`\\s*\\(${SOURCE}(?:\\s*(?:,|;|&|and)\\s*${SOURCE})*\\)`, "giu");

/**
 * Text the athlete's Claude wrote, without the sources it cites for its own tools: "R37
 * (i_3660alfntw4v) runs" reads "R37 runs", "(facts i_g2, i_fo)" and "(R19)" go, and "fact i_g2 says" reads
 * "fact says". The athlete reads the words; the ids are Claude's handles (the redesign of 2026-12-02: three
 * reviewers flagged them as noise; the phone review of 12-27 read them in the Calendar's week).
 */
export function withoutIds(text) {
  return String(text ?? "").replace(SOURCES, "").replace(/\s+\bi_[a-z0-9]+\b/giu, "");
}

/** A rule's name without the coach's number for it: "R4 · No hills" reads "No hills". */
export const ruleName = (title) => capitalised(withoutIds(title).replace(/^R\d{1,3}\s*[·:–—-]\s*/u, ""));

/** A phrase as a sentence: "build aerobic endurance" reads "Build aerobic endurance." */
export function asLine(text) {
  const t = withoutIds(text).trim();
  if (!t) return "";
  const s = t.charAt(0).toUpperCase() + t.slice(1);
  return /[.!?]$/.test(s) ? s : `${s}.`;
}

/**
 * Notes as paragraphs, each shaped as a purpose is (`asLine`): capitalised, ending in a full stop.
 * A paragraph is split off by a blank line; a line inside one stays.
 */
export function noteParagraphs(text) {
  return String(text ?? "").split(/\n\s*\n/u).map((p) => p.trim()).filter(Boolean).map(asLine);
}

/** A name inside a sentence: "Main set" reads "main set"; "FTP test" keeps its capitals. */
export function inSentence(name) {
  return /^[A-Z][a-z]/.test(name ?? "") ? name[0].toLowerCase() + name.slice(1) : (name ?? "");
}

/** A target in words: "245 W (98% FTP)" when it resolves, the relative target ("Z2") when not. */
export function targetWords(target) {
  if (!target) return null;
  return target.is_relative ? target.relative : `${target.value} ${target.unit} (${target.relative})`;
}

// Plan codenames ("D03 AM — Rotation & Connection") are authoring-internal camp/day
// numbering; the athlete-facing UI shows the clean title. The AM/PM half already
// renders in the caption (session.part), and redundant "(~10 min)" suffixes
// duplicate the duration metric shown beside every title.
export function displayTitle(title) {
  if (!title) return "";
  let t = title.replace(/^[A-Z]{0,3}\d{1,3}\s*(?:AM|PM)?\s*[—–-]\s*/u, "");
  t = t.replace(/\s*\(~?\d+(?:\.\d+)?\s*min\)\s*$/iu, "");
  return t.trim() || title;
}

/**
 * A session's title for a one-line row: its name, and for a strength session what it holds apart, so a narrow row
 * cuts neither: "Strength A - squat, bench and pull-ups" is `{ name: "Strength A", holds: "Squat, bench and
 * pull-ups" }`. `holds` is null for a title that names no exercises after a dash or a colon, and for every other sport.
 */
export function rowTitle(session) {
  const title = displayTitle(session?.title);
  const parts = session?.sport === "strength" ? /^(.+?)(?:\s+[-–—]\s+|:\s+)(.+)$/u.exec(title) : null;
  return parts ? { name: parts[1], holds: capitalised(parts[2]) } : { name: title, holds: null };
}

// Athlete-facing plan notes: strip internal file references the authoring side
// appends ("Full detail: camp/D03-AM-Swim.md").
export function athleteNotes(description) {
  if (!description) return "";
  return description
    .replace(/\s*Full detail:\s*\S+\.md\.?\s*$/iu, "")
    .trim();
}

// A week's role from the plan (the `week` item, `WeekRoleView`), as its tag says it.
export const WEEK_ROLE = { step: "Step", hold: "Hold", unload: "Unload", taper: "Taper", off: "Off week" };

/** A week's role as the Plan screen's tag says it, "No role" for a week without one. */
export function roleLabel(role) {
  return WEEK_ROLE[role] ?? "No role";
}
