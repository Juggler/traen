// Training zones on the screens: a zone's tone (one cool ramp, darker as the effort rises:
// wiki/ui-ux.md, non-negotiable 5) and the time-in-zone rows a planned-against-done chart draws
// (ZoneCompareBar).
//
// A row is one zone OF ONE ZONE SYSTEM (`metric`: power, heart_rate or pace): a session the
// app reads in two systems — a power-prescribed ride recorded without power, say — carries a
// power "Z2" and a heart-rate "Z2", and labelled by zone alone they read as one zone twice
// (bug hunt BH-25). So each row is keyed by its system and its zone, and when the rows span
// more than one system each label names its system.

const SYSTEM_LABELS = { power: "Power", heart_rate: "HR", pace: "Pace" };

/** The rows worth drawing (a planned or a done minute), each with a unique `key` and the
 * `label` it is shown under. */
export function zoneRows(zones = []) {
  const rows = zones.filter((z) => (z.planned_min ?? 0) > 0 || (z.actual_min ?? 0) > 0);
  const mixed = new Set(rows.map((z) => z.metric ?? "")).size > 1;
  return rows.map((z) => ({
    ...z,
    key: `${z.sport ?? ""}:${z.metric ?? ""}:${z.zone}`,
    label: mixed && SYSTEM_LABELS[z.metric] ? `${SYSTEM_LABELS[z.metric]} ${z.zone}` : z.zone,
  }));
}

// Zone label -> its palette token ("Z2" -> var(--z2), "Z5a" -> var(--z5));
// anything unzoned falls back to the muted ink token.
export function zoneTone(zone) {
  const n = String(zone ?? "").match(/\d/)?.[0];
  return n && n >= 1 && n <= 5 ? `var(--z${n})` : "var(--ink-3)";
}
