// The load chart's TSB bands take their colours on one diverging scale (tokens.css), from the band the
// server names (estimate_labels.TSB_BANDS, E-S195); a day it banded none (a drafted day) has none.
import { describe, expect, it } from "vitest";
import { bandTone } from "./form.js";

describe("bandTone", () => {
  it("gives each band the server names its colour on the scale", () => {
    expect(["far_below", "below", "near", "above", "far_above"].map(bandTone)).toEqual([
      "var(--tsb-far-below)", "var(--tsb-below)", "var(--tsb-near)", "var(--tsb-above)", "var(--tsb-far-above)",
    ]);
  });

  it("gives a day without a band none", () => {
    expect(bandTone(null)).toBeNull();
    expect(bandTone(undefined)).toBeNull();
  });
});
