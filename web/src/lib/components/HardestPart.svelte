<script>
  // The session's hardest part, for a run or a ride (D308): how hard it was, whether the athlete started
  // it fresh and how much longer they could have held it. A recording shows what was held, never whether
  // more was there, so only these say what a best effort in it is worth. Collapsed until asked for: most
  // sessions are easy and need no answer. The two questions under the first come once there is an answer
  // (their Claude may have recorded one of them alone), and the last not after "All out": nothing was left.
  //
  // The minutes roughly double from one answer to the next, as the estimated time limit scale's do
  // (E-S280): a longer reserve is judged more coarsely. `settled`: answered when the record was opened,
  // so it reads as a line with a way to change it (ReportFields). `asked`: Today asks it (EffortAsk), so it opens
  // on the answers.
  import { flushSync } from "svelte";
  import Scale from "./Scale.svelte";
  import { EFFORT_LABELS, RESERVE_MINUTES, hardestPartLine } from "../sessionReport.js";

  let { label = $bindable(), fresh = $bindable(), reserve = $bindable(), onedit, disabled = false, settled = false,
        asked = false } = $props();
  // svelte-ignore state_referenced_locally
  let open = $state(asked);
  let box = $state(null);
  const said = $derived(hardestPartLine({ effort_label: label, fresh, minutes_in_reserve: reserve }));

  /** The buttons take the focus the pressed word had: the marked answer, else the first. */
  function show() {
    open = true;
    flushSync();
    (box?.querySelector('[aria-pressed="true"]') ?? box?.querySelector("button"))?.focus();
  }
  function pickLabel(word) {
    label = label === word ? "" : word;
    if (label === "") fresh = "";
    if (label === "" || label === "all_out") reserve = "";
    onedit?.();
  }
  function pickFresh(yes) { fresh = fresh === yes ? "" : yes; onedit?.(); }
  function pickReserve(minutes) { reserve = reserve === minutes ? "" : minutes; onedit?.(); }
</script>

{#if settled && said && !open}
  <div class="answered">
    <p>{said}</p>
    <button type="button" class="change" {disabled} onclick={show}>Change</button>
  </div>
{:else if !open}
  <button type="button" class="change open" {disabled} aria-expanded="false" onclick={show}>Say how hard the hardest part was</button>
{:else}
  <div class="pick" bind:this={box}>
    <span class="name">The hardest part was</span>
    <Scale values={Object.keys(EFFORT_LABELS)} chosen={label} textOf={(word) => EFFORT_LABELS[word]}
           label="How hard the hardest part was" wide {disabled} onpick={pickLabel} />
  </div>
  {#if said}
    <div class="pick">
      <span class="name">Did you start it fresh?</span>
      <Scale values={[true, false]} chosen={fresh} textOf={(yes) => (yes ? "Yes" : "No")} label="Did you start it fresh?" wide
             {disabled} onpick={pickFresh} />
    </div>
    {#if label !== "all_out"}
      <div class="pick">
        <span class="name">How many more minutes could you have held it?</span>
        <Scale values={RESERVE_MINUTES} chosen={reserve === "" ? null : Number(reserve)} perRow={5}
               textOf={(m) => (m === RESERVE_MINUTES.at(-1) ? `${m}+` : m)} label="More minutes you could have held it"
               {disabled} onpick={pickReserve} />
      </div>
    {/if}
  {/if}
{/if}

<style>
  .pick { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .name { font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .answered { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px; }
  .answered p { margin: 0; font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .change { flex: 0 0 auto; min-height: 44px; padding: 0; background: none; border: none; cursor: pointer;
            font: 600 var(--fs-ui) var(--font-ui); color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; }
  .change:disabled { color: var(--ink-3); cursor: default; }
  .open { align-self: flex-start; padding: 0 var(--space-1); }
  .change:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
</style>
