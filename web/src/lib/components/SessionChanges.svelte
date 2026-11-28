<script>
  // The session's changes (plan-store package 1, PR D): every stored revision, newest first, each
  // with what it was, who made it, when (the athlete's own day and clock, from the server) and the
  // reason in full. A quiet section at the foot of the session. The newest three show; any earlier
  // ones fold behind one control, as Profile's retired shoes do, so one change or thirty read the
  // same. The reason is text, never markup.
  import Fold from "./Fold.svelte";
  import Parts from "./Parts.svelte";
  import { fmtDate } from "../dates.js";
  import { count } from "../words.js";

  let { changes = [] } = $props();
  const uid = $props.id();

  // How many changes show before the rest fold away.
  const SHOWN = 3;
  const KIND = { created: "Created", changed: "Changed", removed: "Removed", restored: "Restored" };

  const list = $derived(changes ?? []);
  const recent = $derived(list.slice(0, SHOWN));
  const earlier = $derived(list.slice(SHOWN));
  const thisYear = new Date().getFullYear();
  let open = $state(false);

  const when = (c) => `${fmtDate(c.day, { year: Number(c.day.slice(0, 4)) !== thisYear })}, ${c.time}`;
  const meta = (c) => [KIND[c.kind] ?? "Changed", c.author, when(c)];
</script>

{#snippet item(c)}
  <li class="change">
    <p class="meta"><Parts parts={meta(c)} /></p>
    {#if c.reason}<p class="reason">{c.reason}</p>{/if}
  </li>
{/snippet}

{#if list.length}
  <section class="card changes" aria-labelledby="{uid}-h">
    <h2 class="h" id="{uid}-h">Changes to this session</h2>
    <ol class="list">
      {#each recent as c, i (i)}{@render item(c)}{/each}
    </ol>
    {#if earlier.length}
      <div class="more">
        <Fold {open} controls="{uid}-earlier" ontoggle={() => (open = !open)}>{count(earlier.length, "earlier change")}</Fold>
      </div>
      <ol class="list" id="{uid}-earlier" hidden={!open} aria-label="Earlier changes">
        {#each earlier as c, i (i)}{@render item(c)}{/each}
      </ol>
    {/if}
  </section>
{/if}

<style>
  .card { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4) var(--space-5) var(--space-5); }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; }
  .list[hidden] { display: none; }
  .change { display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-2) 0; min-width: 0; }
  .change + .change { border-top: 1px solid var(--divider); }
  .meta { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .reason { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-0); white-space: pre-line; overflow-wrap: anywhere; }
  .more { border-top: 1px solid var(--divider); }
</style>
