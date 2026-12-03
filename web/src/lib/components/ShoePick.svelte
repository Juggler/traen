<script>
  // A run's shoe (WP45 PR 2): on the session page for a planned run (`kind="session"`), on the
  // activity page for a recorded one (`kind="activity"`). Its name and type; for a planned run the job's rule
  // line and "Not confirmed", which one tap confirms; for a recorded run where the shoe came from; the warning
  // sentence exactly as the server gives it; and one control that changes the shoe or takes it off. Every line
  // that carries a rule is the server's; the change is optimistic and taken back on a refusal
  // (shoes.svelte.js). After the athlete changes a planned run's shoe, the server's offer to use that shoe for
  // every run of the run's kind (WP46 PR 2): one tap sets the pin; ignored, it changes nothing else.
  //
  // On either page the shoe is one compact row of the kit (UI review 2026-12-02; the activity page's since
  // round 18 of the redesign, which drew it as an icon, a name and an open select): a "Shoe" label column,
  // the name with Change beside it, the rule line (a recorded run: where the shoe came from), the warning,
  // and the state: "Not confirmed" in words with Confirm, text buttons 44 px tall. Change opens the choice (the shoe and the kind of
  // run, each a select, with the kind's line) instead of showing it always. Confirmed, the tag and Confirm
  // give way to "Confirmed" on a line of the same height, the rule line the athlete confirmed stays, and
  // Change stays where it was, so nothing under the row moves (a reviewer saw the controls vanish and the
  // rows jump 90 px).
  import { flushSync } from "svelte";
  import Button from "./Button.svelte";
  import ShoeWarning from "./ShoeWarning.svelte";
  import {
    plannedShown, recordedShown, setActivityShoe, setSessionKind, setSessionShoe, settleShoeWrites, shoeWrites, takeOffer,
    typeLabel,
  } from "../shoes.svelte.js";

  let { kind = "session", id, view } = $props();
  const uid = $props.id();

  const planned = $derived(kind === "session");
  const key = $derived(`${kind}:${id}`);
  const shown = $derived(planned ? plannedShown(view, shoeWrites.sessions[id], shoeWrites.kinds[id])
                                 : recordedShown(view, shoeWrites.activities[id]));
  // Once the payload carries this tab's choice, the payload is the run's from then on (shoes.svelte.js).
  $effect(() => settleShoeWrites(kind, id, view));
  // The kind of run beside a planned run's shoe (WP46 PR 3, part 2): the server's line ("Read as: <label>" where
  // the model read it, "Kind: <label>" for the plan's, a test's or the athlete's kind),
  // "Set by you" marks the athlete's kind, and its control lists the server's kinds (never Test) and traen's
  // reading, which takes the athlete's kind off. Its own group, so the shoe's control stays the shoe group's one.
  const kindKey = $derived(`kindof:${id}`);
  const kindBusy = $derived(!!shoeWrites.busy[kindKey]);
  const kindError = $derived(shoeWrites.errors[kindKey] ?? null);

  function chooseKind(value) {
    const next = value || null;
    if (kindBusy || (next ?? "") === shown.kindValue) return;
    setSessionKind(id, next);
  }
  const busy = $derived(!!shoeWrites.busy[key]);
  const error = $derived(shoeWrites.errors[key] ?? null);
  const active = $derived((shown?.options ?? []).filter((o) => !o.retired));
  const retired = $derived((shown?.options ?? []).filter((o) => o.retired));
  // The control's value: the shoe shown, or "" for none.
  const value = $derived(shown?.shoe?.id ?? "");
  // The offer stands while the run is still in the shoe it names.
  const offer = $derived(planned && shoeWrites.offers[id] && shoeWrites.offers[id].shoe_id === shown?.shoe?.id
    ? shoeWrites.offers[id] : null);
  const offerKey = $derived(offer ? `kind:${offer.kind}` : null);

  function choose(shoeId) {
    const next = shoeId || null;
    if (busy || next === (shown?.shoe?.id ?? null) && !shown?.notConfirmed) return;
    if (planned) setSessionShoe(id, next);
    else setActivityShoe(id, next);
  }

  // The session's row. `open`: the choice behind Change. `held`: the rule line of a pick the athlete just
  // confirmed, kept in its place while the run is still in that shoe (an athlete's own pick carries none from
  // the server), so confirming moves nothing.
  let open = $state(false);
  let held = $state(null);
  let changeButton = $state(null);
  const rule = $derived(shown?.ruleLine ?? (held && held.shoeId === (shown?.shoe?.id ?? null) ? held.line : null));
  const confirmed = $derived(!!shown?.shoe && !shown.notConfirmed && shown.chosenBy === "athlete");

  function confirm(event) {
    if (busy || !shown?.shoe) return;
    held = { shoeId: shown.shoe.id, line: shown.ruleLine };
    const focused = event.currentTarget === document.activeElement;
    choose(shown.shoe.id);
    // The Confirm button gives way to the state; a keyboard keeps its place on Change, beside it.
    if (focused) { flushSync(); changeButton?.focus(); }
  }
</script>

{#snippet shoeSelect(label)}
  <select value={value} disabled={busy} aria-label={label} onchange={(e) => choose(e.currentTarget.value)}>
    <option value="">No shoe</option>
    {#each active as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
    {#if retired.length}
      <optgroup label="Retired">
        {#each retired as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
      </optgroup>
    {/if}
  </select>
{/snippet}

{#snippet offerRow()}
  {#if offer && !offer.taken}
    <div class="offer">
      <Button variant="secondary" chevron={false} busy={!!shoeWrites.busy[offerKey]}
              onclick={() => takeOffer(id)}>{offer.sentence}</Button>
      {#if shoeWrites.errors[offerKey]}<p class="err" role="alert">{shoeWrites.errors[offerKey]}</p>{/if}
    </div>
  {:else if offer?.taken}
    <p class="taken" role="status">{offer.label} → {shown.shoe.name}{" "}<span class="setby">Set by you</span></p>
  {/if}
{/snippet}

{#if shown}
  <div class="kitrow" role="group" aria-labelledby="{uid}-cap" aria-busy={busy ? "true" : undefined}>
    <span class="cap" id="{uid}-cap">Shoe</span>
    <div class="val">
      <div class="top">
        {#if shown.shoe}
          <!-- The type breaks to a line of its own, never at its hyphen ("Max-cushion"). -->
          <span class="name">{shown.shoe.name}<span class="type">{" · "}<span class="nw">{typeLabel(shown.shoe.word)}</span></span></span>
        {:else if planned}
          <span class="none" class:prompt={shown.emptyLine !== "No shoe yet"}>{shown.emptyLine}</span>
        {:else}
          <span class="none">No shoe</span>
        {/if}
        <button type="button" class="txt" bind:this={changeButton} aria-expanded={open} aria-controls="{uid}-choice"
                onclick={() => (open = !open)}>{open ? "Done" : shown.shoe ? "Change" : "Pick a shoe"}</button>
      </div>
      {#if planned ? rule : shown.sourceLine}<span class="sub">{planned ? rule : shown.sourceLine}</span>{/if}
      {#if shown.warning}<ShoeWarning warning={shown.warning} />{/if}
      {#if !planned && shown.addsNothing && shown.shoe}
        <p class="note">This run is dated before {shown.shoe.name} was added, so it adds nothing to its distance.</p>
      {/if}

      {#if (shown.notConfirmed && shown.shoe) || confirmed}
        <!-- One line, the same height in either state, so confirming moves nothing under it. A recorded run's
             source line already says "not confirmed", so there the line holds Confirm alone. -->
        <div class="line">
          {#if shown.notConfirmed}
            {#if planned}<span class="tag">Not confirmed</span>{/if}
            <button type="button" class="txt" aria-busy={busy ? "true" : undefined} onclick={confirm}>Confirm</button>
          {:else}
            <span class="ok" role="status">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 12.5l4 4 9-9.5" /></svg>Confirmed
            </span>
          {/if}
        </div>
      {/if}
      {#if error}<p class="err" role="alert">{error}</p>{/if}

      <div class="choice" id="{uid}-choice" hidden={!open}>
        <label class="field">
          <span class="lbl">Shoe for this run</span>
          {@render shoeSelect(undefined)}
        </label>
        {#if planned && shown.kinds.length}
          <div class="kind" aria-labelledby="{uid}-kind" role="group" aria-busy={kindBusy ? "true" : undefined}>
            <label class="field">
              <span class="lbl" id="{uid}-kind">Change kind</span>
              <select value={shown.kindValue} disabled={kindBusy} onchange={(e) => chooseKind(e.currentTarget.value)}>
                <option value="">traen's reading</option>
                {#each shown.kinds as k (k.kind)}<option value={k.kind}>{k.label}</option>{/each}
              </select>
            </label>
            {#if shown.kindLine}
              <p class="kline"><span class="read">{shown.kindLine}</span>{#if shown.kindSetByYou}{" "}<span class="setby">Set by you</span>{/if}</p>
            {/if}
            {#if kindError}<p class="err" role="alert">{kindError}</p>{/if}
          </div>
        {/if}
      </div>
      {#if planned}{@render offerRow()}{/if}
    </div>
  </div>
{/if}

<style>
  /* The kit row: the label column the kit's other rows use (SessionDetail .kit), then the value. */
  .kitrow { display: grid; grid-template-columns: 56px minmax(0, 1fr); column-gap: var(--space-3); align-items: baseline;
            min-width: 0; }
  .cap { font: 600 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .val { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
  .name { font: 500 var(--fs-body)/1.45 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .type { font-weight: 500; color: var(--ink-2); }
  .nw { white-space: nowrap; }
  .none { font: 500 var(--fs-body)/1.45 var(--font-ui); color: var(--ink-2); }
  .none.prompt { color: var(--ink-1); }
  .sub { font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .val :global(.warn) { margin-top: var(--space-1); }
  /* The name, and Change at its end; the 44 px button reaches into the space around the line rather than
     push it. */
  .top { display: flex; align-items: baseline; justify-content: space-between; column-gap: var(--space-3); min-width: 0; }
  .top .txt { flex: none; margin: calc(-1 * var(--space-3)) calc(-1 * var(--space-1)) calc(-1 * var(--space-3)) 0; }
  /* The state, one line 44 px tall whichever it shows. */
  .line { display: flex; flex-wrap: wrap; align-items: center; column-gap: var(--space-3); min-height: 44px;
          margin: calc(-1 * var(--space-1)) 0 calc(-1 * var(--space-2)); }
  /* "Not confirmed" in words, not on an amber chip: a state said beside its action, not an alarm (DESIGN.md:
     chips only to choose; the design critic of 2026-12-02). */
  .tag { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  .ok { display: inline-flex; align-items: center; gap: var(--space-1); font: 600 var(--fs-meta)/1.4 var(--font-ui);
        color: var(--done-ink); white-space: nowrap; }
  .ok svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round;
            stroke-linejoin: round; }
  .txt { min-width: 44px; min-height: 44px; padding: 0 var(--space-1); background: none; border: none; cursor: pointer; white-space: nowrap;
         font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px;
         text-decoration-thickness: 1px; }
  .txt[aria-busy="true"] { cursor: progress; color: var(--ink-3); }
  .txt:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; border-radius: var(--r-tag); }
  .choice { display: flex; flex-direction: column; gap: var(--space-3); padding-top: var(--space-3); min-width: 0; }
  .choice[hidden] { display: none; }
  .field { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  .kind { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .kline { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0;
           font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); }

  .note { margin: var(--space-1) 0 0; font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .lbl { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  select { flex: 1; min-width: 0; min-height: 44px; padding: 0 var(--space-3); border-radius: var(--r-control);
           border: 1.5px solid var(--border-control); background: var(--surface); color: var(--ink-0);
           font: 500 var(--fs-body) var(--font-ui); }
  select:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  select:disabled { color: var(--ink-3); }
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
  .offer { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2); min-width: 0; padding-top: var(--space-2); }
  .offer :global(button) { max-width: 100%; white-space: normal; text-align: left; }
  .taken { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0;
           font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); }
  /* "Set by you" says a state: a word, never a chip (DESIGN.md: chips only to choose). */
  .setby { font: 600 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); white-space: nowrap; }
</style>
