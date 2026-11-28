import { describe, expect, it } from "vitest";

import { IMAGES, photoFor } from "./photos.js";

const sportOf = (id) => IMAGES.find((image) => image.id === id)?.sport;
const WINTRY = /winter|frost|snow|cold/;
const wintry = (id) => {
  const image = IMAGES.find((i) => i.id === id);
  return WINTRY.test(image.id) || image.tags.some((tag) => WINTRY.test(tag));
};

describe("photoFor (m003 ARCH-009, TEST-003)", () => {
  it("gives the same session the same photo every time", () => {
    const first = photoFor({ key: "s_galeasyrn0", sport: "run", workoutType: "easy" });
    expect(first).not.toBeNull();
    expect(photoFor({ key: "s_galeasyrn0", sport: "run", workoutType: "easy" })).toEqual(first);
  });

  it("varies across sessions of one kind", () => {
    const ids = new Set(Array.from({ length: 40 }, (_, i) => photoFor({ key: `s_run${i}`, sport: "run" }).id));
    expect(ids.size).toBeGreaterThan(3);
  });

  it("respects the sport", () => {
    for (const sport of ["run", "bike", "swim", "strength"]) {
      for (let i = 0; i < 20; i += 1) {
        expect(sportOf(photoFor({ key: `k${i}`, sport }).id)).toBe(sport);
      }
    }
  });

  it("puts a pool swim in a pool", () => {
    for (let i = 0; i < 20; i += 1) {
      expect(photoFor({ key: `p${i}`, sport: "swim" }).id).not.toMatch(/open-water|wetsuit/);
      expect(photoFor({ key: `p${i}`, sport: "swim", workoutType: "threshold_css" }).id).not.toMatch(/open-water|wetsuit/);
    }
  });

  it("narrows by workout type when a photo fits", () => {
    expect(photoFor({ key: "s1", sport: "run", workoutType: "vo2max" }).id).toMatch(/track|intervals/);
    expect(photoFor({ key: "s1", sport: "run", workoutType: "long" }).id).toBe("run-coastal-long-run");
  });

  it("gives the session card's tall crop a portrait photo, in every sport", () => {
    const tall = (id) => IMAGES.find((image) => image.id === id).h800 > 800;
    for (const sport of ["run", "bike", "swim", "strength"]) {
      for (let i = 0; i < 20; i += 1) {
        const photo = photoFor({ key: `t${i}`, sport, shape: "tall" });
        expect(sportOf(photo.id)).toBe(sport);
        expect(tall(photo.id)).toBe(true);
        expect(photo.height).toBeGreaterThan(photo.width);
        // Every other place keeps the landscape photos.
        expect(tall(photoFor({ key: `t${i}`, sport }).id)).toBe(false);
      }
    }
  });

  it("matches a tall photo to the session's type, nearest type first", () => {
    const tallFor = (sport, workoutType, key = "s1") => photoFor({ key, sport, workoutType, shape: "tall" }).id;
    expect(tallFor("run", "threshold")).toBe("run-threshold-track-female");
    expect(tallFor("run", "speed")).toBe("run-sprint-track-male");
    expect(tallFor("run", "hills")).toBe("run-hills-trail-female");
    expect(tallFor("bike", "threshold")).toBe("bike-threshold-trainer-female");
    expect(tallFor("bike", "sweet_spot")).toBe("bike-tempo-coastal-male"); // no sweet-spot photo: tempo is nearest
    expect(tallFor("bike", "over_under")).toBe("bike-threshold-trainer-female");
    expect(tallFor("swim", "drill")).toBe("swim-technique-kick-female");
    expect(tallFor("swim", "threshold_css")).toBe("swim-threshold-pool-female");
    expect(tallFor("strength", "lower")).toBe("strength-lower-body-female");
    for (let i = 0; i < 20; i += 1) {
      expect(tallFor("run", "easy", `e${i}`)).toMatch(/^run-(endurance|recovery)-/);
      expect(tallFor("strength", "mobility", `m${i}`)).toMatch(/mobility|yoga/);
    }
  });

  it("puts a planned open-water swim in open water without being told", () => {
    for (const shape of ["tall", "wide"]) {
      for (let i = 0; i < 10; i += 1) {
        expect(photoFor({ key: `ow${i}`, sport: "swim", workoutType: "open_water", shape }).id).toMatch(/open-water|wetsuit/);
      }
    }
  });

  it("draws only on pictures a screen can show: no close-up, no kit flat-lay (WP26)", () => {
    expect(IMAGES.filter((image) => /detail|^prep-/.test(image.id))).toEqual([]);
    // The preparation pictures left all show strength or recovery, so each sits in a sport's pool.
    for (const image of IMAGES.filter((i) => i.category === "preparation")) expect(image.sport).toBe("strength");
  });

  it("falls back from the sport to a venue or landscape, then to none", () => {
    const other = photoFor({ key: "s_other", sport: "other" });
    expect(IMAGES.find((image) => image.id === other.id).category).toBe("environment");
    const noSport = IMAGES.filter((image) => image.sport !== "swim");
    expect(sportOf(photoFor({ key: "x", sport: "swim" }, noSport).id)).toBeNull();
    expect(photoFor({ key: "x", sport: "swim" }, [])).toBeNull();
    expect(photoFor({ sport: "run" })).toBeNull();
  });

  it("gives a rest day a quiet landscape, not a venue that implies a session", () => {
    const days = Array.from({ length: 30 }, (_, i) => photoFor({ key: `2026-10-${String(i + 1).padStart(2, "0")}`, rest: true }));
    const ids = new Set(days.map((photo) => photo.id));
    expect(ids.size).toBeGreaterThan(1);
    for (const id of ids) expect(id).toMatch(/^nature-(lake-morning|pine-running-path|coastal-path|rolling-hill-trail)$/);
  });

  it("keeps winter out of April to October, and lets it back from November to March", () => {
    expect(IMAGES.filter((image) => wintry(image.id)).length).toBeGreaterThan(0); // the library has some
    const subjects = (month) => Array.from({ length: 40 }, (_, i) => [
      { key: `s${i}`, sport: "run", workoutType: "easy", month }, { key: `b${i}`, sport: "bike", month },
      { key: `x${i}`, sport: "other", month }, { key: `2026-0${(i % 9) + 1}-01`, rest: true, month },
    ]).flat();
    for (const month of [4, 5, 6, 7, 8, 9, 10]) {
      expect(subjects(month).map((s) => photoFor(s).id).filter(wintry)).toEqual([]);
    }
    for (const month of [11, 12, 1, 2, 3]) {
      expect(subjects(month).map((s) => photoFor(s).id).some(wintry)).toBe(true);
    }
    // Without a month, nothing changes: the same session gets the photo it always had.
    const easy = { key: "s_fixlongtitl", sport: "run", workoutType: "easy" };
    expect(wintry(photoFor(easy).id)).toBe(true);
    expect(photoFor({ ...easy, month: 1 })).toEqual(photoFor(easy));
    expect(wintry(photoFor({ ...easy, month: 10 }).id)).toBe(false);
  });

  it("falls back as before when the season leaves a pool empty", () => {
    const winterRun = IMAGES.find((image) => image.id === "run-winter-gravel");
    const winterLane = IMAGES.find((image) => image.id === "nature-winter-gravel-lane");
    const coast = IMAGES.find((image) => image.id === "nature-coastal-path");
    expect(photoFor({ key: "s1", sport: "run", month: 7 }, [winterRun, winterLane, coast]).id).toBe("nature-coastal-path");
    expect(photoFor({ key: "s1", sport: "run", month: 7 }, [winterRun, winterLane])).toBeNull();
    expect(photoFor({ key: "s1", sport: "run", month: 12 }, [winterRun, winterLane, coast]).id).toBe("run-winter-gravel");
  });

  it("never returns a photo with neither alt text nor the decorative flag", () => {
    const undescribed = IMAGES.filter((image) => image.sport === "run").map((image) => ({ ...image, alt: "" }));
    expect(photoFor({ key: "u", sport: "run" }, undescribed)).toBeNull();
    const decorative = [{ ...undescribed[0], decorative: true }];
    expect(photoFor({ key: "u", sport: "run" }, decorative)).toMatchObject({ decorative: true, alt: "" });
  });

  it("offers AVIF at three widths, WebP at two, and an 800 px WebP fallback with its size", () => {
    const photo = photoFor({ key: "s_galsweetp1", sport: "bike", workoutType: "sweet_spot" });
    expect(photo.avif.split(", ")).toHaveLength(3);
    expect(photo.webp.split(", ")).toHaveLength(2);
    expect(photo.avif).toMatch(/ 480w, .* 800w, .* 1200w$/);
    expect(photo.src).toMatch(/-800\.webp/);
    expect([photo.width, photo.height]).toEqual([800, 533]);
  });
});
