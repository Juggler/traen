// Words the screens share (wiki/ui-ux.md, Copy): a sport's one name, a count that agrees with its
// noun, a phrase as a sentence, a name inside one, a plan title and its notes as the athlete reads
// them, a week's role and a target in words.

// One name per sport on every screen (m003 TASK-010): the bike is "Bike" everywhere.
export const SPORT_LABEL = { run: "Run", bike: "Bike", swim: "Swim", strength: "Strength", other: "Session" };

/** "1 session", "3 sessions" (the copy rules' count rule): the noun agrees with its number. */
export function count(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** A word or label with its first letter capitalised: "flow" reads "Flow", "not reached" "Not reached". */
export function capitalised(text) {
  const t = String(text ?? "");
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}

/**
 * Text the athlete's Claude wrote, without the store's ids it cites for its own tools: "R37
 * (i_3660alfntw4v) runs" reads "R37 runs", "(facts i_g2, i_fo)" goes. The athlete reads the words; the
 * ids are Claude's handles (the redesign of 2026-12-02: three reviewers flagged them as noise).
 */
export function withoutIds(text) {
  return String(text ?? "").replace(/\s*\((?:facts?\s+)?i_[a-z0-9]+(?:\s*(?:,|and)\s*i_[a-z0-9]+)*\)/giu, "");
}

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
