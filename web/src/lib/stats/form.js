// The load chart's TSB bands, as the bars wear them: the server names each past day's band and every
// band's range and words (traen/analytics/estimate_labels.py, TSB_BANDS: Joe Friel's coaching edges,
// E-S195); this maps a band to its colour on the diverging scale in tokens.css. A day without a band
// (a drafted day, or no TSB) has none: the chart draws it in the planned grey.

const TONES = {
  far_below: "var(--tsb-far-below)",
  below: "var(--tsb-below)",
  near: "var(--tsb-near)",
  above: "var(--tsb-above)",
  far_above: "var(--tsb-far-above)",
};

/** A band's colour, or null for a day the server banded none. */
export function bandTone(band) {
  return TONES[band] ?? null;
}
