<script>
  // What the athlete says of themselves, in a card of the Profile: their limits and preferences, or their equipment
  // (`ProfileEntries`, traen/pages/dashboard/profile_entries.py). They change it here, and a coach writes only what they
  // said. An entry is a name and, where there is more to say, a note; its row opens in place to its form, with who
  // changed it last and a way to take that back, and one taken out folds under the card (ownEntries.svelte.js). Each
  // card's words, and what its form asks and sends, are ownProfile.js's.
  import Button from "./Button.svelte";
  import OpenRow from "./OpenRow.svelte";
  import ProfileCard from "./ProfileCard.svelte";
  import Choice from "./edit/Choice.svelte";
  import EditError from "./edit/EditError.svelte";
  import EditForm from "./edit/EditForm.svelte";
  import Field from "./edit/Field.svelte";
  import LastChange from "./edit/LastChange.svelte";
  import Removed from "./edit/Removed.svelte";
  import { ownEntries } from "../ownEntries.svelte.js";
  import { entryParts, formOf, ofCard, readForm } from "../ownProfile.js";
  import { count } from "../words.js";

  /** `card`: which of the two (`LIMITS`, `EQUIPMENT`). `entries`: the page's, both cards' alike; null where the page has
   *  none, and then the card holds `first` alone: rows of its own before the entries, the shoes among the equipment. */
  let { card, entries, today, first = null } = $props();
  const uid = $props.id();
  const own = ownEntries(uid, () => entries, {
    route: "/api/profile/entries", adds: ["add"],
    standing: (page) => ofCard(card, page?.standing), removed: (page) => ofCard(card, page?.removed),
  });
  const { edit } = own;
  const { view, idOf } = edit;
  const rows = $derived(own.standing);
  const values = $derived({ ...formOf(card, own.editing), ...view.draft });
  // An entry says no type of its own where the card is of one.
  const choice = $derived(card.types.length > 1);
</script>

{#snippet entryForm(label)}
  {@const was = own.editing}
  <EditForm {edit} {label} save={was ? "Save" : "Add"} onsave={(event) => own.submit(event, readForm(card, values, was))}
            takeaway={was ? { label: "Remove", act: () => own.takeOut("remove", was) } : null}
            foot={was ? "Planned sessions stay as they are. Your coach sees the change when it next plans."
              : "Your coach sees it when it next plans."}>
    {#if choice}
      <div class="field" id={idOf("type")} role="group" aria-labelledby={idOf("type-name")} aria-describedby={idOf("type-help")}>
        <span class="flabel" id={idOf("type-name")}>What it is</span>
        <Choice options={card.types} chosen={values.type} onchoose={(type) => (view.draft.type = type)} />
        <span class="help" id={idOf("type-help")}>{card.typeHelp}</span>
        <EditError {edit} at="type" />
      </div>
    {/if}
    <Field {edit} name="title" label={card.name} maxlength={120} help={was ? null : card.nameHelp}
           bind:value={() => values.title, (text) => (view.draft.title = text)} />
    <Field {edit} name="note" label="Note" type="note" optional maxlength={300} help={card.noteHelp}
           bind:value={() => values.note, (text) => (view.draft.note = text)} />
  </EditForm>
{/snippet}

<ProfileCard title={card.title} id={idOf("name")}>
  {#snippet beside()}
    {#if entries}
      <Button id={idOf("by-add")} variant="quiet" chevron={false} aria-label={card.add} aria-expanded={view.open === "add"}
              onclick={() => own.openNew("add", choice ? "type" : "title")}>Add</Button>
    {/if}
  {/snippet}
  {#if view.open === "add"}<div class="opened">{@render entryForm(card.add)}</div>{/if}

  {#if rows.length || first}
    <ul class="rows" aria-labelledby={idOf("name")}>
      {@render first?.()}
      {#each rows as e (e.id)}
        <OpenRow id={idOf(`by-${e.id}`)} controls={idOf(`open-${e.id}`)} open={view.open === e.id} ontoggle={() => edit.toggle(e.id)}
                 name={e.title} parts={entryParts(e)} note={e.note}>
          {#if e.touched}<LastChange touched={e.touched} of={e.title} {today} {edit} onundo={() => own.undo(e)} />{/if}
          {@render entryForm(`Change ${e.title}`)}
        </OpenRow>
      {/each}
    </ul>
  {/if}
  {#if entries && !rows.length && view.open !== "add"}<p class="hint" class:gap={first}>{card.empty}</p>{/if}

  {#if own.lost}<p class="hint gap" role="status">What you had open is no longer on your Profile.</p>{/if}
  <!-- Which card an entry that cannot be read is of is not known either: the first of the two says it. -->
  {#if choice && edit.shown?.unreadable}
    <p class="hint gap">{count(edit.shown.unreadable, "entry", "entries")} could not be read and {edit.shown.unreadable === 1 ? "is" : "are"} left out.</p>
  {/if}
  <Removed {own} {today} nameOf={(e) => e.title} saidOf={(e) => e.note} />
</ProfileCard>

<style>
  .opened { padding-bottom: var(--space-3); }
</style>
