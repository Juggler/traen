<script>
  // Profile's My week: what the athlete can do when, which they change here and a coach writes only as they said it
  // (`MyWeek`, traen/pages/dashboard/schedule.py). The most each weekday holds, drawn as seven bars with the fixed
  // sessions filling them from below; those sessions, a row each; and what lies ahead, trips and closures. The bars'
  // form opens from Edit and an entry's from its row, in place, each with who changed it last and a way to take that
  // back; an entry taken out folds under the card with its way back (ownEntries.svelte.js). What a form asks and sends
  // is myWeek.js's; what it all means for a planned day is said on the Calendar.
  import Button from "./Button.svelte";
  import OpenRow from "./OpenRow.svelte";
  import ProfileCard from "./ProfileCard.svelte";
  import Choice from "./edit/Choice.svelte";
  import EditError from "./edit/EditError.svelte";
  import EditForm from "./edit/EditForm.svelte";
  import Field from "./edit/Field.svelte";
  import LastChange from "./edit/LastChange.svelte";
  import Removed from "./edit/Removed.svelte";
  import { timeParts, timeText } from "../durations.js";
  import {
    BLANK, LIES, SPORTS, WEEKDAYS, entryParts, formOf, readForm, standing, timeChoices, weekBars, weekText, whenText,
  } from "../myWeek.js";
  import { ownEntries } from "../ownEntries.svelte.js";
  import { count, unbroken } from "../words.js";

  /** The Profile's payload (`ProfilePayload`), whose `my_week` this is; a write answers with that part as it then stands. */
  let { profile } = $props();
  const uid = $props.id();
  // The form that is open: the time per day's ("time", which stands once at most), a new entry's by its type ("fixed",
  // "dates"), or an entry's by its id.
  const own = ownEntries(uid, () => profile.my_week, {
    route: "/api/schedule", standing, removed: (week) => week.removed, adds: Object.keys(BLANK),
    formName: (entry) => (entry.schedule_type === "time" ? "time" : entry.id),
  });
  const { edit } = own;
  const { view, idOf } = edit;
  const week = $derived(edit.shown);
  const bars = $derived(weekBars(week));
  const editing = $derived(own.editing);
  const type = $derived(editing?.schedule_type ?? view.open);
  const values = $derived.by(() => {
    const base = editing ? formOf(editing) : BLANK[type];
    // Day by day, so a day changed elsewhere meanwhile shows through beside the ones touched here.
    return type === "time" ? { ...base, ...view.draft, minutes: { ...base.minutes, ...view.draft.minutes } } : { ...base, ...view.draft };
  });

  /** The working week is alike for most: one tap instead of four more choices. */
  const WORKDAYS = ["tue", "wed", "thu", "fri"];
  function sameAsMonday() {
    view.draft.minutes = { ...view.draft.minutes, ...Object.fromEntries(WORKDAYS.map((day) => [day, values.minutes.mon])) };
  }

  /** What an entry taken out said, in a line. */
  const saidOf = (e) => (e.schedule_type === "time" ? weekText(e.day_minutes)
    : e.schedule_type === "fixed" ? `${WEEKDAYS.find((d) => d.id === e.weekday).label}, ${timeText(e.minutes)}` : whenText(e, profile.today));
</script>

{#snippet lastChange(entry, of)}
  {#if entry.touched}<LastChange touched={entry.touched} {of} today={profile.today} {edit} onundo={() => own.undo(entry)} />{/if}
{/snippet}

{#snippet field(name, label, more = {})}
  <Field {edit} {name} {label} {...more} bind:value={() => values[name], (said) => (view.draft[name] = said)} />
{/snippet}

{#snippet choiceField(name, label, options)}
  <div class="field" id={idOf(name)} role="group" aria-labelledby={idOf(`${name}-name`)}>
    <span class="flabel" id={idOf(`${name}-name`)}>{label}</span>
    <Choice {options} tight={options === WEEKDAYS} chosen={values[name]} onchoose={(id) => (view.draft[name] = id)} />
    <EditError {edit} at={name} />
  </div>
{/snippet}

<!-- The most each weekday holds: Monday to Friday in one column, the weekend beside it. Every day offers each time the
     week holds, so Monday's can be another day's whatever it is. -->
{#snippet timeFields()}
  {@const times = timeChoices(...Object.values(editing?.day_minutes ?? {}))}
  <p class="help">The most you can train each day, strength and rehab included. Travel and changing don't count.</p>
  <div class="field" id={idOf("minutes")} role="group" aria-label="Time per day">
    <div class="days">
      {#each WEEKDAYS as day (day.id)}
        <label class="day"><span class="flabel" aria-hidden="true">{day.label}</span>
          <select aria-label={day.name} {...edit.marks("minutes")}
                  bind:value={() => values.minutes[day.id] ?? "", (m) => (view.draft.minutes = { ...view.draft.minutes, [day.id]: m })}>
            <option value="">Not set</option>
            <option value="0">No time</option>
            {#each times as time (time.value)}<option value={time.value}>{time.label}</option>{/each}
          </select>
        </label>
      {/each}
      {#if values.minutes.mon && WORKDAYS.some((day) => values.minutes[day] !== values.minutes.mon)}
        <div class="same">
          <Button variant="quiet" chevron={false} onclick={sameAsMonday}>Use Mon's time Tue–Fri</Button>
        </div>
      {/if}
    </div>
    <EditError {edit} at="minutes" />
  </div>
{/snippet}

{#snippet fixedFields()}
  {@render field("title", "Name", { maxlength: 120 })}
  {@render choiceField("weekday", "Day", WEEKDAYS)}
  {@render choiceField("sport", "Sport", SPORTS)}
  {@render field("minutes", "How long, in minutes", { inputmode: "numeric", maxlength: 4, short: true })}
  <label class="check">
    <input type="checkbox" bind:checked={() => values.coached, (on) => (view.draft.coached = on)} />
    <span>With a coach, who sets the work</span>
  </label>
{/snippet}

{#snippet datesFields()}
  {@const stated = editing?.minutes ?? null}
  {@render field("title", "Name", { maxlength: 120 })}
  {@render choiceField("lies", "When", LIES)}
  {#if values.lies === "words"}
    {@render field("when", "Roughly when", { maxlength: 120, help: "It counts on no day until you set the dates." })}
  {:else}
    <div class="pair">
      {@render field("starts_on", "First day", { type: "date" })}
      {#if values.lies === "days"}
        {@render field("ends_on", "Last day", { type: "date", min: values.starts_on > profile.today ? values.starts_on : profile.today })}
      {/if}
    </div>
  {/if}
  <div class="field">
    <label class="flabel" for={idOf("minutes")}>Training time per day</label>
    <select id={idOf("minutes")} bind:value={() => values.minutes, (m) => (view.draft.minutes = m)}>
      <option value="">Not set</option>
      <option value="usual">As usual</option>
      <option value="0">No time</option>
      {#each timeChoices(stated) as time (time.value)}<option value={time.value}>{time.label}</option>{/each}
    </select>
  </div>
  <div class="field" role="group" aria-labelledby={idOf("closed-name")}>
    <span class="flabel" id={idOf("closed-name")}>Closed or out of reach <small>optional</small></span>
    <Choice options={SPORTS.filter((s) => s.id !== "other" || editing?.sports_closed.includes("other"))} chosen={values.sports_closed}
            onchoose={(id) => (view.draft.sports_closed = values.sports_closed.includes(id)
              ? values.sports_closed.filter((s) => s !== id) : [...values.sports_closed, id])} />
  </div>
{/snippet}

{#snippet entryForm(label)}
  {@const was = editing}
  <EditForm {edit} {label} save={was || type === "time" ? "Save" : "Add"}
            onsave={(event) => own.submit(event, readForm(type, values, { was, today: profile.today }))}
            takeaway={was ? { label: "Remove", act: () => own.takeOut("remove", was) } : null}
            foot={was ? "Planned sessions stay as they are. Your coach sees the change when it next plans."
              : "Your coach sees it when it next plans."}>
    {#if type === "time"}{@render timeFields()}{:else if type === "fixed"}{@render fixedFields()}{:else}{@render datesFields()}{/if}
    {@render field("note", "Note", { type: "note", optional: true, maxlength: 300 })}
  </EditForm>
{/snippet}

<!-- An entry's row: when it is, its name, and what there is to know. -->
{#snippet entryRow(e)}
  {@const weekday = WEEKDAYS.find((d) => d.id === e.weekday)}
  <OpenRow id={idOf(`by-${e.id}`)} controls={idOf(`open-${e.id}`)} open={view.open === e.id} ontoggle={() => edit.toggle(e.id)}
           when={weekday?.label ?? whenText(e, profile.today)} whenSaid={weekday?.name}
           name={weekday ? unbroken(`${e.title}, ${timeText(e.minutes)}`) : e.title} parts={entryParts(e)} note={e.note}>
    {@render lastChange(e, e.title)}
    {@render entryForm(`Change ${e.title}`)}
  </OpenRow>
{/snippet}

<!-- One kind of entry: its name with Add beside it, its rows, or what goes here while there are none. -->
{#snippet entryList(name, title, add, entries, empty)}
  <div class="group">
    <div class="head">
      <h3 class="title" id={idOf(`${name}-title`)}>{#if name === "fixed" && week.time}<span class="swatch" aria-hidden="true"></span>{/if}{title}</h3>
      <Button id={idOf(`by-${name}`)} variant="quiet" chevron={false} aria-label={add} aria-expanded={view.open === name}
              onclick={() => own.openNew(name, "title")}>Add</Button>
    </div>
    {#if view.open === name}<div class="opened">{@render entryForm(add)}</div>{/if}
    {#if entries.length}
      <ul class="rows" aria-labelledby={idOf(`${name}-title`)}>{#each entries as e (e.id)}{@render entryRow(e)}{/each}</ul>
    {:else if view.open !== name}
      <p class="hint">{empty}</p>
    {/if}
  </div>
{/snippet}

<ProfileCard title="My week" id={idOf("name")}>
  {#snippet beside()}
    {#if week.time}
      <Button id={idOf("by-time")} variant="quiet" chevron={false} aria-label="Edit your time per day" aria-expanded={view.open === "time"}
              onclick={() => edit.toggle("time")}>Edit</Button>
    {/if}
  {/snippet}

  {#if view.open === "time"}
    <div class="opened">
      {#if week.time}{@render lastChange(week.time, "your time per day")}{/if}
      {@render entryForm("Your time per day")}
    </div>
  {:else if week.time}
    <p class="hint">At most per day, strength and rehab included</p>
    <ol class="bars" aria-label="At most per day">
      {#each bars as day (day.id)}
        <li>
          <span class="sr">{day.name}: {day.most == null ? "not set" : timeText(day.most)}{day.fixed ? `, fixed sessions ${timeText(day.fixed)}` : ""}</span>
          <span class="most" aria-hidden="true">{#if day.most == null}–{:else}{@const time = timeParts(day.most)}{time.value}<small>{` ${time.unit}`}</small>{/if}</span>
          <span class="bar" class:unset={day.most == null} class:over={day.taken > day.height} aria-hidden="true" style:--most={day.height} style:--taken={day.taken}></span>
          <span class="day-name" aria-hidden="true">{day.label}</span>
        </li>
      {/each}
    </ol>
    {#if week.time.note}<p class="note">{week.time.note}</p>{/if}
  {:else}
    <p class="hint">Say how much time each day holds, which sessions are fixed and when you are away. Your coach plans inside it.</p>
    <Button id={idOf("by-time")} variant="secondary" full chevron={false} onclick={() => edit.toggle("time")}>Set your time per day</Button>
  {/if}

  {@render entryList("fixed", "Fixed sessions", "Add a fixed session", week.fixed,
                     "A club night or a class that is on the same day every week.")}
  {@render entryList("dates", "Coming up", "Add a trip or a closure", week.dates, "Trips, holidays, and days a pool or a gym is closed.")}

  {#if own.lost}<p class="hint gap" role="status">What you had open is no longer in your week.</p>{/if}
  {#if week.unreadable}
    <p class="hint gap">{count(week.unreadable, "entry", "entries")} could not be read and {week.unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}

  <Removed {own} today={profile.today} nameOf={(e) => e.title ?? "Time per day"} {saidOf} />
</ProfileCard>

<style>
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px; }
  .title { display: flex; align-items: center; gap: var(--space-2); margin: 0; font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); }
  .hint + :global(.btn) { margin-top: var(--space-3); }

  /* The week as seven bars on one floor, each as tall as the day's time, its fixed sessions filling it from below. A
     day not stated has a dash and no bar; one with no time keeps the floor's line. */
  .bars { --tallest: 76px; list-style: none; margin: var(--space-3) 0 0; padding: 0; display: grid;
          grid-template-columns: repeat(7, minmax(0, 1fr)); gap: var(--space-2); align-items: end; }
  .bars li { display: flex; flex-direction: column; align-items: center; gap: 6px; min-width: 0; position: relative; }
  .most { font: 700 var(--fs-ui)/1 var(--font-display); font-stretch: var(--display-stretch); font-variant-numeric: tabular-nums;
          color: var(--ink-0); white-space: nowrap; }
  .most small { font: 500 var(--fs-caption) var(--font-ui); font-stretch: normal; color: var(--ink-2); }
  .bar { position: relative; width: 100%; height: calc(max(var(--most), var(--taken)) * var(--tallest)); min-height: 2px; }
  .bar::before, .bar::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; border-radius: var(--r-bar); }
  .bar::before { height: calc(var(--most) * var(--tallest)); min-height: 2px; background: var(--surface-2); box-shadow: inset 0 0 0 1px var(--border-2); }
  .bar::after { height: calc(var(--taken) * var(--tallest)); background: var(--chart-bar); border-radius: 0 0 var(--r-bar) var(--r-bar); }
  .bar.over::after { border-radius: var(--r-bar); }
  .bar.unset::before { display: none; }
  .day-name { font: 500 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .swatch { width: 10px; height: 10px; border-radius: 3px; background: var(--chart-bar); }
  .note { margin: var(--space-3) 0 0; font: 400 var(--fs-small)/1.5 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }

  .group { margin-top: var(--space-3); }
  .opened { display: flex; flex-direction: column; gap: var(--space-3); padding: 0 0 var(--space-3); }

  /* The time per day's form: the working week down one column, the weekend down the other; one column where a phone is
     too narrow for "No time" in half of it. */
  .days { display: grid; grid-auto-flow: column; grid-template-rows: repeat(5, auto); grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: var(--space-2) var(--space-3); }
  .day { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
  .day .flabel { flex: 0 0 28px; }
  .days .day select { padding: 0 var(--space-2); }
  .same { grid-column: 2; grid-row: 3 / span 2; }
  @media (max-width: 369px) {
    .days { grid-auto-flow: row; grid-template-rows: none; grid-template-columns: minmax(0, 1fr); }
    .same { grid-column: auto; grid-row: auto; }
  }
  .check { display: flex; align-items: center; gap: var(--space-2); min-height: 44px; font: 500 var(--fs-small) var(--font-ui); color: var(--ink-1); cursor: pointer; }
  .check input { flex: 0 0 auto; width: 20px; height: 20px; margin: 0; accent-color: var(--accent-text); }
</style>
