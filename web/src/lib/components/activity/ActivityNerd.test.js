import { describe, expect, it } from "vitest";
import { render } from "svelte/server";
import ActivityNerd from "./ActivityNerd.svelte";

// Three headline fields are objects (traen/schemas/activity_detail.py: hr_provenance,
// grade_context, hr_dropout); the rest are numbers and strings. Synthetic values.
const PAYLOAD = {
  key: "1234567890", sport: "run", estimated_load: false, anomalies: [],
  headline: {
    avg_hr: 151,
    te_label: "AEROBIC_BASE",
    hr_provenance: { source: "chest_strap", trusted: true },
  },
};

describe("the Nerd view", () => {
  it("an object headline field renders as JSON, never [object Object]", () => {
    const html = render(ActivityNerd, { props: { payload: PAYLOAD } }).body;
    expect(html).not.toContain("[object Object]");
    expect(html.replaceAll("&quot;", '"')).toContain('{"source":"chest_strap","trusted":true}');
    expect(html).toContain(">151<");
    expect(html).toContain(">AEROBIC_BASE<");
  });
});
