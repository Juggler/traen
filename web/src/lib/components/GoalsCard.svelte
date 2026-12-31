<script>
  // Profile's Goals card: what the athlete trains for, and where they change it. A goal's row says its name, its day and
  // how far off that is, the target, or what the goal is for while the athlete has set none, and where its measures
  // stand; the races that lead to an A race stand under it. A row opens in place to its form (editInPlace.svelte.js),
  // with who changed the goal last and a way to take that back, and to the coach's part of it, read here and kept in
  // Memory. Add a goal; drop one and bring it back. The form's rules and the writes are goals.js's.
  import Button from "./Button.svelte";
  import Fold from "./Fold.svelte";
  import Parts from "./Parts.svelte";
  import SectionHeader from "./SectionHeader.svelte";
  import Choice from "./edit/Choice.svelte";
  import EditError from "./edit/EditError.svelte";
  import EditForm from "./edit/EditForm.svelte";
  import LastChange from "./edit/LastChange.svelte";
  import { spanLabel } from "../dates.js";
  import { hms } from "../durations.js";
  import { editInPlace } from "../editInPlace.svelte.js";
  import {
    BLANK, GOAL_KINDS, PRIORITIES, addGoal, changeGoal, formOf, goalBody, undoGoalChange, withRacesBefore,
  } from "../goals.js";
  import { goalLine, measureParts, untilParts } from "../planScreen.js";
  import { routeHash } from "../routes.js";
  import { asLine, capitalised, count, withoutIds } from "../words.js";

  /** The Profile's payload (`ProfilePayload`); a write answers with what is this card's of it (`ProfileGoals`). */
  let { profile } = $props();
  const uid = $props.id();
  const edit = editInPlace(uid, () => profile);
  const { view, idOf } = edit;

  const goals = $derived(edit.shown.goals ?? []);
  const rows = $derived(withRacesBefore(goals));
  const dropped = $derived(edit.shown.dropped ?? []);
  let droppedOpen = $state(false);

  const day = (iso) => spanLabel(iso, iso, profile.today);
  // How far off a race is: "23 weeks", "9 days", "Today"; nothing for one gone by, nor for a goal with no day.
  function until(g) {
    if (g.on === profile.today) return { value: "Today", unit: null };
    return g.on ? untilParts(profile.today, g.on) : null;
  }

  // The form that is open: a goal's, or a new one's ("add").
  const editing = $derived(goals.find((g) => g.id === view.open) ?? null);
  const values = $derived({ ...(editing ? formOf(editing) : BLANK), ...view.draft });
  const race = $derived(values.goal_type === "event");

  async function openAdd() {
    edit.toggle("add");
    await edit.focus("kind-chosen");
  }
  /** Go to a goal where a write left it: its row, or its way back among the dropped ones. */
  function goTo(id) {
    const gone = dropped.some((g) => g.id === id);
    if (gone) droppedOpen = true;
    return edit.focus(`${gone ? "back" : "by"}-${id}`);
  }

  async function submit(event) {
    event.preventDefault();
    const goal = editing;
    const { body, field, error } = goalBody(values, { goal, today: profile.today });
    if (error) {
      edit.fault(field, error);
      return;
    }
    const before = new Set(goals.map((g) => g.id));
    const changed = !goal || Object.keys(body).length > 0;
    if (changed && !(await edit.write("save", () => (goal ? changeGoal(goal, body) : addGoal(body))))) return;
    view.open = null;
    // The goal added, or the one that already said the same and was answered instead.
    const id = goal?.id ?? (goals.find((g) => !before.has(g.id)) ?? goals.find((g) => g.title === body.title))?.id;
    if (id) goTo(id);
  }
  async function change(at, goal, send) {
    if (await edit.write(at, send)) goTo(goal.id);
  }
</script>

<!-- A goal: its name, its day and how far off that is, then what the athlete aims at, or what the goal is for while
     they have said no target, and where its measures stand. A race the season is built for leads with the weeks to it,
     a key figure; the others say theirs in the text face. -->
{#snippet goalRow(g)}
  {@const left = until(g)}
  {@const open = view.open === g.id}
  <button type="button" class="goal" class:lead={g.priority === "A"} id={idOf(`by-${g.id}`)} aria-expanded={open}
          aria-controls={idOf(`open-${g.id}`)} onclick={() => edit.toggle(g.id)}>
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
  <div class="opened" id={idOf(`open-${g.id}`)}>
    {#if g.touched}
      <LastChange touched={g.touched} of={g.title} today={profile.today} {edit}
                  onundo={() => change("undo", g, () => undoGoalChange(g))} />
    {/if}
    {@render goalForm()}
    <div class="coachs">
      {#if g.role && (g.target || g.target_time_s)}<p><span class="lbl">What it is for</span> {asLine(g.role)}</p>{/if}
      <a href={routeHash({ kind: "profile", sub: "memory", at: g.id })}>More about this goal in Memory<span aria-hidden="true">{" →"}</span></a>
    </div>
  </div>
{/snippet}

{#snippet clockField(part, word, unit, length)}
  <span class="unitwrap">
    <input type="text" inputmode="numeric" autocomplete="off" maxlength={length} aria-label={word}
           {...edit.marks("time")}
           bind:value={() => values.time[part], (text) => (view.draft.time = { ...values.time, [part]: text })} />
    <span class="u" aria-hidden="true">{unit}</span>
  </span>
{/snippet}

{#snippet goalForm()}
  {@const goal = editing}
  <!-- A race whose day has passed could not be brought back: how it went is the coach's to record. -->
  {@const drop = goal && !(goal.on < profile.today)
    ? { label: "Drop goal", act: () => change("remove", goal, () => changeGoal(goal, { dropped: true })) } : null}
  <EditForm {edit} label={goal ? "Change the goal" : "Add a goal"} save={goal ? "Save" : "Add goal"} onsave={submit}
            takeaway={drop} foot={goal ? "Planned sessions stay as they are. Your coach sees the change when it next plans."
              : "Your coach sees it when it next plans."}>
    {#if !goal}
      <div class="field" role="group" aria-labelledby={idOf("kindname")}>
        <span class="flabel" id={idOf("kindname")}>What kind of goal?</span>
        <Choice options={GOAL_KINDS} chosen={values.goal_type} chosenId={idOf("kind-chosen")}
                onchoose={(kind) => (view.draft.goal_type = kind)} />
        <span class="help">{GOAL_KINDS.find((k) => k.id === values.goal_type).line}</span>
      </div>
    {/if}
    <div class="field">
      <label class="flabel" for={idOf("title")}>Name</label>
      <input id={idOf("title")} type="text" maxlength="120" autocomplete="off" {...edit.marks("title")}
             bind:value={() => values.title, (text) => (view.draft.title = text)} />
      <EditError {edit} at="title" />
    </div>
    {#if race}
      <div class="pair">
        <div class="field">
          <label class="flabel" for={idOf("on")}>Day</label>
          <input id={idOf("on")} type="date" min={profile.today} {...edit.marks("on")}
                 bind:value={() => values.on, (iso) => (view.draft.on = iso)} />
          <EditError {edit} at="on" />
        </div>
        <div class="field" id={idOf("priority")} role="group" aria-labelledby={idOf("priorityname")}>
          <span class="flabel" id={idOf("priorityname")}>Priority <small>A matters most</small></span>
          <Choice options={PRIORITIES} chosen={values.priority} onchoose={(p) => (view.draft.priority = p)} />
          <EditError {edit} at="priority" />
        </div>
      </div>
      <div class="field" id={idOf("time")} role="group" aria-labelledby={idOf("timename")}>
        <span class="flabel" id={idOf("timename")}>Target time <small>optional</small></span>
        <div class="clock">
          {@render clockField("h", "Hours", "h", 3)}
          {@render clockField("min", "Minutes", "min", 2)}
          {@render clockField("s", "Seconds", "s", 2)}
        </div>
        <EditError {edit} at="time" />
      </div>
    {/if}
    <div class="field">
      <label class="flabel" for={idOf("target")}>Target, in your own words <small>optional</small></label>
      <textarea id={idOf("target")} rows="2" maxlength="600" aria-describedby={race ? undefined : idOf("targethelp")}
                bind:value={() => values.target, (text) => (view.draft.target = text)}></textarea>
      {#if !race}<span class="help" id={idOf("targethelp")}>What counts as reaching it.</span>{/if}
    </div>
  </EditForm>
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
  {:else if !edit.shown.goals_unreadable}
    <p class="hint">No goals yet. Add what you are training for, or tell your coach.</p>
  {/if}
  {#if edit.shown.thresholds_note}<p class="hint">{edit.shown.thresholds_note}</p>{/if}
  {#if edit.shown.goals_unreadable}
    <p class="hint">{count(edit.shown.goals_unreadable, "goal")} could not be read and {edit.shown.goals_unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}

  <div class="add">
    {#if view.open === "add"}
      {@render goalForm()}
    {:else}
      <Button id={idOf("by-add")} variant="secondary" full chevron={false} onclick={openAdd}>Add a goal</Button>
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
              <Button id={idOf(`back-${g.id}`)} variant="quiet" chevron={false} busy={view.busy === g.id} aria-label="Bring back {g.title}"
                      onclick={() => change(g.id, g, () => changeGoal(g, { dropped: false }))}>Bring back</Button>
            </div>
            <EditError {edit} at={g.id} />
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
  .coachs { font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); }
  .coachs p { margin: 0; overflow-wrap: anywhere; }
  .coachs a { display: inline-flex; align-items: center; gap: 4px; min-height: 44px; font: 600 var(--fs-meta) var(--font-ui);
              color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .coachs a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  /* Three equal boxes, each with its unit inside at its end. */
  .clock { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); max-width: 300px; }
  .unitwrap { position: relative; min-width: 0; }
  .u { position: absolute; right: var(--space-3); top: 0; bottom: 0; display: flex; align-items: center; pointer-events: none;
       font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }

  .add { margin-top: var(--space-3); }
  .dropped { margin-top: var(--space-3); }
  .gone { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-1) 0; }
  .gone > :global(.btn) { flex: 0 0 auto; white-space: nowrap; }
  .gone .gtitle { color: var(--ink-1); }

  /* Under a pointer alone: a tap leaves its hover behind on a phone. */
  @media (hover: hover) and (pointer: fine) {
    .goal:hover .gtitle { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
    .coachs a:hover { text-decoration-thickness: 2px; }
  }
</style>
