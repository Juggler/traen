// Photo selection for the redesign (m003 ARCH-009): one photo per session or activity,
// chosen from the bundled photo index (web/src/lib/images/photos.json, written by
// scripts/images/renditions.py) by the sport and the context the data carries.
//
// The same session always gets the same photo: candidates are sorted by id and picked by a
// stable hash of the session's or activity's key. A context rule narrows the candidates
// only when something is left to pick. The fallbacks run from the sport, to a venue or
// landscape photo, to none, and a screen without a photo still holds its composition
// (UX-005). A photo with neither alt text nor `decorative: true` is never returned.
//
// The library holds landscape photos (3:2) and portrait session photos (2:3, one per sport
// and session type). The session card's photo is a tall column, so it asks for `shape:
// "tall"` and gets a portrait one; every other place keeps the landscape photos.
//
// The index carries no rendition list: each image's renditions are read from the built files'
// names ("<id>-<width>.<format>"), which keeps about 35 KB out of every first load (ARCH-017).

import index from "./images/photos.json";
import { fnv1a } from "./hash.js";

/** Every rendition's built URL, keyed by its file name. */
const URLS = Object.fromEntries(
  Object.entries(
    import.meta.glob("./images/*.{avif,webp}", { eager: true, query: "?url", import: "default" }),
  ).map(([path, url]) => [path.slice(path.lastIndexOf("/") + 1), url]),
);

/** Each image's renditions, narrowest first, from the file names. */
const RENDITIONS = {};
for (const file of Object.keys(URLS)) {
  const match = /^(.+)-(\d+)\.(avif|webp)$/.exec(file);
  if (match) (RENDITIONS[match[1]] ??= []).push({ file, width: Number(match[2]), format: match[3] });
}
for (const list of Object.values(RENDITIONS)) list.sort((a, b) => a.width - b.width);

export const IMAGES = index.images;

const SPORTS = new Set(["run", "bike", "swim", "strength"]);
const OPEN_WATER = ["open water", "wetsuit", "lake"];
/** A rest day's photo is a quiet place, never a venue or a road that implies a session. */
const REST = ["lake", "quiet", "coastal", "hill"];
/** A photo of winter, kept off the months outside November to March. */
const WINTER = ["winter", "frost", "snow", "cold"];
const NOT_WINTER = new Set([4, 5, 6, 7, 8, 9, 10]);

/**
 * Plan `workout_type` → words in the photos' ids and tags, per sport, nearest first: the first
 * word any candidate carries picks the photos, so a threshold run gets the threshold photo
 * where there is one and a track or interval photo where there is not. A type with no entry
 * (a test, a mixed session, bike skills) keeps the sport's photos.
 */
const WORKOUT_WORDS = {
  run: {
    easy: ["easy", "endurance"], long: ["long"], tempo: ["tempo"], fartlek: ["tempo", "intervals"],
    threshold: ["threshold", "intervals", "track"], vo2max: ["vo2max", "intervals", "track"],
    speed: ["sprint", "intervals", "track"], hills: ["hill"], recovery: ["recovery", "easy"],
    race_prep: ["threshold", "tempo"],
  },
  bike: {
    endurance: ["endurance"], recovery: ["recovery"], tempo: ["tempo"], sweet_spot: ["tempo", "threshold"],
    threshold: ["threshold", "tempo"], over_under: ["threshold", "tempo"], vo2max: ["vo2max", "intervals"],
    anaerobic: ["sprint", "intervals"], sprint: ["sprint", "intervals"], race_prep: ["threshold", "tempo"],
  },
  swim: {
    aerobic_endurance: ["endurance", "freestyle"], threshold_css: ["threshold", "intervals"],
    vo2_aerobic_power: ["vo2max", "intervals"], sprint_speed: ["sprint"], race_pace: ["tempo", "threshold"],
    recovery: ["recovery"], drill: ["technique", "kick"], open_water: ["open water"],
  },
  strength: {
    full_body: ["full body"], strength: ["full body"], hypertrophy: ["full body"], upper: ["upper body"],
    push: ["upper body"], pull: ["upper body"], lower: ["lower body"], power: ["lower body"],
    endurance: ["core"], mobility: ["mobility", "yoga"], rehab: ["mobility", "yoga"],
  },
};

/** A portrait photo: taller than wide (its height at 800 px wide is over 800). */
const portrait = (image) => image.h800 > 800;

function mentions(image, words) {
  return words.some((word) => image.id.includes(word.replace(/ /g, "-")) || image.tags.some((t) => t.includes(word)));
}

function described(image) {
  return image.decorative === true || (typeof image.alt === "string" && image.alt.trim() !== "");
}

function sources(image) {
  const renditions = RENDITIONS[image.id] ?? [];
  const set = (format) =>
    renditions
      .filter((r) => r.format === format)
      .map((r) => `${URLS[r.file]} ${r.width}w`)
      .join(", ");
  const fallback = renditions.find((r) => r.format === "webp" && r.width === 800) ?? renditions[0];
  const width = fallback?.width ?? 800;
  return {
    id: image.id,
    alt: image.decorative === true ? "" : image.alt,
    decorative: image.decorative === true,
    avif: set("avif"),
    webp: set("webp"),
    src: fallback ? URLS[fallback.file] : "",
    width,
    height: Math.round((image.h800 * width) / 800),
  };
}

/**
 * The photo for one session or day, or null.
 *
 * @param {{key: string, sport?: string, workoutType?: string, rest?: boolean, month?: number,
 *          shape?: "tall" | "wide"}} subject — `key` is the session id or the day; a swim whose
 *          `workoutType` is `open_water` gets an open-water photo, any other swim a pool one;
 *          `rest` asks for a quiet landscape, for a day with nothing planned; `month` (1–12) is
 *          the day's, and outside
 *          November to March it keeps out a photo whose id or tags say winter, frost, snow or
 *          cold. When that leaves a pool empty, the fallbacks run as without it. `shape` is the
 *          crop the photo fills: "tall" (the session card's column) prefers a portrait photo,
 *          "wide" (the default) a landscape one, and either takes the other when its sport has none.
 * @param {Array} [images] — the manifest's images (a parameter for tests).
 */
export function photoFor(subject, images = IMAGES) {
  if (!subject || !subject.key) return null;
  if (NOT_WINTER.has(subject.month)) images = images.filter((image) => !mentions(image, WINTER));
  const pools = [];
  if (SPORTS.has(subject.sport)) {
    let candidates = images.filter((image) => image.sport === subject.sport);
    const narrow = (keep) => {
      const next = candidates.filter(keep);
      if (next.length > 0) candidates = next;
    };
    narrow((image) => portrait(image) === (subject.shape === "tall"));
    if (subject.sport === "swim") {
      narrow((image) => mentions(image, OPEN_WATER) === (subject.workoutType === "open_water"));
    }
    for (const word of WORKOUT_WORDS[subject.sport]?.[subject.workoutType] ?? []) {
      const next = candidates.filter((image) => mentions(image, [word]));
      if (next.length > 0) {
        candidates = next;
        break;
      }
    }
    pools.push(candidates);
  }
  const scenery = images.filter((image) => image.sport === null && image.category === "environment");
  if (subject.rest) pools.push(scenery.filter((image) => mentions(image, REST)));
  pools.push(scenery);
  for (const pool of pools) {
    const usable = pool.filter(described).sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    if (usable.length > 0) return sources(usable[fnv1a(String(subject.key)) % usable.length]);
  }
  return null;
}
