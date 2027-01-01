<script>
  // The athlete's running shoes, a row of Profile's Equipment that opens in place to all there is to do with them. Shut,
  // it names the shoes in use and says a warning as the server gives it. Open: each shoe with its distance in whole km
  // and its runs; the retired ones apart, folded. Add a shoe; a shoe's row opens its edit, which also marks the first
  // choice of its type and retires it; bring one back. No shoe is ever deleted. Below the list, the
  // kilometres in runs with no shoe, with those runs one tap away (read on demand) and a shoe to put on each,
  // and the self-reports that may count a run twice. Changes show at once and are taken back on a refusal;
  // after each one the list is read again and the pages refresh (shoes.svelte.js). Under the shoes, "Which shoe
  // for which run" (WP46 PR 2): every kind of run with the shoe traen uses, as the server computes it, and a
  // control per row to set another active shoe or go back to traen's order; after a shoe is added or retired,
  // the rows whose shoe changed are marked until the shoes are read again. A row says its kind and shoe, and
  // opens to its control: eleven open selects took 1,500 px of the phone's Profile and nine said "traen's
  // order" (the design critic of 2026-12-03; DESIGN.md principle 6).
  import Button from "./Button.svelte";
  import Fold from "./Fold.svelte";
  import LoadError from "./LoadError.svelte";
  import OpenRow from "./OpenRow.svelte";
  import ShoeWarning from "./ShoeWarning.svelte";
  import { openActivity } from "../activityNav.svelte.js";
  import { fmtDate } from "../dates.js";
  import { count } from "../words.js";
  import { tick } from "svelte";
  import {
    addShoe, changeInList, changeShoe, changedRows, loadShoes, loadUnassignedRuns, runCount, setActivityShoe, setKindShoe,
    shoeBody, shoeWrites, splitShoes, tableWithPin, typeLabel, wholeKm,
  } from "../shoes.svelte.js";

  /** `card`: the shoes as the snapshot has them (`ShoesCard`, traen/schemas/shoes.py); null where it has none. */
  let { card = null } = $props();
  const uid = $props.id();
  let open = $state(false);

  // The list as shown: the snapshot's, or what was read or changed here since (until a new snapshot).
  let local = $state(null);
  let lastCard = null;
  $effect.pre(() => {
    if (card !== lastCard) { lastCard = card; local = null; }
  });
  const list = $derived(local ?? card);
  const types = $derived(card?.types ?? []);
  const groups = $derived(splitShoes(list?.shoes));
  const warned = $derived(groups.active.filter((s) => s.warning));
  const wordOf = $derived(Object.fromEntries(types.map((t) => [t.shoe_type, t.word])));

  let retiredOpen = $state(false);
  let form = $state(null); // null | { mode: "add" } | { mode: "edit", id }
  let fields = $state({});
  let formError = $state(null);

  function blank() {
    return { name: "", shoe_type: types.find((t) => t.shoe_type === "daily")?.shoe_type ?? types[0]?.shoe_type ?? "daily",
             starting_km: "", warn_at_km: "", first_choice: false };
  }
  function openAdd() { fields = blank(); formError = null; form = { mode: "add" }; }
  function closeForm() { form = null; formError = null; }
  // A shoe's runs, the ones with no distance and its limit while not reached; none of them drawn when absent:
  // "0 runs" beside a shoe's km read as a contradiction (the critic of round 28; DESIGN.md principle 7).
  const countsLine = (shoe) => [
    shoe.runs ? runCount(shoe.runs) : null,
    shoe.no_distance_runs ? `${shoe.no_distance_runs} with no distance, counted as 0 km` : null,
    shoe.warn_at_km != null && !shoe.warning ? `warn at ${shoe.warn_at_km} km` : null,
  ].filter(Boolean).join(" · ");
  function openEdit(shoe) {
    fields = { name: shoe.name, shoe_type: shoe.shoe_type, starting_km: String(shoe.starting_km),
               warn_at_km: shoe.warn_at_km == null ? "" : String(shoe.warn_at_km), first_choice: !!shoe.first_choice };
    formError = null;
    form = { mode: "edit", id: shoe.id };
  }
  const lineOf = $derived(types.find((t) => t.shoe_type === fields.shoe_type)?.line ?? "");

  /** After a write: the shoes read again, and the runs with no shoe too once they were read (their shoes to
   *  offer, and the runs, follow the change). `marking`: after an add or a retirement, the table as it was and
   *  the retired shoe's name, so the rows whose shoe changed are marked. */
  async function reread(marking = null) {
    try {
      const fresh = await loadShoes();
      local = { ...fresh, types: card?.types ?? [] };
      if (marking) changed = changedRows(marking.before, fresh.table, marking.retired);
    } catch {
      // The pages refresh after every write; a failed re-read leaves the change as shown until then.
    }
    if (runs !== null) await readRuns();
  }

  // "Which shoe for which run": the rows whose shoe an add or a retirement changed, kind -> mark. Kept while
  // the shoes stay mounted: the snapshot's refetch after a write does not read the change again.
  let changed = $state({});
  // The one row whose control is open, by its kind.
  let editing = $state(null);
  async function editKind(kind) {
    editing = editing === kind ? null : kind;
    if (editing === null) return;
    await tick();
    document.getElementById(`${uid}-k-${kind}`)?.focus();
  }
  const table = $derived(list?.table ?? []);
  // When the athlete set every kind that can be set, that is said once and the rows carry no mark: ten
  // "Set by you" in a column said one thing ten times (read back on production, 12-03). Otherwise a set
  // row is marked, and its shoe stands out in weight among traen's.
  const allSet = $derived(table.some((r) => r.kind !== "test") && table.every((r) => r.kind === "test" || r.set_by_you));
  // The table folds (DESIGN.md, principle 6: a long list folds): eleven rows always open were more than half the
  // phone's Profile (the critic of round 25). It opens by itself while a row carries news, a retirement's note
  // or a change made here, and the athlete's own press wins from then on.
  let kindsPressed = $state(null);
  const kindsNews = $derived(table.some((r) => r.retired_note || changed[r.kind]));
  const kindsOpen = $derived(kindsPressed ?? kindsNews);
  const activeShoes = $derived(groups.active);

  /** Set one kind's shoe (or, "", go back to traen's order): shown at once, taken back on a refusal. */
  async function pinKind(row, shoeId) {
    const before = list;
    const shoe = shoeId ? (activeShoes.find((s) => s.id === shoeId) ?? null) : null;
    const option = shoe ? { id: shoe.id, name: shoe.name, shoe_type: shoe.shoe_type,
                            word: wordOf[shoe.shoe_type] ?? shoe.shoe_type, retired: false } : null;
    local = { ...list, table: tableWithPin(list.table, row.kind, option) };
    const { [row.kind]: _gone, ...rest } = changed;
    changed = rest;
    const answer = await setKindShoe(row.kind, shoeId || null);
    if (answer === null) { local = before; return; }
    if (answer.table === undefined) { await reread(); return; } // taken, its answer unread
    local = { ...answer, types: card?.types ?? [] };
  }

  async function submit(event) {
    event.preventDefault();
    const edit = form?.mode === "edit";
    const out = shoeBody(fields);
    if (out.error) { formError = out.error; return; }
    formError = null;
    if (edit) {
      const id = form.id;
      const ok = await change(id, out.body);
      if (ok) form = null;
      else formError = shoeWrites.errors[`shoe:${id}`] ?? "That change was not saved.";
    } else {
      const before = list?.table;
      const added = await addShoe(out.body);
      if (added) { form = null; await reread({ before, retired: null }); }
      else formError = shoeWrites.errors.add ?? "That shoe was not added.";
    }
  }

  /** One change to one shoe, shown at once and taken back on a refusal. */
  async function retire(id) {
    if (await change(id, { retired: true })) form = null;
  }

  async function change(id, changes) {
    const before = list;
    local = { ...list, shoes: changeInList(list.shoes, id, changes) };
    const answer = await changeShoe(id, changes);
    if (answer === null) { local = before; return false; }
    const retiring = changes.retired === true ? before.shoes.find((s) => s.id === id)?.name ?? null : null;
    await reread(retiring ? { before: before.table, retired: retiring } : null);
    return true;
  }

  // The runs with no shoe, read when asked for.
  let runsOpen = $state(false);
  let runs = $state(null); // UnassignedRuns
  let runsError = $state(null);
  let runsLoading = $state(false);
  async function readRuns() {
    runsLoading = true;
    runsError = null;
    try { runs = await loadUnassignedRuns(); } catch (e) { runsError = e; } finally { runsLoading = false; }
  }
  function toggleRuns() {
    runsOpen = !runsOpen;
    if (runsOpen && runs === null) readRuns();
  }
  async function shoeRun(run, shoeId) {
    if (!shoeId) return;
    const before = runs;
    runs = { ...runs, runs: runs.runs.filter((r) => r.activity_key !== run.activity_key) }; // optimistic
    const ok = await setActivityShoe(run.activity_key, shoeId);
    if (!ok) { runs = before; return; }
    await reread();
  }
  const runOptions = $derived(runs?.options ?? []);
</script>

{#if !list}
  <li class="unread"><p class="quiet">Your shoes could not be read with this page. Pull to refresh.</p></li>
{:else}
  <!-- Kept alive while shut, so what a write changed stays marked, and a run list once read is not read again. -->
  <OpenRow id="{uid}-by" controls="{uid}-all" {open} ontoggle={() => (open = !open)} name="Shoes" kept
           note={groups.active.map((s) => s.name).join(", ") || "None yet"}>
    {#snippet shut()}
      {#if warned.length}<div class="warned">{#each warned as s (s.id)}<ShoeWarning warning={s.warning} />{/each}</div>{/if}
    {/snippet}
    <div class="all">
    {#if groups.active.length === 0}
      <p class="quiet">No shoes yet. Add the shoes you run in; a run's distance counts on its shoe from the day you add it.</p>
    {/if}
    <ul class="shoes" aria-label="Your shoes">
      {#each groups.active as shoe (shoe.id)}
        {@const open = form?.mode === "edit" && form.id === shoe.id}
        <li class="shoe">
          <!-- The shoe's row is one control that opens its edit, as a kind's row opens its choice: a row of
               Edit and Make first choice under every shoe read as a list of buttons (the audit of 12-03). -->
          <button type="button" class="row shead" aria-expanded={open} aria-controls="{uid}-edit-{shoe.id}"
                  onclick={() => (open ? closeForm() : openEdit(shoe))}>
            <span class="sr">{"Edit "}</span>
            <span class="who">
              <span class="name">{shoe.name}</span>
              <span class="meta">{typeLabel(wordOf[shoe.shoe_type] ?? shoe.shoe_type)}{#if shoe.first_choice}{" · "}<span class="first">First choice</span>{/if}</span>
            </span>
            <span class="km"><span class="fig tnum">{wholeKm(shoe.km)}</span><span class="unit">km</span></span>
            <svg class="kchev" class:up={open} viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
          </button>
          {#if countsLine(shoe)}<p class="counts tnum">{countsLine(shoe)}</p>{/if}
          {#if shoe.warning}
            <ShoeWarning warning={shoe.warning} />
          {/if}
          {#if open}
            {@render shoeForm(`${uid}-edit-${shoe.id}`)}
          {:else if shoeWrites.errors[`shoe:${shoe.id}`]}
            <p class="err" role="alert">{shoeWrites.errors[`shoe:${shoe.id}`]}</p>
          {/if}
        </li>
      {/each}
    </ul>

    {#if form?.mode === "add"}
      {@render shoeForm()}
    {:else}
      <Button variant="secondary" full chevron={false} onclick={openAdd}>Add a shoe</Button>
    {/if}

    {#if groups.retired.length}
      <div class="retired">
        <Fold open={retiredOpen} controls="{uid}-retired" ontoggle={() => (retiredOpen = !retiredOpen)}>
          Retired shoes ({groups.retired.length})
        </Fold>
        <ul class="shoes" id="{uid}-retired" hidden={!retiredOpen} aria-label="Retired shoes">
          {#each groups.retired as shoe (shoe.id)}
            <li class="shoe gone">
              <div class="row">
                <div class="who">
                  <span class="name">{shoe.name}</span>
                  <span class="meta">{typeLabel(wordOf[shoe.shoe_type] ?? shoe.shoe_type)} · Retired</span>
                </div>
                <div class="km"><span class="fig tnum">{wholeKm(shoe.km)}</span><span class="unit">km</span></div>
              </div>
              {#if shoe.runs}<p class="counts tnum">{runCount(shoe.runs)}</p>{/if}
              <div class="acts">
                <Button variant="quiet" chevron={false} busy={!!shoeWrites.busy[`shoe:${shoe.id}`]}
                        onclick={() => change(shoe.id, { retired: false })} aria-label="Bring {shoe.name} back">Bring back</Button>
              </div>
              {#if shoeWrites.errors[`shoe:${shoe.id}`]}<p class="err" role="alert">{shoeWrites.errors[`shoe:${shoe.id}`]}</p>{/if}
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    {#if table.length}
      <div class="ktable">
        <h3 class="ktitle" id="{uid}-kinds">
          <Fold open={kindsOpen} controls="{uid}-kindlist" ontoggle={() => (kindsPressed = !kindsOpen)}>Which shoe for which run</Fold>
        </h3>
        <!-- Folded, the line says what is behind the fold when it can ("You set…"); the convention is said only
             over the rows it is about (the critic's third look). -->
        {#if allSet || kindsOpen}
          <p class="khelp">{allSet ? "You set the shoe for every kind of run." : "traen's order is a convention; your choice always wins."}</p>
        {/if}
        <ul class="kinds" id="{uid}-kindlist" hidden={!kindsOpen} aria-labelledby="{uid}-kinds">
          {#each table as row (row.kind)}
            {@const mark = row.retired_note ?? changed[row.kind] ?? null}
            <li class="kind">
              {#snippet what()}
                <span class="kwhat">
                  <span class="kline">
                    <span class="klabel">{row.label}</span>
                    {#if row.shoe || !row.sentence}
                      <span class="kshoe" class:empty={!row.shoe} class:own={row.set_by_you && !allSet}>{row.shoe?.name ?? "No shoe"}</span>
                    {/if}
                  </span>
                  {#if !row.shoe && row.sentence}<span class="kshoe ksentence">{row.sentence}</span>{/if}
                  {#if (row.set_by_you && !allSet) || row.stand_in || mark}
                    <span class="kmarks">
                      {#if row.set_by_you && !allSet}<span class="kset">Set by you</span>{/if}
                      {#if row.stand_in}<span class="kmark">{row.stand_in}</span>{/if}
                      {#if mark}<span class="kmark kchanged">{mark}</span>{/if}
                    </span>
                  {/if}
                </span>
              {/snippet}
              {#if row.kind !== "test"}
                <button type="button" class="khead" aria-expanded={editing === row.kind} aria-controls="{uid}-k-{row.kind}"
                        onclick={() => editKind(row.kind)}>
                  {@render what()}
                  <svg class="kchev" class:up={editing === row.kind} viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
                </button>
                {#if editing === row.kind}
                  <select id="{uid}-k-{row.kind}" class="kpick" aria-label="Shoe for {row.label}"
                          value={row.set_by_you ? row.shoe?.id ?? "" : ""}
                          disabled={!!shoeWrites.busy[`kind:${row.kind}`]}
                          onchange={(e) => pinKind(row, e.currentTarget.value)}>
                    <option value="">traen's order</option>
                    {#each activeShoes as s (s.id)}<option value={s.id}>{s.name} ({wordOf[s.shoe_type] ?? s.shoe_type})</option>{/each}
                  </select>
                {/if}
              {:else}
                {@render what()}
              {/if}
              {#if shoeWrites.errors[`kind:${row.kind}`]}<p class="kerr" role="alert">{shoeWrites.errors[`kind:${row.kind}`]}</p>{/if}
            </li>
          {/each}
        </ul>
      </div>
    {/if}

    <div class="nofoot">
      <p class="line"><span class="tnum strong">{wholeKm(list.unassigned_km)} km</span> in runs with no shoe{#if list.unassigned_runs}{` (${runCount(list.unassigned_runs)})`}{/if}</p>
      {#if list.unassigned_runs}
        <Fold open={runsOpen} controls="{uid}-runs" ontoggle={toggleRuns}>
          {runsOpen ? "Hide the runs" : "Show the runs and put a shoe on each"}
        </Fold>
        <div id="{uid}-runs" hidden={!runsOpen}>
          {#if runsLoading && runs === null}
            <p class="quiet">Loading the runs…</p>
          {:else if runsError}
            <LoadError what="the runs with no shoe" error={runsError} onretry={readRuns} retrying={runsLoading} />
          {:else if runs}
            {#if runs.runs.length === 0}<p class="quiet">Every run has a shoe now.</p>{/if}
            <ul class="runs" aria-label="Runs with no shoe">
              {#each runs.runs as run (run.activity_key)}
                <li class="run">
                  <button type="button" class="runlink" onclick={() => openActivity(run.activity_key)}>
                    <span class="rdate">{fmtDate(run.day)}</span>
                    <span class="rtitle">{run.title || "Run"}</span>
                    <span class="rkm tnum">{run.distance_km ? `${run.distance_km.toFixed(1)} km` : "No distance"}</span>
                  </button>
                  <label class="pick">
                    <span class="lbl">Shoe</span>
                    <select value="" disabled={!!shoeWrites.busy[`activity:${run.activity_key}`]}
                            aria-label="Shoe for the run on {fmtDate(run.day)}"
                            onchange={(e) => shoeRun(run, e.currentTarget.value)}>
                      <option value="">Pick a shoe</option>
                      {#each runOptions.filter((o) => !o.retired) as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
                      {#if runOptions.some((o) => o.retired)}
                        <optgroup label="Retired">
                          {#each runOptions.filter((o) => o.retired) as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
                        </optgroup>
                      {/if}
                    </select>
                  </label>
                  {#if shoeWrites.errors[`activity:${run.activity_key}`]}<p class="err" role="alert">{shoeWrites.errors[`activity:${run.activity_key}`]}</p>{/if}
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      {/if}
      {#if list.possible_double_runs}
        <!-- What happened and what to do, in three lines rather than five (the critic of round 25). -->
        <p class="line doubles">
          <span class="strong">{count(list.possible_double_runs, "run")} may be counted twice</span>:
          a run you reported yourself overlaps a watch recording of the same sport, and only the
          recording counts here. If they were two runs, tell your Claude.
        </p>
      {/if}
    </div>
    </div>
  </OpenRow>
{/if}

{#snippet shoeForm(id = undefined)}
  <form class="form" {id} onsubmit={submit} aria-label={form?.mode === "edit" ? "Edit the shoe" : "Add a shoe"} novalidate>
    <label class="field">
      <span class="flabel">Name</span>
      <input type="text" maxlength="60" required autocomplete="off" bind:value={fields.name} />
    </label>
    <label class="field">
      <span class="flabel">Type</span>
      <select bind:value={fields.shoe_type} aria-describedby="{uid}-typeline">
        {#each types as t (t.shoe_type)}<option value={t.shoe_type}>{typeLabel(t.word)}</option>{/each}
      </select>
      <span class="help" id="{uid}-typeline">{lineOf}</span>
    </label>
    <div class="pair">
      <label class="field">
        <span class="flabel">Distance already run</span>
        <span class="unitwrap"><input type="number" inputmode="decimal" min="0" step="0.1" placeholder="0" bind:value={fields.starting_km} /><span class="u">km</span></span>
      </label>
      <label class="field">
        <span class="flabel">Warn at</span>
        <span class="unitwrap"><input type="number" inputmode="numeric" min="1" step="1" bind:value={fields.warn_at_km} aria-describedby="{uid}-warnhelp" /><span class="u">km</span></span>
        <span class="help" id="{uid}-warnhelp">Optional. traen suggests no number.</span>
      </label>
    </div>
    <!-- The first choice is set here, in the add and the edit alike (its own button sat under every shoe). -->
    <label class="check">
      <input type="checkbox" bind:checked={fields.first_choice} />
      <span>First choice for its type</span>
    </label>
    {#if formError}<p class="err" role="alert">{formError}</p>{/if}
    <div class="acts">
      <Button type="submit" variant="primary" chevron={false}
              busy={form?.mode === "add" ? !!shoeWrites.busy.add : !!shoeWrites.busy[`shoe:${form?.id}`]}>
        {form?.mode === "edit" ? "Save" : "Add shoe"}
      </Button>
      <Button variant="quiet" chevron={false} onclick={closeForm}>Cancel</Button>
      <!-- Retiring is rarer than editing, and undone from the retired list: it waits in the edit, so a shoe's
           row holds two buttons that fit a phone (three wrapped there; the redesign's round 25). -->
      {#if form?.mode === "edit"}
        {@const editing = list.shoes.find((s) => s.id === form.id)}
        {#if editing}
          <span class="retire">
            <Button variant="quiet" chevron={false} busy={!!shoeWrites.busy[`shoe:${editing.id}`]}
                    onclick={() => retire(editing.id)} aria-label="Retire {editing.name}">Retire</Button>
          </span>
        {/if}
      {/if}
    </div>
  </form>
{/snippet}

<style>
  .all { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; padding-top: var(--space-1); container-type: inline-size; }
  .warned { display: flex; flex-direction: column; gap: var(--space-1); padding-bottom: var(--space-3); }
  .unread { padding: var(--space-3) 0; border-top: 1px solid var(--divider); }
  .quiet { margin: 0; font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .shoes { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .shoes[hidden] { display: none; }
  .shoe { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-3) 0; border-bottom: 1px solid var(--divider); min-width: 0; }
  .shoe:first-child { padding-top: 0; }
  .row { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  /* An active shoe's row opens its edit: the whole row, 44 px at least, its chevron on the name's line. */
  .shead { width: 100%; min-height: 44px; padding: 0; border: none; background: none; text-align: left; cursor: pointer;
           color: inherit; border-radius: var(--r-tag); }
  .shead .who { flex: 1 1 auto; }
  .shead .kchev { align-self: center; }
  .shead:hover .name { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .shead:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .who { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .name { font: 700 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .meta { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  /* First choice is a word in the line, in ink: orange marks the screen's one action (DESIGN.md). */
  .first { color: var(--ink-1); font-weight: 600; }
  .km { flex: 0 0 auto; display: flex; align-items: baseline; gap: 3px; }
  /* A shoe's distance on the same step as the body's figures on the same page (Profile's Body card), not over them. */
  .fig { font: 700 var(--fs-num)/1 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .unit { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .counts { margin: 0; font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .retire { margin-left: auto; }
  .gone .name { color: var(--ink-1); }
  .runlink:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  .nofoot { display: flex; flex-direction: column; gap: var(--space-2); border-top: 1px solid var(--divider); padding-top: var(--space-3); }
  .line { margin: 0; font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-1); }
  .strong { font-weight: 700; color: var(--ink-0); }
  .runs { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
  .run { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-2) 0; border-bottom: 1px solid var(--divider); }
  .runlink { display: flex; align-items: center; gap: var(--space-2); min-height: 44px; width: 100%; padding: 0; background: none; border: none;
          cursor: pointer; text-align: left; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-1); min-width: 0; }
  .rdate { flex: 0 0 auto; color: var(--ink-2); }
  .rtitle { flex: 1; min-width: 0; color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px;
            overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rkm { flex: 0 0 auto; color: var(--ink-1); }
  .pick { display: flex; align-items: center; gap: var(--space-2); }
  .lbl, .flabel { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  select, input[type="text"], input[type="number"] { min-height: 44px; padding: 0 var(--space-3); border-radius: var(--r-control);
           border: 1.5px solid var(--border-control); background: var(--surface); color: var(--ink-0); font: 500 var(--fs-body) var(--font-ui);
           min-width: 0; width: 100%; box-sizing: border-box; }
  select:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .pick select { flex: 1; width: auto; }
  .run { min-width: 0; }
  /* Wide: a run and its shoe control on one line, by the list's own width: a desktop's card is half the page. */
  @container (min-width: 600px) {
    .run { display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 320px); align-items: center; column-gap: var(--space-4); }
    .run .err { grid-column: 1 / -1; }
  }
  .form { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-3); border-radius: var(--r-card);
          background: var(--surface-2); border: 1px solid var(--border-1); min-width: 0; }
  .field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .pair .field { flex: 1 1 140px; }
  .pair { display: flex; flex-wrap: wrap; gap: var(--space-3); }
  .unitwrap { display: flex; align-items: center; gap: var(--space-2); }
  .u { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .help { font: 400 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
  .check { display: flex; align-items: center; gap: var(--space-2); min-height: 44px; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
  .check input { width: 20px; height: 20px; accent-color: var(--accent-text); }
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
  .doubles { color: var(--ink-2); }
  /* Which shoe for which run: a row per kind; on a phone the control under the kind, wide beside it. */
  .ktable { display: flex; flex-direction: column; gap: var(--space-2); border-top: 1px solid var(--divider); padding-top: var(--space-3); min-width: 0; }
  /* The three folds here share one look, the small type in ink (Fold.svelte). */
  .ktitle { margin: 0; font: inherit; }
  .khelp { margin: 0; font: 400 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .kinds[hidden] { display: none; }
  .kinds { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .kind { display: flex; flex-direction: column; gap: var(--space-2); border-bottom: 1px solid var(--divider); min-width: 0; }
  .kind:last-child { border-bottom: none; }
  .kwhat { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1 1 auto; }
  .kind > .kwhat { padding: var(--space-3) 0; } /* the test row: no control, so the row's own room */
  /* A kind's row is one control that opens to its shoe's choice; the chevron turns over as it opens. It stands on
     the kind's first line, as the shoe does, however many lines the row's marks take. */
  .khead { display: flex; align-items: flex-start; gap: var(--space-3); width: 100%; min-height: 44px; padding: var(--space-3) 0;
           border: none; background: none; text-align: left; cursor: pointer; color: inherit; border-radius: var(--r-tag); }
  .khead:hover .kshoe { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .khead:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .kchev { flex: 0 0 auto; width: 18px; height: 18px; margin-top: 1px; fill: none; stroke: var(--ink-2); stroke-width: 2;
           stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .kchev.up { transform: rotate(180deg); }
  .kpick { max-width: 320px; }
  /* The kind of run names the row and the shoe is its value, on one line: the kinds are what the eye scans
     down, and a shoe the athlete set stands out in weight among the ones traen's order gives. */
  /* The shoe stays whole on the kind's first line, at the right, and the kind wraps under itself when the two
     do not fit: the shoe dropping to a line of its own read as a broken row (the critic of round 25), and a long
     kind and a long shoe each breaking in two, side by side, as on production on 12-03, cannot happen: the shoe
     never breaks. Past 60 % of the row its name ends in an ellipsis; the row's choice names it whole. */
  .kline { display: grid; grid-template-columns: minmax(0, 1fr) fit-content(60%); align-items: baseline;
           column-gap: var(--space-3); min-width: 0; }
  .klabel { font: 500 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); }
  .kshoe { justify-self: end; max-width: 100%; font: 400 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-1); text-align: right;
           white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kshoe.own { font-weight: 700; color: var(--ink-0); }
  .kshoe.empty { color: var(--ink-2); }
  .ksentence { justify-self: start; font-size: var(--fs-meta); line-height: 1.5; color: var(--ink-2); text-align: left;
               white-space: normal; overflow: visible; }
  .kmarks { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1, 4px) var(--space-2); margin-top: 2px; }
  /* "Set by you" says a state: a word, never a chip (DESIGN.md: chips only to choose). */
  .kset { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); white-space: nowrap; }
  .kmark { font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .kchanged { font-weight: 600; color: var(--ink-1); }
  .kerr { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
</style>
