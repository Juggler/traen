// Training zones on the screens: a zone's colour (the zone colours watches use: DESIGN.md,
// non-negotiable 5) and the time-in-zone rows a planned-against-done chart draws
// (ZoneCompareBar).
//
// A row is one zone OF ONE ZONE SYSTEM (`metric`: power, heart_rate or pace): a session the
// app reads in two systems — a power-prescribed ride recorded without power, say — carries a
// power "Z2" and a heart-rate "Z2", and labelled by zone alone they read as one zone twice
// (bug hunt BH-25). So each row is keyed by its system and its zone, and when the rows span
// more than one system each label names its system.

const SYSTEM_LABELS = { power: "Power", heart_rate: "HR", pace: "Pace" };

/** The rows worth drawing (a planned or a done minute, as the chart writes it: whole minutes, so a
 * 0.3 minute row read "– → 0"), each with a unique `key` and the `label` it is shown under. */
export function zoneRows(zones = []) {
  const rows = zones.filter((z) => minute(z.planned_min) || minute(z.actual_min));
  const mixed = new Set(rows.map((z) => z.metric ?? "")).size > 1;
  return rows.map((z) => ({
    ...z,
    key: `${z.sport ?? ""}:${z.metric ?? ""}:${z.zone}`,
    label: mixed && SYSTEM_LABELS[z.metric] ? `${SYSTEM_LABELS[z.metric]} ${z.zone}` : z.zone,
  }));
}

const minute = (v) => Math.round(v ?? 0) > 0;

/** Whether planned against done time in zone has anything to compare: a planned minute and a done
 * one. A plan with no zone time drew "Planned" over done minutes alone, and a session without its
 * recording drew a plan alone (production, 2026-12-02); both screens ask this (SessionDetail,
 * ActivityResult). */
export function comparesZones(zones = []) {
  const rows = zoneRows(zones);
  return rows.some((z) => minute(z.planned_min)) && rows.some((z) => minute(z.actual_min));
}

// Zone label -> its palette token, by intensity rank as the Profile's zone tables rank them
// (traen/pages/dashboard/profile.py; tests/traen/fixtures/zone_ranks.json holds both sides to the
// same ranks): Z5a and Z5b are Z5's red, and Friel's Z5c, Coggan's Z6 and Garmin's Z7 the sixth rank's
// plum. A swim's named bands take the rank of the band they sit at, read by name before digits:
// "VO2max" drew in Z2's tone until 2026-12-04; the swim's "Tempo" (D256) is Z3's. Anything unzoned
// is the muted ink.
const NAMED = { recovery: 1, endurance: 2, tempo: 3, threshold: 4, vo2max: 5, sprint: 6, z5c: 6 };

/** A zone's intensity rank, 1 to 6, or 0 for no zone. */
export function zoneRank(zone) {
  const text = String(zone ?? "").trim().toLowerCase();
  return Math.min(6, NAMED[text] ?? Number(text.match(/^z(\d)/)?.[1] ?? 0));
}

export function zoneTone(zone) {
  const rank = zoneRank(zone);
  return rank >= 1 ? `var(--z${rank})` : "var(--ink-3)";
}
