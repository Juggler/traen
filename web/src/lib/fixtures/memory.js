// Memory's payload (`/api/memory`) for the tests, made-up words only: most groups, entries that name each other, closed
// ones, and a kind no group knows.
const entry = (id, kind, title, more = {}) => ({
  id, kind, title, body: null, state: null, in_use: true, on: null, until: null, fields: [], measures: [], activity: null,
  answers: [], changed: { on: "2026-11-20", author: "Your Claude", reason: "", version: 1 }, ...more });
const field = (label, text, items = []) => ({ label, text, items });

export const fullMemory = () => ({
  generated_at: "2026-11-25T09:00:00Z", today: "2026-11-25", thresholds_note: null,
  entries: [
    entry("i_goal", "goal", "Half-distance triathlon", { body: "Under 5 h.", state: "Priority A", on: "2027-06-13",
      measures: [{ label: "FTP", then: "268 W", then_note: null, then_on: "2026-11-12", today: "272 W", today_on: "2026-11-20" }] }),
    entry("i_race", "goal", "Spring race", { state: "Done", in_use: false, on: "2026-05-29", activity: "1955",
      fields: [field("Official time", "4:36:12")] }),
    entry("i_height", "stated_value", "Height: 180 cm", { on: "2026-11-02", fields: [field("States", "Height 180 cm")] }),
    entry("i_cord", "profile", "Swim cord", { state: "Equipment" }),
    entry("i_bands", "profile", "Resistance bands", { state: "Ended", in_use: false, body: "Two of them, one torn.",
      fields: [field("Type", "Equipment")] }),
    entry("i_rule", "rule", "No downhill run repeats", { body: "Flat or uphill only.",
      fields: [field("Why", "The calf went tight."), field("Set by", "Clinician"), field("Rests on", null, ["i_f1", "i_gone"])],
      changed: { on: "2026-11-21", author: "In-app coach", reason: "The review moved.", version: 3 } }),
    entry("i_f1", "fact", "The calf is fine on the flat.", { on: "2026-11-20", body: "Said after the long run." }),
    entry("i_f2", "fact", "I swim before work.", { on: "2026-11-18" }),
    entry("i_f3", "fact", "Give me the numbers first.", { on: "2026-11-12" }),
    entry("i_f4", "fact", "The pool is closed on Sundays.", { on: "2026-11-02" }),
    entry("i_f5", "fact", "I can train eight hours.", { on: "2026-06-08", state: "Superseded", in_use: false,
      fields: [field("Replaced by", null, ["i_f1"])] }),
    entry("i_note", "note", "Kit for a hot race", { body: `${"Bottles on the frame. ".repeat(20)}Ice in the Süit <b>now</b>.`,
      fields: [field("Mentions", null, ["i_goal"])] }),
    entry("i_new", "of_a_new_kind", "Something new"),
    entry("wake_a", "wake_up", "Does Saturday's long run stand after Wednesday?", { on: "2026-11-28", changed: null,
      fields: [field("Sooner", "After “Threshold 4 x 8 min”"), field("You hear back", "Yes, your coach said it would look"),
        field("Set", "Mon 23 Nov")] }),
    entry("wake_b", "wake_up", "Is the new bike position kept up?", { state: "Followed up", in_use: false, on: "2026-11-19",
      until: "2026-11-19", changed: null, fields: [field("You hear back", "If it changes your plan or asks you something"),
        field("Set", "Mon 9 Nov"), field("Latest day", "Fri 20 Nov")] }),
    entry("q_1", "check_in", "How is the calf?", { on: "2026-11-10", until: "2026-11-30", changed: null,
      answers: Array.from({ length: 9 }, (_, i) => ({ on: `2026-11-${20 - i}`, text: String(i) })) }),
    entry("o_1", "second_opinion", "A training block", { body: "1 problem raised, 1 other way to do it", state: "1 not answered",
      on: "2026-11-23", until: "2026-12-20", changed: null,
      fields: [field("Problem raised", "Two hard runs in week 2"), field("Watch for", "Morning stiffness, by Wed 9 Dec"),
        field("Your coach", "Kept the plan: The rule ended."), field("Another way", "Threshold before VO2max"),
        field("Your coach", "No answer yet"), field("Read by", "An AI model that had not seen the conversation. It can be wrong.")] }),
  ],
  changes: [
    { on: "2026-11-21", author: "In-app coach", item_id: "i_rule", label: "No downhill run repeats", reason: "The review moved.",
      created: false, withdrawn: false, fields: [{ field: "Review", before: "Wed 25 Nov", after: null }] },
    ...Array.from({ length: 4 }, (_, i) => ({ on: "2026-11-20", author: "Your Claude", item_id: `i_f${i + 1}`, label: `Fact ${i + 1}`,
      reason: "New.", created: true, withdrawn: false, fields: [] })),
  ],
  changes_total: 60,
});
