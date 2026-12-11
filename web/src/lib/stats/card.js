// What a Stats card takes from its payload (traen/schemas/dashboard.py): whether a view is a card at
// all, the option its chips have chosen, which chips can choose from there, the range it shows, and
// what the option says at that range. The number, the sentence and the plot all sit on the option,
// per range, so they follow the chips together and none of it is derived here.

/** Whether a view has the card shape. A snapshot an older server wrote, or a client expects, has none. */
export function isCard(view) {
  return Array.isArray(view?.options) && view.options.length > 0;
}

/** The ids of a snapshot's cards. */
export function cardViews(snap) {
  return new Set(Object.entries(snap?.views ?? {}).filter(([, view]) => isCard(view)).map(([id]) => id));
}

/**
 * Whether Stats can draw a snapshot. One of the old shape, from a server not yet deployed, holds views
 * with no options: the screen treats it as not loaded until a refresh brings the new one.
 */
export function drawable(snap) {
  return !!snap && Object.values(snap.views ?? {}).every(isCard);
}

/**
 * The option the picks choose: one chip a row (`picks`, by row key). Picks that name no option (a
 * refresh took one away) keep as many rows as they can, the first rows first; with none, the first
 * option, the one the card opens on.
 */
export function chosenOption(view, picks) {
  const rows = (view.rows ?? []).map((row) => row.key);
  for (let kept = rows.length; kept > 0; kept -= 1) {
    const found = view.options.find((o) => rows.slice(0, kept).every((key) => o.chips?.[key] === picks?.[key]));
    if (found) return found;
  }
  return view.options[0];
}

/**
 * Each row's chips from `option`: a chip whose combination with the option's other chips has no
 * option is disabled, drawn where it always is so the row never moves, with the reason a pointer reads
 * on it ("Not with Km").
 */
export function chipRows(view, option) {
  const rows = view.rows ?? [];
  const labelOf = (row) => row.chips.find((chip) => chip.key === option.chips?.[row.key])?.label;
  return rows.map((row) => {
    const others = rows.filter((other) => other.key !== row.key).map(labelOf).filter(Boolean);
    return {
      key: row.key,
      label: row.label,
      value: option.chips?.[row.key],
      chips: row.chips.map((chip) => {
        const disabled = !view.options.some((o) => o.chips?.[row.key] === chip.key
          && Object.entries(option.chips ?? {}).every(([key, value]) => key === row.key || o.chips?.[key] === value));
        return {
          id: chip.key,
          label: chip.label,
          disabled,
          reason: disabled ? (others.length ? `Not with ${others.join(" and ")}` : "Nothing to show") : undefined,
        };
      }),
    };
  });
}

/**
 * The chips as a card wide enough sets them beside its title and figure (DESIGN.md, "Desktop"): at most
 * two lines, so they stand no taller than the title and figure. With two rows of chips the first takes a
 * line of its own and the second shares the last with the ranges; with one, it shares its line with the
 * ranges. Each line is a list of rows; `ranges` says whether the last line ends with the range row. A
 * narrower card ignores the lines and wraps the rows as one flow (ReelCard.svelte).
 */
export function chipLines(rows, ranges = false) {
  const lines = rows.length > 1 ? [rows.slice(0, 1), rows.slice(1)] : [rows];
  return lines.filter((line, i) => line.length || (ranges && i === lines.length - 1));
}

/** The range a card shows: the one chosen while it is offered, else the one it opens on; none with no row. */
export function chosenRange(view, key) {
  const ranges = view.ranges ?? [];
  return ranges.find((r) => r.key === key) ?? ranges.find((r) => r.key === view.default_range) ?? null;
}

/** What an option says at a range: its number, unit, caption and sentence. */
export function optionText(option, range) {
  return (range && option.by_range?.[range.key]) || option;
}

// Each card's chosen chips and range, for as long as the app is open: opening an activity from a card
// and coming back mounts Stats anew.
const chosen = new Map();

/** What a card last chose: its picks, one chip a row, and its range key; empty until it chooses. */
export function rememberedChoice(id) {
  return chosen.get(id) ?? { picks: {}, range: null };
}

/** Remember what a card chose. */
export function rememberChoice(id, choice) {
  chosen.set(id, { picks: { ...(choice.picks ?? {}) }, range: choice.range ?? null });
}
