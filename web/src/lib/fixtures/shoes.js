// Shoes as traen/schemas/shoes.py serves them, for the shoe tests (test-only: nothing the app ships
// imports them). Synthetic.

/** Shoes as a run's options list them (`ShoeOption`). */
export const soft = { id: "a", name: "Soft pair", shoe_type: "max_cushion", word: "max-cushion shoe", retired: false };
export const grey = { id: "b", name: "Grey pair", shoe_type: "daily", word: "daily shoe", retired: false };
export const fast = { id: "c", name: "Fast pair", shoe_type: "race", word: "race shoe", retired: false };
// A retired shoe a recorded run can still name; it shares `fast`'s id, and no test lists both.
const old = { id: "c", name: "Old racer", shoe_type: "race", word: "race shoe", retired: true };

/** The server's warning on `soft`, past the distance the athlete set. */
export const WARNING = "Soft pair has reached 800 km, the limit you set.";

/** A planned run's shoe (`PlannedShoe`): the job's pick of `soft` by its rule, with its warning. */
export const planned = (over = {}) => ({
  session_id: "s_easy100042", shoe: soft, chosen_by: "job", rule_line: "Easy run → max-cushion shoe", prompt: null,
  warning: WARNING, options: [soft, grey], ...over,
});

/** A recorded run's shoe (`RecordedShoe`): `soft`, from its planned session and not confirmed. */
export const recorded = (over = {}) => ({
  activity_key: "7300000001", shoe: soft, source: "session_job", adds_nothing: false, warning: null,
  options: [soft, grey, old], ...over,
});
