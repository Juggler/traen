<script>
  // Profile's Body: Garmin's newest readings, the figures Stats leads with, or what the athlete stated where nothing
  // newer was measured (`ProfileBody`, traen/pages/dashboard/profile.py). Under them who they are, their day of birth
  // and height, which they state here, as they do a weight of today where no scale measures it; the form opens in place
  // (editInPlace.svelte.js), and what it asks and sends is ownProfile.js's. The thresholds are on Zones, beside the
  // tables they set.
  import Button from "./Button.svelte";
  import ProfileCard from "./ProfileCard.svelte";
  import EditForm from "./edit/EditForm.svelte";
  import Field from "./edit/Field.svelte";
  import { spanLabel } from "../dates.js";
  import { editInPlace } from "../editInPlace.svelte.js";
  import { readStated, stateValues, statedOf } from "../ownProfile.js";
  import { routeHash } from "../routes.js";

  /** The Profile's payload (`ProfilePayload`); a write answers with what is this card's of it. */
  let { profile } = $props();
  const uid = $props.id();
  const edit = editInPlace(uid, () => profile);
  const { view, idOf } = edit;
  const body = $derived(edit.shown.body ?? []);
  const you = $derived(edit.shown.you);
  // Where the figures come from is said once, at the card's head; a row that differs from it says so itself.
  const measured = $derived(body.some((row) => !row.stated));
  const was = $derived(statedOf(edit.shown));
  const values = $derived({ ...was, ...view.draft });

  const day = (iso) => spanLabel(iso, iso, profile.today);

  async function open() {
    edit.toggle("you");
    if (view.open) await edit.focus("born_on");
  }
  async function submit(event) {
    event.preventDefault();
    const said = readStated(values, was, profile.today);
    if (said.error) {
      edit.fault(said.field, said.error);
      return;
    }
    if (said.same || (await edit.write("save", () => stateValues(said.values)))) await edit.close();
  }
</script>

{#snippet field(name, label, more)}
  <Field {edit} {name} {label} {...more} bind:value={() => values[name], (said) => (view.draft[name] = said)} />
{/snippet}

<ProfileCard title="Body" id={idOf("name")}>
  {#snippet beside()}{#if body.length}<span class="source">{measured ? "From Garmin" : "From you"}</span>{/if}{/snippet}
  <!-- One grid: the label, the figure and the day it holds for, so the figures stand in one column and the days in
       another. What a figure is read against, or whose word it is, is a line under it. -->
  <div class="table">
    {#each body as row (row.label)}
      <div class="stat">
        <span class="sl">{row.label}</span>
        <span class="sv tnum">{row.value}<span class="unit">{` ${row.unit}`}</span></span>
        <span class="on tnum">{row.on === profile.today ? "Today" : row.on ? day(row.on) : ""}</span>
        {#if row.usual}<span class="ssub tnum">Your usual is {row.usual}</span>
        {:else if row.stated && measured}<span class="ssub">From you</span>{/if}
      </div>
    {:else}
      <p class="hint">Your weight, resting HR and HRV show here once Garmin has them.</p>
    {/each}
    <div class="stat you">
      <span class="sl">You</span>
      <span class="who tnum" class:unset={!you}>{you ?? "Age and height not set"}</span>
      <Button id={idOf("by-you")} variant="quiet" chevron={false} aria-label="Edit your day of birth, height and weight"
              aria-expanded={view.open === "you"} onclick={open}>Edit</Button>
    </div>
  </div>
  {#if view.open === "you"}
    <EditForm {edit} label="Your day of birth, height and weight" save="Save" onsave={submit} foot="Your coach sees it when it next plans.">
      {@render field("born_on", "Day of birth", { type: "date", max: profile.today })}
      <div class="pair">
        {@render field("height_cm", "Height, in cm", { inputmode: "decimal", maxlength: 6, short: true })}
        {@render field("weight_kg", "Weight today, in kg", { inputmode: "decimal", maxlength: 6, short: true, optional: true })}
      </div>
      <p class="help">A weight is only for when you have no scale in Garmin. It shows here until Garmin has one of that day or later.</p>
    </EditForm>
  {/if}
  <a class="more" href={routeHash({ kind: "profile", sub: "zones" })}>Thresholds and zones<span aria-hidden="true">{" →"}</span></a>
</ProfileCard>

<style>
  /* The body's figures: one grid, each row on it (subgrid). A row's second line spans the label's column and the
     value's, ending under the value, so it never widens the value's column and squeezes the label. */
  .table { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(3.5em, max-content); column-gap: var(--space-3); }
  .source { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .stat { grid-column: 1 / -1; display: grid; grid-template-columns: subgrid; align-items: baseline; padding: 10px 0; }
  .stat + .stat { border-top: 1px solid var(--divider); }
  .sl { font: 500 var(--fs-small)/1.35 var(--font-ui); color: var(--ink-2); }
  /* The athlete's figures lead (DESIGN.md, principle 2): the display width, as every key figure, in tabular
     figures, on the same step as a shoe's distance. */
  .sv { justify-self: end; text-align: right; font: 700 var(--fs-num)/1.2 var(--font-display);
        font-stretch: var(--display-stretch); color: var(--ink-0); }
  .unit { font: 500 var(--fs-meta) var(--font-ui); font-stretch: normal; color: var(--ink-2); }
  .ssub { grid-column: 1 / span 2; justify-self: end; margin-top: 2px; text-align: right;
          font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .on { justify-self: end; font: 500 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .table > .hint { grid-column: 1 / -1; }
  /* Who they are is words, no figure of the columns over it: it reads on from its label, its Edit at the row's end. */
  .you { display: flex; gap: var(--space-3); padding: 6px 0; }
  .who { flex: 1 1 auto; min-width: 0; font: 600 var(--fs-ui)/1.35 var(--font-ui); color: var(--ink-0); }
  .who.unset { font-weight: 500; color: var(--ink-2); }
</style>
