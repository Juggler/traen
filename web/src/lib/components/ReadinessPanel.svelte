<script>
  // How ready the athlete is today: the morning's numbers, each with a word when it is worth
  // a look, so the flag is never colour alone (m003 TASK-010, UX-014).
  import { fmtDate } from "../dates.js";
  let { readiness } = $props();
  const FLAG = { positive: { word: "Good", cls: "good" }, caution: { word: "Watch", cls: "watch" } };
</script>

<section class="panel card" aria-labelledby="readiness-h">
  <h2 class="cap" id="readiness-h">Readiness</h2>
  <div class="rows">
    {#each readiness.metrics as m}
      <div class="row">
        <span class="label-wrap">
          <span class="lab">{m.label}</span>
          {#if m.sub}<small class="sub">{m.sub}</small>{/if}
        </span>
        <span class="val tnum" class:stale={m.stale}>
          {#if !m.stale && FLAG[m.flag]}<span class="flag {FLAG[m.flag].cls}">{FLAG[m.flag].word}</span>{/if}
          {m.value}{#if m.stale && m.as_of}<small> · {fmtDate(m.as_of)}</small>{/if}
        </span>
      </div>
    {/each}
  </div>
  {#if readiness.summary}<p class="sum">{readiness.summary}</p>{/if}
</section>

<style>
  .panel { padding: var(--space-4) var(--space-5) var(--space-5); }
  .cap { margin: 0 0 var(--space-3); font: 700 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .rows { display: flex; flex-direction: column; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: var(--space-4); min-height: 44px; }
  .row + .row { border-top: 1px solid var(--divider); }
  .label-wrap { display: flex; min-width: 0; flex-direction: column; gap: var(--space-1); }
  .lab { font: 500 var(--fs-ui) var(--font-ui); color: var(--ink-1); }
  .sub { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .val { flex: 0 0 auto; display: inline-flex; align-items: center; gap: var(--space-2);
         font: 600 var(--fs-lead) var(--font-ui); color: var(--ink-0); }
  .val.stale { color: var(--ink-3); }
  .val small { font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .flag { font: 600 var(--fs-meta) var(--font-ui); padding: 2px var(--space-2); border-radius: var(--r-chip); }
  .flag.good { color: var(--done-ink); background: var(--done-soft); }
  .flag.watch { color: var(--warn); background: var(--warn-soft); }
  .sum { margin: var(--space-3) 0 0; padding-top: var(--space-3); border-top: 1px solid var(--divider);
         font: 400 var(--fs-ui)/1.5 var(--font-ui); color: var(--ink-1); }
</style>
