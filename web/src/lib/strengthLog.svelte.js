// One strength session's log as the athlete fills it in: the sets, the clock, the rest that runs, and the queue that
// saves them. The exercise list (StrengthSetTable) and the one-set view over it (StrengthLive) are two views of the one
// log, so a set logged in either is logged in both and nothing is saved twice.
//
// Made while a component starts (its effects are that component's); `session` and `locked` are read as functions, since
// the page reads the session again after every save. The draft is a snapshot of the session it started from: a refetch
// must not overwrite what the athlete is typing.
import { onDestroy, untrack } from "svelte";
import {
  discardSessionTimer,
  interactions,
  saveStrengthCompletion,
  settleStrengthLog,
  startSessionTimer,
  stopSessionTimer,
  strengthRefused,
  takeRestoredSets,
  toggleCompletion,
} from "./interactions.svelte.js";
import { isExecuted } from "./status.js";
import {
  adoptRestoredSets,
  adoptUnsent,
  canRecord,
  commitTyped,
  confirmRound,
  createStrengthDraft,
  createStrengthSaveQueue,
  currentRound,
  exerciseKey,
  formStart,
  liveOrder,
  markStrengthDraftSaved,
  nextPendingExercise,
  nextRow,
  recordSet,
  repsLeftOf,
  repsLeftRow,
  restAfter,
  rowKey,
  rowsForExercise,
  serializeStrengthDraft,
  setsLeft,
  skipSet,
  stepAmount,
  stepLoad,
  strengthDraftIssues,
  strengthProgress,
  tickSet,
  undoSet,
  unsentOf,
} from "./strength.js";
import { keepPlace, readPlace } from "./strengthPlace.js";
import { elapsedMinutes, elapsedSeconds } from "./timer.js";

/** A second tap this soon after a set was logged is the same tap: the next set's button stands where it was. */
const DOUBLE_TAP_MS = 500;
/** A clock left running this long after the last set was forgotten: the session lasted until that set. A judgement, not a
 *  finding: what followed the last set unlogged is cut with it, and the athlete can type over the minutes. */
const FORGOTTEN_MS = 10 * 60_000;
/** How long a save that did not reach the server waits before each next try; the last goes on. */
const RETRY_MS = [5_000, 15_000, 45_000, 120_000];

const HELD = ["status", "actual_reps", "actual_seconds", "actual_load", "effort"];

export class StrengthLog {
  #session;
  #locked;
  #queue;
  #tries = 0;
  #left = false;     // the screen was left
  #retry = null;
  #loggedAt = 0;
  #performed = 0;    // how many sets were done at the last change
  #emptied = false;  // an Undo took the only set logged back
  #loggingAll = false;
  #beforeClock;      // the duration the clock took over from

  draft = $state();
  /** The exercise open in the list. */
  openKey = $state(null);
  saveState = $state("idle");
  starting = $state(false);
  /** Until the athlete types a duration the clock proposes it; from the first keystroke the number is theirs. */
  durationEdited = $state(false);
  now = $state(Date.now());

  // ── where the athlete is, kept in the browser (strengthPlace.js) ──
  cursor = $state(null);     // the set on the form, by its key
  typed = $state(null);      // what its form holds once touched: { key, reps, seconds, load }
  last = $state(null);       // what the last tap changed, as it was before: [{ key, was }]
  lastAt = $state(null);     // when a set was last done, in ms, in either view
  rest = $state(null);       // { from, until } in ms, so it is right after a locked screen or a reload
  optional = $state(false);  // the athlete chose to go on to the optional exercises
  picked = $state(false);    // the athlete chose the set on the form themselves
  unsent = $state(null);     // the sets as they stand (`unsentOf`), until the server says it holds them
  marked = $state(false);    // this log is what marked the session done
  /** What "Log all" logged, to take back in one tap. */
  bulk = $state(null);

  progress = $derived(strengthProgress(this.draft));
  /** Where the athlete is, under Resume: "Back squat, set 2 of 3". */
  whereLine = $derived(this.row && !this.offersOptional
    ? `${this.itemOf(this.row).title}, ${this.setLine(this.row).toLowerCase()}` : "Every required set is done");
  /** Where the log stands, for the screen's one primary action (`sessionActions`). */
  stage = $derived({ running: !!this.timer?.running, started: this.draft.rows.some((row) => row.status !== "pending"),
                     left: this.progress.required.pending });
  /** What "Log all" would log. */
  left = $derived(setsLeft(this.draft));
  issues = $derived(strengthDraftIssues(this.draft));
  timer = $derived(interactions.timers[this.#session().id] ?? null);
  elapsed = $derived(elapsedSeconds(this.timer, this.now));
  /** The clock without what ran on after the last set, once that is long enough to be a clock forgotten. */
  forgotten = $derived(!!this.timer?.running && this.lastAt != null && this.now - this.lastAt > FORGOTTEN_MS);
  lasted = $derived(this.forgotten ? Math.max(0, this.elapsed - (this.now - this.lastAt) / 1000) : this.elapsed);
  order = $derived(liveOrder(this.#session(), this.draft));
  /** The set to do now, or the one picked; null once none waits. */
  row = $derived(this.order.find((row) => rowKey(row) === this.cursor && (this.picked || row.status === "pending"))
    ?? nextRow(this.order, this.cursor));
  form = $derived(!this.row ? null
    : this.typed?.key === rowKey(this.row) ? this.typed
    : formStart(this.rowsOf(this.row), this.row));
  resting = $derived(this.rest != null && this.now < this.rest.until);
  restLeft = $derived(this.rest ? Math.max(0, Math.ceil((this.rest.until - this.now) / 1000)) : 0);
  reviewing = $state(false);
  /** Every required set is done or skipped and only optional ones wait, which the athlete has not chosen yet. */
  offersOptional = $derived(!this.optional && !this.progress.required.pending && this.progress.optional.pending > 0);
  /** What the one-set view shows: "set", "rest", or "review" with nothing left to ask for. */
  phase = $derived(this.reviewing || !this.row ? "review" : this.picked ? "set"
    : this.offersOptional ? "review" : this.resting ? "rest" : "set");

  constructor(session, locked = () => false) {
    this.#session = session;
    this.#locked = locked;
    const { id, duration_min } = session();
    this.draft = createStrengthDraft(session());
    this.#beforeClock = { minutes: duration_min ?? null, held: false };
    const place = locked() ? {} : readPlace(id);
    for (const field of ["cursor", "typed", "last", "lastAt", "rest", "unsent"]) this[field] = place[field] ?? null;
    this.optional = !!place.optional;
    this.marked = !!place.marked;
    if (this.unsent && !adoptUnsent(this.draft, this.unsent)) this.unsent = null;
    this.#performed = this.progress.done;
    const known = this.draft.rows.some((row) => exerciseKey(row.block_index, row.item_index) === place.open);
    // The first exercise with sets to log, so a finished log opens flat, as does one the watch recorded.
    this.openKey = locked() ? null : known ? place.open : nextPendingExercise(this.draft, null);

    this.#queue = createStrengthSaveQueue({
      // Before each save, what a save whose answer was unread brought back is read and taken in
      // (`settleStrengthLog`): the log saves whole, so a blank row would overwrite a set it holds.
      ready: () => {
        const settled = settleStrengthLog(id);
        if (settled === true) { this.takeInRestored(); return true; }
        return settled.then((ok) => { if (ok) this.takeInRestored(); return ok; });
      },
      snapshot: () => ({ payload: serializeStrengthDraft(this.draft), issues: strengthDraftIssues(this.draft) }),
      save: (payload) => this.#save(payload),
      onSaved: (payload) => markStrengthDraftSaved(this.draft, payload),
      onState: (state) => this.#saved(state),
    });
    if (this.unsent) this.queueSave();

    $effect(() => this.#keep());
    $effect(() => {
      if (!this.timer?.running && !this.rest) return;
      const tick = () => {
        this.now = Date.now();
        if (this.rest && this.now >= this.rest.until) this.rest = null;
      };
      const every = setInterval(tick, 500);
      return () => clearInterval(every);
    });
    // A phone put away saves at once, since its timers stop; taken out again, the clocks are right at once and a save
    // that failed goes out, as it does when the network comes back.
    $effect(() => {
      const seen = () => {
        if (document.visibilityState === "hidden") return void this.#queue.flush();
        this.now = Date.now();
        this.#again();
      };
      const online = () => this.#again();
      document.addEventListener("visibilitychange", seen);
      window.addEventListener("online", online);
      return () => {
        document.removeEventListener("visibilitychange", seen);
        window.removeEventListener("online", online);
        clearTimeout(this.#retry);
        this.#left = true;
      };
    });
    $effect(() => {
      if (this.timer?.running && !this.durationEdited) this.#holdDuration(elapsedMinutes(this.lasted));
    });
    // A tick brought a kept log back, and this draft is a snapshot that never saw it. It saves a whole log, so a blank
    // row would overwrite its set on the next autosave: take in what the answer names. Tracks only that this session
    // has an answer: taking it writes the store, and reading the draft here would run this on every keystroke.
    $effect(() => {
      if (interactions.strengthRestored[id]) untrack(() => this.takeInRestored());
    });
    // Leaving right after a tap, or with a number just typed, starts the save rather than dropping it.
    onDestroy(() => {
      if (this.#commitAll()) this.queueSave();
      this.#keep();
      void this.#queue.destroy();
    });
  }

  // ── saving ──────────────────────────────────────────────────────────────────

  #keep() {
    if (this.#locked()) return;
    const { cursor, typed, last, lastAt, rest, optional, unsent, marked, openKey } = this;
    keepPlace(this.#session().id, $state.snapshot({ cursor, typed, last, lastAt, rest, optional: optional || null, unsent,
                                                    marked: marked || null, open: openKey }));
  }

  /** The draft changed: it is kept here until the server holds it, and a set done is when the session last was. */
  #changed() {
    const held = this.#emptied || !!this.unsent?.sets.length || this.draft.rows.some((row) => row.persisted_actual != null);
    this.unsent = unsentOf(this.draft);
    this.#emptied = held && !this.unsent.sets.length;
    const { done } = strengthProgress(this.draft);
    if (done > this.#performed) this.lastAt = Date.now();
    this.#performed = done;
  }

  queueSave() {
    if (this.#locked()) return;
    this.#changed();
    this.#queue.queue();
  }

  /** Save at once. `asked`: the athlete says the session is done, so a log emptied by an Undo is sent too. */
  saveNow({ asked = false } = {}) {
    this.#commitAll();
    this.#changed();
    if (asked) this.#emptied = false;
    return this.#queue.flush({ force: true });
  }

  /** Save the log. One whose only set was undone says no session was done: it is not sent, or the mark its first save
   *  set is taken back, after the server has the empty log, so the undone set never returns with it. */
  async #save(payload) {
    const { id, status } = this.#session();
    const over = this.#emptied && !this.durationEdited && ["rpe", "feel", "notes"].every((word) => payload[word] == null);
    const done = this.marked || isExecuted(status);
    if (over && !done) return true;
    if (!(await saveStrengthCompletion(id, payload, this.draft))) return false;
    if (!done) this.marked = true;
    if (!over || !this.marked) return true;
    const back = await toggleCompletion(id, true);
    this.marked = !back;
    return back;
  }

  #saved(state) {
    this.saveState = state;
    clearTimeout(this.#retry);
    if (state === "saved" || state === "needs_input") {
      if (!this.#queue.waiting()) this.unsent = null;  // a set logged while this save was on its way waits for the next
      this.#tries = 0;
      this.#keep();  // the answer can land after the screen was left, when no effect runs
    } else if (state === "error" && strengthRefused(this.#session().id)) {
      this.unsent = null;  // sent again it is refused again, so it is not brought back
    } else if (state === "error" && !this.#left) {
      this.#retry = setTimeout(() => this.#again(), RETRY_MS[Math.min(this.#tries, RETRY_MS.length - 1)]);
      this.#tries += 1;
    }
  }

  #again() {
    if (this.saveState === "error" && !strengthRefused(this.#session().id)) void this.#queue.flush({ force: true });
  }

  takeInRestored() {
    const restored = takeRestoredSets(this.#session().id, this.draft);
    if (!restored) return;
    adoptRestoredSets(this.draft, restored.sets);
    if (!this.durationEdited && !this.timer?.running && restored.duration_minutes != null) {
      this.#holdDuration(restored.duration_minutes);
    }
  }

  /** Log what a field still holds uncommitted. Whether anything changed. */
  #commitAll() {
    let changed = false;
    for (const row of this.draft.rows) changed = commitTyped(row) || changed;
    return changed;
  }

  // ── the clock ───────────────────────────────────────────────────────────────
  // Its start instant lives in a row on the server, so a reload, a phone asleep in a gym bag or a dropped connection
  // all come back to the same running session (traen/interactions/store.py::start_timer).

  /** A duration from anywhere but the athlete's keystrokes: the form holds it from here on, and a save says it. */
  #holdDuration(minutes) {
    this.draft.duration_minutes = minutes;
    this.draft.held.duration_minutes = true;
  }

  durationTyped() {
    this.durationEdited = true;
    this.draft.held.duration_minutes = true;
    this.queueSave();
  }

  async startClock() {
    if (this.#locked() || this.starting) return;
    this.#beforeClock = { minutes: this.draft.duration_minutes, held: this.draft.held.duration_minutes };
    if (!this.timer) this.lastAt = null;  // a set logged before the clock began does not end it
    this.starting = true;
    try { await startSessionTimer(this.#session().id); } finally { this.starting = false; }
  }

  discardClock() {
    if (this.timer?.running && !window.confirm("Discard the running clock? Its start time is gone for good.")) return;
    void discardSessionTimer(this.#session().id);
    if (this.durationEdited) return;
    // The duration goes back to what it was before the clock, on the server too when a save has said the clock's.
    const said = isExecuted(this.#session().status) || !!interactions.strengthSavedAt[this.#session().id];
    this.draft.duration_minutes = this.#beforeClock.minutes;
    this.draft.held.duration_minutes = this.#beforeClock.held || said;
    if (said) this.queueSave();
  }

  /** The save that ends the session ends the clock with it: the server's total is the duration, and a stop that does
   *  not land falls back to the reading on screen rather than losing it. Whether the save landed. */
  async finish() {
    if (this.timer?.running) {
      const { forgotten, lasted } = this;
      const stopped = await stopSessionTimer(this.#session().id);
      if (!this.durationEdited) this.#holdDuration(elapsedMinutes(forgotten ? lasted : stopped?.elapsed_seconds ?? lasted));
    }
    this.rest = null;
    this.last = null;
    if (!(await this.saveNow({ asked: true }))) return false;  // the review stays, with what it asks
    this.optional = false;
    this.reviewing = false;
    return true;
  }

  // ── the exercise list ───────────────────────────────────────────────────────

  toggleOpen(key) {
    this.openKey = this.openKey === key ? null : key;
  }

  /** The set of an exercise whose reps left are asked for, or null (`repsLeftRow`). */
  asked(blockIndex, itemIndex) {
    const item = this.#session().structure.blocks[blockIndex].items[itemIndex];
    return item.rep_max ? repsLeftRow(rowsForExercise(this.draft, blockIndex, itemIndex)) : null;
  }

  /** The exercises whose reps left are asked for and not said yet, in plan order. */
  #unsaid() {
    return this.#session().structure.blocks.flatMap((block, b) => block.items.map((item, i) => {
      const row = this.asked(b, i);
      return row && repsLeftOf(row) == null ? exerciseKey(b, i) : null;
    })).filter(Boolean);
  }

  /** What opens after `key`: the next exercise with sets to log, and with none the first still asking. */
  #onward(key) {
    return nextPendingExercise(this.draft, key) ?? this.#unsaid()[0] ?? null;
  }

  #waits(row) {
    return this.rowsOf(row).some((one) => one.status === "pending");
  }

  /** Change a set from its row in the list; its last set logged moves on to the next exercise. Never while typing,
   *  which would collapse the field under the athlete's finger, and not from an exercise that has just asked how many
   *  reps were left: its answer moves on in its place. */
  #fromList(row, change) {
    const waited = this.#waits(row);
    change(row);
    this.queueSave();
    const key = exerciseKey(row.block_index, row.item_index);
    if (waited && !this.#waits(row) && !this.#unsaid().includes(key)) this.openKey = this.#onward(key);
  }

  tick(row) { this.#fromList(row, () => tickSet(this.rowsOf(row), row)); }
  skip(row) { this.#fromList(row, skipSet); }
  undo(row) { this.#fromList(row, undoSet); }

  /** A keystroke in one of a row's fields: the set changes when the athlete leaves the field (`commit`). */
  type(row, field, value) {
    row.typed = { ...row.typed, [field]: value };
  }

  commit(row) {
    if (commitTyped(row)) this.queueSave();
  }

  roundDone(blockIndex, round) {
    if (!confirmRound(this.draft, blockIndex, round)) return;
    this.queueSave();
    // A superset cycles through the same members every round, so finishing one is not a reason to move, and moving
    // would collapse a member the athlete is still typing into. On only once the block is fully logged.
    if (currentRound(this.draft, blockIndex) == null) {
      this.openKey = this.#unsaid().find((key) => key.startsWith(`${blockIndex}:`)) ?? this.#onward(this.openKey);
    }
  }

  pickLeft(row, left) {
    const first = repsLeftOf(row) == null;
    row.effort = repsLeftOf(row) === left ? null : { mode: "rir", value: left };
    this.queueSave();
    // The exercise stays open while it has a set to do, and when nothing is left to log or to say.
    const key = exerciseKey(row.block_index, row.item_index);
    if (first && !this.#waits(row) && this.openKey === key) this.openKey = this.#onward(key) ?? key;
  }

  /** Log what is left of the required sets as prescribed. It never logs over a kept log (WORKLOG D25): on a session
   *  with no completion yet that is not known until a save answers, so the first save states only what is stated, the
   *  log takes the answer in, and only then is the rest confirmed. Done here and not left to the effect, which stops
   *  when the screen is left mid-way. A failed save logs nothing. */
  async logAll() {
    if (this.#locked() || this.#loggingAll) return;
    this.#loggingAll = true;
    try {
      const fresh = !isExecuted(this.#session().status);
      if (fresh) {
        if (!(await this.saveNow({ asked: true }))) return;
        this.takeInRestored();
      }
      const logged = setsLeft(this.draft);  // not `left`: a derived value stands still once the screen is left
      for (const row of logged) row.status = "as_prescribed";
      this.bulk = logged.length ? logged.map(rowKey) : null;
      this.openKey = this.#onward(this.openKey);
      if (logged.length || !fresh) await this.saveNow();
    } finally {
      this.#loggingAll = false;
    }
  }

  undoAll() {
    const keys = new Set(this.bulk ?? []);
    for (const row of this.draft.rows) if (keys.has(rowKey(row)) && row.status === "as_prescribed") undoSet(row);
    this.bulk = null;
    this.openKey = nextPendingExercise(this.draft, null);
    void this.saveNow();
  }

  // ── one set at a time ───────────────────────────────────────────────────────

  /** An exercise's rows, the plan's and any beyond it, in set order. */
  rowsOf(row) {
    return rowsForExercise(this.draft, row.block_index, row.item_index);
  }

  /** What a set was logged at, or its form starts from. */
  valuesOf(row) {
    return formStart(this.rowsOf(row), row);
  }

  /** "Set 2 of 3". */
  setLine(row) {
    return `Set ${row.set_index} of ${this.itemOf(row).sets.filter((set) => set.outcome !== "extra").length}`;
  }

  itemOf(row) {
    return this.#session().structure.blocks[row.block_index].items[row.item_index];
  }

  /** Put `value` in a field of the form ("reps", "seconds" or "load"). */
  put(field, value) {
    this.typed = { ...this.form, key: rowKey(this.row), [field]: value };
  }

  step(field, direction) {
    this.put(field, (field === "load" ? stepLoad : stepAmount)(this.row, this.form[field], direction));
  }

  #twice() {
    return Date.now() - this.#loggedAt < DOUBLE_TAP_MS;
  }

  /** What `rows` are about to lose, then on to the next set. `rest` starts the plan's rest, in seconds. */
  #move(rows, change, rest = null) {
    const was = rows.map((row) => ({ key: rowKey(row), was: $state.snapshot(Object.fromEntries(HELD.map((f) => [f, row[f]]))) }));
    change();
    const at = Date.now();
    this.#loggedAt = at;
    this.now = at;
    this.last = was;
    this.typed = null;
    this.picked = false;
    const next = nextRow(this.order, was.at(-1).key);
    this.cursor = next && rowKey(next);
    this.openKey = next && exerciseKey(next.block_index, next.item_index);
    if (rest) this.rest = next ? { from: at, until: at + rest * 1000 } : null;
    this.queueSave();
  }

  /** Log the set on the form at what the form says. False when its reps or seconds are missing. */
  log() {
    const { row, form } = this;
    if (!row || this.#twice()) return true;
    if (!canRecord(row, form)) return false;
    const correcting = row.status !== "pending";
    // A session finished early and taken up again: its clock goes on from what it had counted.
    if (!correcting && this.timer && !this.timer.running) void this.startClock();
    this.#move([row], () => recordSet(row, form), correcting ? null : restAfter(this.#session(), row));
    return true;
  }

  /** Skip this set, or every set of its exercise still to do. No rest follows: nothing was lifted. */
  skipHere(exercise = false) {
    if (!this.row || this.#twice()) return;
    const rows = exercise ? this.rowsOf(this.row).filter((row) => row.status === "pending") : [this.row];
    this.#move(rows, () => rows.forEach((row) => { if (row.status !== "skipped") skipSet(row); }));
    this.rest = null;
  }

  /** Take the last tap back: the set returns to the form with what was logged in it. */
  undoLast() {
    const rows = (this.last ?? []).map(({ key, was }) => [this.draft.rows.find((row) => rowKey(row) === key), was]).filter(([row]) => row);
    this.last = null;
    this.rest = null;
    if (!rows.length) return;
    const [first, was] = rows[0];
    const held = this.valuesOf(first);
    for (const [row, before] of rows) Object.assign(row, before, { undone: null });
    this.cursor = rowKey(first);
    this.typed = was.status === "pending" ? { ...held, key: this.cursor } : null;
    this.openKey = exerciseKey(first.block_index, first.item_index);
    this.reviewing = false;
    this.queueSave();
  }

  /** Go to a set, logged or not; with none, back to the next one to do. */
  goTo(row = null) {
    const to = row ?? nextRow(this.order);
    this.picked = !!row;
    this.typed = null;
    this.cursor = to && rowKey(to);
    this.reviewing = false;
    if (to?.required === false) this.optional = true;
    if (to) this.openKey = exerciseKey(to.block_index, to.item_index);
  }

  /** On from the review: to the next set to do, an optional one too. */
  goOn() {
    this.goTo(this.row);
    this.picked = false;
  }

  changeRest(seconds) {
    if (this.rest) this.rest = { ...this.rest, until: Math.max(Date.now(), this.rest.until + seconds * 1000) };
    this.now = Date.now();
  }

  skipRest() {
    if (!this.#twice()) this.rest = null;
  }
}
