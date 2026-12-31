<script>
  // Profile's Goals card: what the athlete trains for, and where they change it. A goal's row says its name, its day and
  // how far off that is, the target, or what the goal is for while the athlete has set none, and where its measures
  // stand; the races that lead to an A race stand under it. A row opens in place to its form, with who changed the goal
  // last and a way to take that back, and to the coach's part of it, read here and kept in Memory. Add a goal; drop one
  // and bring it back. The form's rules and the writes are goals.js's: each write answers with every goal as it then
  // stands, shown until the page is read again.
  import Button from "./Button.svelte";
  import Fold from "./Fold.svelte";
  import Parts from "./Parts.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import { tick } from "svelte";
  import { writeError } from "../api.js";
  import { spanLabel } from "../dates.js";
  import { hms } from "../durations.js";
  import {
    BLANK, GOAL_KINDS, PRIORITIES, addGoal, changeGoal, changeWord, formOf, goalBody, undoGoalChange, withRacesBefore,
  } from "../goals.js";
  import { interactions } from "../interactions.svelte.js";
  import { goalLine, measureParts, untilParts } from "../planScreen.js";
  import { routeHash } from "../routes.js";
  import { asLine, capitalised, count, withoutIds } from "../words.js";

  /** The Profile's payload (`ProfilePayload`), or what a write answers of it (`ProfileGoals`). */
  let { profile } = $props();
  const uid = $props.id();

  // The goals as shown: the page's, or what this card's last write answered, until a new page.
  let local = $state(null);
  let lastProfile = null;
  $effect.pre(() => {
    if (profile !== lastProfile) { lastProfile = profile; local = null; }
  });
  const shown = $derived(local ?? profile);
  const goals = $derived(shown.goals ?? []);
  const rows = $derived(withRacesBefore(goals));
  const dropped = $derived(shown.dropped ?? []);

  const day = (iso) => spanLabel(iso, iso, profile.today);
  // How far off a race is: "23 weeks", "9 days", "Today"; nothing for one gone by, nor for a goal with no day.
  function until(g) {
    if (g.on === profile.today) return { value: "Today", unit: null };
    return g.on ? untilParts(profile.today, g.on) : null;
  }

  // One form at a time: a goal's, by its id, or "add". `draft` is what the athlete has touched in it.
  let form = $state(null);
  let draft = $state({});
  const editing = $derived(goals.find((g) => g.id === form) ?? null);
  const values = $derived({ ...(editing ? formOf(editing) : BLANK), ...draft });
  const race = $derived(values.goal_type === "event");
  let busy = $state(null); // what is being written: "save", "drop", "undo", or the dropped goal coming back
  let error = $state(null); // { at, text }: said at the field to put right, or where the write that did not land was pressed
  let droppedOpen = $state(false);

  const put = (id) => document.getElementById(`${uid}-${id}`);
  /** What a field to put right carries beside its value: that it is, and the sentence that says how. */
  const faulty = (at) => (error?.at === at ? { "aria-invalid": "true", "aria-describedby": `${uid}-err-${at}` } : {});
  function openForm(id) {
    form = form === id ? null : id;
    draft = {};
    error = null;
  }
  async function openAdd() {
    openForm("add");
    await tick();
    put("kind")?.querySelector('[aria-pressed="true"]')?.focus();
  }
  async function cancel() {
    const at = form === "add" ? "add" : `row-${form}`;
    form = null;
    await tick();
    put(at)?.focus();
  }

  /** Send one write and show the goals it answers with: whether it landed. */
  async function write(at, send) {
    if (busy) return false;
    busy = at;
    error = null;
    try {
      const answer = await send();
      if (answer.goals) local = answer; // taken, its answer unread: the page read next has it
      interactions.planVersion += 1; // the pages read again
      return true;
    } catch (e) {
      error = { at, text: writeError(e) };
      // The goal changed meanwhile, or is gone: the page is behind, so it is read again under what was typed.
      if (e?.status === 409 || e?.status === 404) interactions.planVersion += 1;
      return false;
    } finally {
      busy = null;
    }
  }
  /** Go to a goal where a write left it: its row, or its way back among the dropped ones. */
  async function goTo(id) {
    const gone = dropped.some((g) => g.id === id);
    if (gone) droppedOpen = true;
    await tick();
    put(`${gone ? "back" : "row"}-${id}`)?.focus();
  }

  async function submit(event) {
    event.preventDefault();
    const goal = editing;
    const { body, field, error: text } = goalBody(values, { goal, today: profile.today });
    if (text) {
      error = { at: field, text };
      const at = put(field);
      (at?.matches("input") ? at : at?.querySelector("input, button"))?.focus();
      return;
    }
    const before = new Set(goals.map((g) => g.id));
    const changed = !goal || Object.keys(body).length > 0;
    if (changed && !(await write("save", () => (goal ? changeGoal(goal, body) : addGoal(body))))) return;
    form = null;
    // The goal added, or the one that already said the same and was answered instead.
    const id = goal?.id ?? (goals.find((g) => !before.has(g.id)) ?? goals.find((g) => g.title === body.title))?.id;
    if (id) goTo(id);
  }
  async function change(at, goal, send) {
    if (await write(at, send)) goTo(goal.id);
  }
</script>

<!-- A goal: its name, its day and how far off that is, then what the athlete aims at, or what the goal is for while
     they have said no target, and where its measures stand. A race the season is built for leads with the weeks to it,
     a key figure; the others say theirs in the text face. -->
{#snippet goalRow(g)}
  {@const left = until(g)}
  {@const open = form === g.id}
  <button type="button" class="goal" class:lead={g.priority === "A"} id="{uid}-row-{g.id}" aria-expanded={open}
          aria-controls="{uid}-open-{g.id}" onclick={() => openForm(g.id)}>
    <span class="gbody">
      <span class="gtitle">{g.title}</span>
      {#if left}
        <span class="left tnum">{#if left.unit}<span class="sr">{"in "}</span>{/if}<span class="num">{left.value}</span>{#if left.unit}<span class="unit">{` ${left.unit}`}</span>{/if}</span>
      {/if}
      <span class="gwhen tnum"><Parts parts={goalLine(g)} /></span>
      {#if g.target_time_s}
        <span class="gsay fig tnum"><span class="lbl">Target</span>{` ${hms(g.target_time_s)}`}</span>
      {/if}
      {#if g.target}
        <span class="gsay clamp">{#if !g.target_time_s}<span class="lbl">Target</span>{" "}{/if}{capitalised(withoutIds(g.target))}</span>
      {:else if g.role && !g.target_time_s}
        <span class="gsay for clamp">{asLine(g.role)}</span>
      {/if}
      {#each g.measures as m, i (i)}
        {@const parts = measureParts(m, day)}
        <span class="gsay fig tnum"><span class="lbl">{parts.label}</span>{parts.figure ? ` ${parts.figure}` : ""}<span class="beside">{parts.beside}</span></span>
      {/each}
    </span>
    <svg class="chev" class:up={open} viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
  </button>
  {#if open}{@render opened(g)}{/if}
{/snippet}

<!-- An opened goal: who changed the athlete's part of it last and what it was, the form, and the coach's part. -->
{#snippet opened(g)}
  <div class="opened" id="{uid}-open-{g.id}">
    {#if g.touched}
      <div class="touched">
        <div class="tsay">
          <p>{changeWord(g.touched)} {day(g.touched.on)}, {g.touched.by}</p>
          {#each g.touched.was as was (was.label)}
            <p class="was clamp">{was.label} was {was.text ? withoutIds(was.text) : "not set"}</p>
          {/each}
        </div>
        {#if g.touched.undo}
          <Button variant="quiet" chevron={false} busy={busy === "undo"} aria-label="Undo the last change of {g.title}"
                  onclick={() => change("undo", g, () => undoGoalChange(g))}>Undo</Button>
        {/if}
      </div>
      {@render said("undo")}
    {/if}
    {@render goalForm()}
    <div class="coachs">
      {#if g.role && (g.target || g.target_time_s)}<p><span class="lbl">What it is for</span> {asLine(g.role)}</p>{/if}
      <a href={routeHash({ kind: "profile", sub: "memory", at: g.id })}>More about this goal in Memory<span aria-hidden="true">{" →"}</span></a>
    </div>
  </div>
{/snippet}

{#snippet said(at)}
  {#if error?.at === at}<p class="err" role="alert" id="{uid}-err-{at}">{error.text}</p>{/if}
{/snippet}

<!-- An answer chosen from a few, each its own button (DESIGN.md, "Selected, one look for each kind"). -->
{#snippet choice(field, options, chosen)}
  <div class="opts">
    {#each options as o (o.id)}
      <button type="button" class="opt" class:on={o.id === chosen} aria-pressed={o.id === chosen}
              onclick={() => (draft[field] = o.id)}>{o.label}</button>
    {/each}
  </div>
{/snippet}

{#snippet clockField(part, word, unit, length)}
  <span class="unitwrap">
    <input type="text" inputmode="numeric" autocomplete="off" maxlength={length} aria-label={word}
           {...faulty("time")}
           bind:value={() => values.time[part], (text) => (draft.time = { ...values.time, [part]: text })} />
    <span class="u" aria-hidden="true">{unit}</span>
  </span>
{/snippet}

{#snippet goalForm()}
  <form class="form" onsubmit={submit} novalidate aria-label={editing ? "Change the goal" : "Add a goal"}>
    {#if !editing}
      <div class="field" id="{uid}-kind" role="group" aria-labelledby="{uid}-kindname">
        <span class="flabel" id="{uid}-kindname">What kind of goal?</span>
        {@render choice("goal_type", GOAL_KINDS, values.goal_type)}
        <span class="help">{GOAL_KINDS.find((k) => k.id === values.goal_type).line}</span>
      </div>
    {/if}
    <div class="field">
      <label class="flabel" for="{uid}-title">Name</label>
      <input id="{uid}-title" type="text" maxlength="120" autocomplete="off" {...faulty("title")}
             bind:value={() => values.title, (text) => (draft.title = text)} />
      {@render said("title")}
    </div>
    {#if race}
      <div class="pair">
        <div class="field">
          <label class="flabel" for="{uid}-on">Day</label>
          <input id="{uid}-on" type="date" min={profile.today} {...faulty("on")}
                 bind:value={() => values.on, (iso) => (draft.on = iso)} />
          {@render said("on")}
        </div>
        <div class="field" id="{uid}-priority" role="group" aria-labelledby="{uid}-priorityname">
          <span class="flabel" id="{uid}-priorityname">Priority <small>A matters most</small></span>
          {@render choice("priority", PRIORITIES, values.priority)}
          {@render said("priority")}
        </div>
      </div>
      <div class="field" id="{uid}-time" role="group" aria-labelledby="{uid}-timename">
        <span class="flabel" id="{uid}-timename">Target time <small>optional</small></span>
        <div class="clock">
          {@render clockField("h", "Hours", "h", 3)}
          {@render clockField("min", "Minutes", "min", 2)}
          {@render clockField("s", "Seconds", "s", 2)}
        </div>
        {@render said("time")}
      </div>
    {/if}
    <div class="field">
      <label class="flabel" for="{uid}-target">Target, in your own words <small>optional</small></label>
      <textarea id="{uid}-target" rows="2" maxlength="600" aria-describedby={race ? undefined : `${uid}-targethelp`}
                bind:value={() => values.target, (text) => (draft.target = text)}></textarea>
      {#if !race}<span class="help" id="{uid}-targethelp">What counts as reaching it.</span>{/if}
    </div>
    {@render said("save")}
    {@render said("drop")}
    <div class="acts">
      <Button type="submit" variant="primary" chevron={false} busy={busy === "save"}>{editing ? "Save" : "Add goal"}</Button>
      <Button variant="quiet" chevron={false} onclick={cancel}>Cancel</Button>
      <!-- A race whose day has passed could not be brought back: how it went is the coach's to record. -->
      {#if editing && !(editing.on < profile.today)}
        {@const goal = editing}
        <span class="drop">
          <Button variant="quiet" chevron={false} busy={busy === "drop"}
                  onclick={() => change("drop", goal, () => changeGoal(goal, { dropped: true }))}>Drop goal</Button>
        </span>
      {/if}
    </div>
    <p class="help">{editing ? "Planned sessions stay as they are. Your coach sees the change when it next plans."
      : "Your coach sees it when it next plans."}</p>
  </form>
{/snippet}

<section class="card" aria-labelledby="{uid}-goals">
  <SectionHeader title="Goals" id="{uid}-goals" />
  {#if rows.length}
    <ul class="goals">
      {#each rows as { goal, before } (goal.id)}
        <li>
          {@render goalRow(goal)}
          {#if before.length}
            <ul class="before" aria-label="Races before {goal.title}">
              {#each before as g (g.id)}<li>{@render goalRow(g)}</li>{/each}
            </ul>
          {/if}
        </li>
      {/each}
    </ul>
  {:else if !shown.goals_unreadable}
    <p class="hint">No goals yet. Add what you are training for, or tell your coach.</p>
  {/if}
  {#if shown.thresholds_note}<p class="hint">{shown.thresholds_note}</p>{/if}
  {#if shown.goals_unreadable}
    <p class="hint">{count(shown.goals_unreadable, "goal")} could not be read and {shown.goals_unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}

  <div class="add">
    {#if form === "add"}
      {@render goalForm()}
    {:else}
      <Button id="{uid}-add" variant="secondary" full chevron={false} onclick={openAdd}>Add a goal</Button>
    {/if}
  </div>

  {#if dropped.length}
    <div class="dropped">
      <Fold open={droppedOpen} controls="{uid}-dropped" ontoggle={() => (droppedOpen = !droppedOpen)}>
        Dropped goals ({dropped.length})
      </Fold>
      <ul class="goals" id="{uid}-dropped" hidden={!droppedOpen} aria-label="Dropped goals">
        {#each dropped as g (g.id)}
          <li>
            <div class="gone">
              <div class="gbody">
                <span class="gtitle">{g.title}</span>
                <span class="gwhen tnum"><Parts parts={g.on ? goalLine(g) : [capitalised(g.goal_type)]} /></span>
                <span class="gwhen tnum">Dropped {day(g.dropped_on)}, {g.by}</span>
              </div>
              <Button id="{uid}-back-{g.id}" variant="quiet" chevron={false} busy={busy === g.id} aria-label="Bring back {g.title}"
                      onclick={() => change(g.id, g, () => changeGoal(g, { dropped: false }))}>Bring back</Button>
            </div>
            {@render said(g.id)}
          </li>
        {/each}
      </ul>
    </div>
  {/if}
</section>

<style>
  .card { padding: var(--space-4) var(--space-5) var(--space-5); display: flex; flex-direction: column; }
  .hint { margin: var(--space-3) 0 0; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }

  /* A goal's row, the whole of it one control that opens it: the title and how far off it is on one line, the rest
     under the title, and the chevron at the row's middle. */
  .goals { list-style: none; margin: 0; padding: 0; }
  .goals[hidden] { display: none; }
  .goals > li { padding: var(--space-1) 0; min-width: 0; }
  .goals > li + li, .before > li + li { border-top: 1px solid var(--divider); }
  .goal { display: flex; align-items: center; gap: var(--space-3); width: 100%; min-height: 48px; padding: var(--space-2) 0;
          border: none; background: none; color: inherit; text-align: left; cursor: pointer; border-radius: var(--r-tag); }
  .goal:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .gbody { flex: 1 1 auto; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: baseline;
           gap: var(--space-1) var(--space-3); }
  .gbody > * { grid-column: 1 / -1; min-width: 0; }
  .gtitle { font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .gbody > .gtitle { grid-column: 1; }
  .lead .gtitle { font-size: var(--fs-lead); font-weight: 700; }
  .gbody > .left { grid-column: 2; justify-self: end; font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  /* The `font` shorthand resets the tabular figures, so they come after it (as FigureBlock's do). */
  .lead .num { font: var(--fw-figure) var(--fs-figure-sm)/1 var(--font-display); font-stretch: var(--display-stretch);
               font-variant-numeric: tabular-nums; color: var(--ink-0); }
  .unit { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .gwhen { font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); }
  /* The title leads and a figure is bold; the athlete's words are read, not shouted (a target may be a sentence). */
  .gsay { font: 500 var(--fs-ui)/1.45 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .gsay.fig { font-weight: 600; }
  .gsay.for { font-weight: 400; color: var(--ink-1); }
  .lbl { margin-right: var(--space-1); }
  .lbl, .beside { font-weight: 500; font-size: var(--fs-small); color: var(--ink-2); }
  /* A long text says its first lines (a screen reader hears it whole); its field, or the goal's entry, says it all. */
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round;
          stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .chev.up { transform: rotate(180deg); }

  /* The races that lead to an A race: under it, set in behind a line that runs down from it. */
  .before { list-style: none; margin: 0 0 var(--space-2); padding: 0 0 0 var(--space-4); border-left: 2px solid var(--border-2); }

  /* An opened goal: what changed last, the form's panel, the coach's part. */
  .opened { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-1) 0 var(--space-3); }
  .touched { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
  .tsay { min-width: 0; padding-top: 11px; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-1); }
  .tsay p, .coachs p { margin: 0; overflow-wrap: anywhere; }
  .tsay .was { color: var(--ink-2); }
  .coachs { font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); }
  .coachs a { display: inline-flex; align-items: center; gap: 4px; min-height: 44px; font: 600 var(--fs-meta) var(--font-ui);
              color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .coachs a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }

  /* The form, as the shoe's (ShoesCard): its fields 44 px, the control's edge, the body size (no zoom on a phone). */
  .form { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-3); border-radius: var(--r-card);
          background: var(--surface-2); border: 1px solid var(--border-1); min-width: 0; }
  .field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
  .pair { display: flex; flex-wrap: wrap; gap: var(--space-3); }
  .pair .field { flex: 1 1 160px; }
  .flabel { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .flabel small { margin-left: var(--space-1); font: 500 var(--fs-caption) var(--font-ui); }
  .opts { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .opt { min-width: 52px; min-height: 44px; padding: 0 var(--space-3); border: 1.5px solid var(--border-control); border-radius: var(--r-control);
         background: var(--surface); color: var(--ink-0); font: 600 var(--fs-small) var(--font-ui); cursor: pointer; }
  .opt.on { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); background: var(--accent-chip-bg); font-weight: 700; }
  .opt:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  input, textarea { min-height: 44px; min-width: 0; width: 100%; box-sizing: border-box; padding: 0 var(--space-3);
                    border-radius: var(--r-control); border: 1.5px solid var(--border-control); background: var(--surface);
                    color: var(--ink-0); font: 500 var(--fs-body) var(--font-ui); }
  textarea { field-sizing: content; min-height: 72px; padding: var(--space-2) var(--space-3); border-radius: var(--r-inner);
             resize: vertical; line-height: 1.45; }
  input:focus-visible, textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  input[aria-invalid="true"] { border-color: var(--missed); }
  /* Safari centres a date's value in its box; it reads from the left as the fields around it do. */
  input[type="date"]::-webkit-date-and-time-value { text-align: left; }
  /* Three equal boxes, each with its unit inside at its end. */
  .clock { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); max-width: 300px; }
  .unitwrap { position: relative; min-width: 0; }
  .u { position: absolute; right: var(--space-3); top: 0; bottom: 0; display: flex; align-items: center; pointer-events: none;
       font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .help { margin: 0; font: 400 var(--fs-caption)/1.4 var(--font-ui); color: var(--ink-2); }
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .drop { margin-left: auto; }

  .add { margin-top: var(--space-3); }
  .dropped { margin-top: var(--space-3); }
  .gone { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-1) 0; }
  .gone > :global(.btn) { flex: 0 0 auto; white-space: nowrap; }
  .gone .gtitle { color: var(--ink-1); }

  /* Under a pointer alone: a tap leaves its hover behind on a phone. */
  @media (hover: hover) and (pointer: fine) {
    .goal:hover .gtitle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
    .opt:not(.on):hover { background: var(--surface-2); }
    .coachs a:hover { text-decoration-thickness: 2px; }
  }
</style>
