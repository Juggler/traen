// The colour palettes tokens.css declares, one `:root[data-palette="…"]` block each, in its order; the
// first is the default, which the screens wear with no attribute set (D283). `?palette=<name>` in the
// address tries another in this browser and keeps it, until `?palette=` (or a name that is no palette)
// clears it. main.js wears the palette before the app mounts, so no screen paints in another's colours
// first. A new palette is a block in tokens.css and its name here; palette.test.js holds the two equal.
export const PALETTES = ["mediterranean", "classic"];

const KEY = "traen.palette";

/** The palette to wear: the one `search` asks for, else the one `storage` keeps, else the default. */
export function choosePalette(search, storage) {
  const asked = new URLSearchParams(search).get("palette");
  let kept = null;
  try {
    if (PALETTES.includes(asked)) storage?.setItem(KEY, asked);
    else if (asked !== null) storage?.removeItem(KEY);
    kept = storage?.getItem(KEY) ?? null;
  } catch { /* storage refused: a palette asked for still holds for this page */ }
  if (PALETTES.includes(asked)) return asked;
  return asked === null && PALETTES.includes(kept) ? kept : PALETTES[0];
}

/**
 * Wear the chosen palette on `doc`'s root, and give the browser's own chrome (the theme-color a phone
 * paints its status bar in) that palette's page colour, read from its token. Returns the palette's name.
 */
export function wearPalette(doc = document, search = globalThis.location?.search ?? "") {
  let storage = null;
  try { storage = globalThis.localStorage ?? null; } catch { /* storage refused: the default, or the one asked for */ }
  const palette = choosePalette(search, storage);
  doc.documentElement.dataset.palette = palette;
  const page = getComputedStyle(doc.documentElement).getPropertyValue("--app-bg").trim();
  const meta = doc.querySelector('meta[name="theme-color"]');
  if (meta && page) meta.setAttribute("content", page);
  return palette;
}
