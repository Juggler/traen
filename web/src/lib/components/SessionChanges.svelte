<script>
  // The session's changes (plan-store package 1, PR D), a row of the record card at the foot of the
  // session (SessionDetail): how many there are, the latest's day and who made it, and, still folded,
  // the latest change's reason clamped to two lines (UI review 2026-12-02: five of six reviewers wanted
  // the reason without a tap, and the full list filled the screen). Opened, every stored revision,
  // newest first, each with what it was, who made it, when (the athlete's own day and clock, from the
  // server) and the reason in full; the newest three show and any earlier ones fold behind one more
  // control, as Profile's retired shoes do, so one change or thirty read the same. The reason is
  // text, never markup, and shown as the server words it: the ids it cites read in words
  // (pages/dashboard/cited.py).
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
  const latest = $derived(list[0] ?? null);
  const thisYear = new Date().getFullYear();
  let open = $state(false);
  let more = $state(false);

  const day = (c) => fmtDate(c.day, { year: Number(c.day.slice(0, 4)) !== thisYear });
  const when = (c) => `${day(c)}, ${c.time}`;
  const meta = (c) => [KIND[c.kind] ?? "Changed", c.author, when(c)];
  const summary = $derived(latest ? `${list.length > 1 ? "Latest " : ""}${day(latest)}, by ${latest.author}` : "");
</script>

{#snippet item(c)}
  <li class="change">
    <p class="meta"><Parts parts={meta(c)} /></p>
    {#if c.reason}<p class="reason">{c.reason}</p>{/if}
  </li>
{/snippet}

{#if list.length}
  <div class="changes">
    <h2 class="hd">
      <button type="button" class="row" aria-expanded={open} aria-controls="{uid}-list" onclick={() => (open = !open)}>
        <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v4l3 2" /></svg>
        <span class="t">{count(list.length, "change")} to this session</span>
        <span class="m">{summary}</span>
        <svg class="chev" class:open viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
      </button>
    </h2>
    {#if !open && latest?.reason}
      <!-- The latest reason, folded: two lines of it, the rest a tap away. -->
      <p class="peek">{latest.reason}</p>
    {/if}
    <div class="all" id="{uid}-list" hidden={!open}>
      <ol class="list">
        {#each recent as c, i (i)}{@render item(c)}{/each}
      </ol>
      {#if earlier.length}
        <div class="more">
          <Fold open={more} controls="{uid}-earlier" ontoggle={() => (more = !more)}>{count(earlier.length, "earlier change")}</Fold>
        </div>
        <ol class="list" id="{uid}-earlier" hidden={!more} aria-label="Earlier changes">
          {#each earlier as c, i (i)}{@render item(c)}{/each}
        </ol>
      {/if}
    </div>
  </div>
{/if}

<style>
  /* The record card's row: its mark in a 24 px column, the words, the chevron (as Purpose's rows). */
  .changes { display: flex; flex-direction: column; min-width: 0; }
  .hd { margin: 0; font: inherit; }
  .row { display: grid; grid-template-columns: 24px minmax(0, 1fr) 20px; column-gap: var(--space-3); align-items: center;
         width: 100%; min-height: 56px; padding: var(--space-2) 0; background: none; border: none; text-align: left;
         cursor: pointer; color: inherit; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .ic { grid-row: 1 / span 2; width: 22px; height: 22px; fill: none; stroke: var(--ink-2); stroke-width: 1.6;
        stroke-linecap: round; stroke-linejoin: round; }
  .t { grid-column: 2; font: 600 var(--fs-body)/1.3 var(--font-ui); color: var(--ink-0); }
  .m { grid-column: 2; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .chev { grid-column: 3; grid-row: 1 / span 2; width: 20px; height: 20px; fill: none; stroke: var(--ink-2); stroke-width: 2;
          stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .chev.open { transform: rotate(180deg); }
  /* Under the words, clear of the mark's column. */
  .peek, .all { margin: 0 0 0 calc(24px + var(--space-3)); }
  .peek { margin-bottom: var(--space-3); font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2);
          display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden;
          white-space: pre-line; overflow-wrap: anywhere; }
  .all { padding-bottom: var(--space-2); }
  .all[hidden] { display: none; }
  .list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; }
  .list[hidden] { display: none; }
  .change { display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-2) 0; min-width: 0; }
  .change + .change { border-top: 1px solid var(--divider); }
  .meta { margin: 0; font: 500 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
  .reason { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); white-space: pre-line; overflow-wrap: anywhere; }
  .more { border-top: 1px solid var(--divider); }
</style>
