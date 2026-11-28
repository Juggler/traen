<script>
  // A run's shoe (WP45 PR 2): on the session page for a planned run (`kind="session"`), on the
  // activity page for a recorded one (`kind="activity"`). Its name and type; for a planned run the job's rule
  // line and "Not confirmed", which one tap confirms; for a recorded run where the shoe came from; the warning
  // sentence exactly as the server gives it; and one control that changes the shoe or takes it off. Every line
  // that carries a rule is the server's; the change is optimistic and taken back on a refusal
  // (shoes.svelte.js). After the athlete changes a planned run's shoe, the server's offer to use that shoe for
  // every run of the run's kind (WP46 PR 2): one tap sets the pin; ignored, it changes nothing else.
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
  // "Set by you" marks the athlete's kind, and "Change kind" lists the server's kinds (never Test) and traen's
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
</script>

{#if shown}
  <div class="shoepick">
  <div class="shoe" aria-labelledby="{uid}-cap" role="group" aria-busy={busy ? "true" : undefined}>
    <div class="head">
      <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 15.5c0-1.5.6-4 1.6-6.4.5-1.2 2-1.2 2.5 0 .7 1.6 2.4 2.4 4.4 2.4 1.4 0 2.6.9 3.4 2 1 1.3 2.7 1.8 4.4 1.8 1.2 0 1.7.6 1.7 1.4v.8c0 .8-.7 1.5-1.5 1.5H4.5C3.7 19 3 18.3 3 17.5z" /><path d="M3.2 16.2h17.6" /></svg>
      <div class="what">
        <span class="cap" id="{uid}-cap">Shoe</span>
        {#if shown.shoe}
          <span class="name">{shown.shoe.name}<span class="type">{` · ${typeLabel(shown.shoe.word)}`}</span></span>
        {:else}
          <span class="none" class:prompt={planned && shown.emptyLine !== "No shoe yet"}>{planned ? shown.emptyLine : "No shoe"}</span>
        {/if}
        {#if planned && shown.ruleLine}<span class="sub">{shown.ruleLine}</span>{/if}
        {#if !planned && shown.sourceLine}<span class="sub">{shown.sourceLine}</span>{/if}
        {#if planned && shown.notConfirmed}<span class="tag">Not confirmed</span>{/if}
      </div>
    </div>

    {#if shown.warning}
      <ShoeWarning warning={shown.warning} />
    {/if}
    {#if !planned && shown.addsNothing && shown.shoe}
      <p class="note">This run is dated before {shown.shoe.name} was added, so it adds nothing to its distance.</p>
    {/if}

    <div class="acts">
      {#if shown.notConfirmed && shown.shoe}
        <Button variant="secondary" chevron={false} busy={busy} onclick={() => choose(shown.shoe.id)}>Confirm</Button>
      {/if}
      <label class="change">
        <span class="lbl">{shown.shoe ? "Change" : "Pick a shoe"}</span>
        <select value={value} disabled={busy} onchange={(e) => choose(e.currentTarget.value)}>
          <option value="">No shoe</option>
          {#each active as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
          {#if retired.length}
            <optgroup label="Retired">
              {#each retired as o (o.id)}<option value={o.id}>{o.name} ({o.word})</option>{/each}
            </optgroup>
          {/if}
        </select>
      </label>
    </div>
    {#if error}<p class="err" role="alert">{error}</p>{/if}
    {#if offer && !offer.taken}
      <div class="offer">
        <Button variant="secondary" chevron={false} busy={!!shoeWrites.busy[offerKey]}
                onclick={() => takeOffer(id)}>{offer.sentence}</Button>
        {#if shoeWrites.errors[offerKey]}<p class="err" role="alert">{shoeWrites.errors[offerKey]}</p>{/if}
      </div>
    {:else if offer?.taken}
      <p class="taken" role="status">{offer.label} → {shown.shoe.name}{" "}<span class="setby">Set by you</span></p>
    {/if}
  </div>
  {#if planned && shown.kinds.length}
    <div class="kind" aria-labelledby="{uid}-kind" role="group" aria-busy={kindBusy ? "true" : undefined}>
      {#if shown.kindLine}
        <p class="kline"><span class="read">{shown.kindLine}</span>{#if shown.kindSetByYou}{" "}<span class="setby">Set by you</span>{/if}</p>
      {/if}
      <label class="change">
        <span class="lbl" id="{uid}-kind">Change kind</span>
        <select value={shown.kindValue} disabled={kindBusy} onchange={(e) => chooseKind(e.currentTarget.value)}>
          <option value="">traen's reading</option>
          {#each shown.kinds as k (k.kind)}<option value={k.kind}>{k.label}</option>{/each}
        </select>
      </label>
      {#if kindError}<p class="err" role="alert">{kindError}</p>{/if}
    </div>
  {/if}
  </div>
{/if}

<style>
  .shoepick { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .kind { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; padding-left: calc(22px + var(--space-3)); }
  .kind .change { flex: 0 0 auto; }
  .kline { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0;
           font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); }
  .shoe { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .head { display: flex; align-items: flex-start; gap: var(--space-3); min-width: 0; }
  .ic { flex: 0 0 auto; width: 22px; height: 22px; margin-top: 2px; fill: none; stroke: var(--ink-2); stroke-width: 1.6;
        stroke-linejoin: round; stroke-linecap: round; }
  .what { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .cap { font: 600 var(--fs-caption) var(--font-ui); color: var(--ink-2); }
  .name { font: 700 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .type { font-weight: 500; color: var(--ink-2); }
  .none { font: 500 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-2); }
  .none.prompt { color: var(--ink-1); }
  .sub { font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .tag { align-self: flex-start; margin-top: 2px; font: 700 var(--fs-caption) var(--font-ui); color: var(--warn); background: var(--warn-soft);
         border-radius: var(--r-chip); padding: 3px 8px; white-space: nowrap; }
  .note { margin: 0; font: 400 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
  .acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3); }
  .change { display: inline-flex; align-items: center; gap: var(--space-2); min-width: 0; flex: 1 1 200px; }
  .lbl { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); white-space: nowrap; }
  select { flex: 1; min-width: 0; min-height: 44px; padding: 0 var(--space-3); border-radius: var(--r-control);
           border: 1.5px solid var(--border-control); background: var(--surface); color: var(--ink-0);
           font: 500 var(--fs-body) var(--font-ui); }
  select:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  select:disabled { color: var(--ink-3); }
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
  .offer { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2); min-width: 0; }
  .offer :global(button) { max-width: 100%; white-space: normal; text-align: left; }
  .taken { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0;
           font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-1); }
  .setby { font: 700 var(--fs-caption) var(--font-ui); color: var(--accent-text); background: var(--accent-chip-bg);
           border-radius: var(--r-chip); padding: 3px 8px; white-space: nowrap; }
</style>
