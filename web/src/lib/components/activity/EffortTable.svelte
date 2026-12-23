<script>
  // A recording's efforts, or its laps, a row each (recordingView's `effortTable`, `lapTable`): time,
  // distance, output and heart rate, under what the plan asked of the set, said once in its heading (on
  // each row where its efforts were asked different things). What came before the first effort and after
  // the last are quiet rows among them, so the table reads down as the session did. An effort off its target says which way in a word; one on it carries a tick.
  // The columns fit a phone without a sideways scroll: the unit stands in the head, the distance only
  // where it says something the time does not (a run's, a swim's).
  import { outcomeTone } from "../../status.js";

  let { table, label, distance = true } = $props();
  const judged = $derived(table.sets.some((s) => s.rows.some((r) => r.outcome)));
  const far = $derived(distance && table.sets.some((s) => s.rows.some((r) => r.distance)));
  const beats = $derived(table.sets.some((s) => s.rows.some((r) => r.hr != null)));
  const put = $derived(table.sets.some((s) => s.rows.some((r) => r.output != null)));
  const wide = $derived(2 + (far ? 1 : 0) + (put ? 1 : 0) + (beats ? 1 : 0) + (judged ? 1 : 0));
</script>

<table class="efforts" aria-label={label}>
  <thead>
    <tr>
      <th scope="col"><span class="sr">Part</span></th>
      <th scope="col">Time</th>
      {#if far}<th scope="col">Distance</th>{/if}
      {#if put}<th scope="col">{table.output}</th>{/if}
      {#if beats}<th scope="col">bpm</th>{/if}
      {#if judged}<th scope="col"><span class="sr">Against its target</span></th>{/if}
    </tr>
  </thead>
  {#each table.sets as set (set.key)}
    <tbody>
      {#if set.head}<tr class="head"><th scope="rowgroup" colspan={wide}>{set.head}</th></tr>{/if}
      {#each set.rows as r (r.id)}
        <tr class:quiet={r.quiet}>
          <th scope="row">{r.label}{#if r.asked}{" "}<span class="asked">{r.asked}</span>{/if}</th>
          {#if r.done}
            <td>{r.time ?? "–"}</td>
            {#if far}<td>{r.distance ?? "–"}</td>{/if}
            {#if put}<td class="out">{r.output ?? "–"}</td>{/if}
            {#if beats}<td>{r.hr ?? "–"}</td>{/if}
          {:else}
            <td colspan={wide - (judged ? 2 : 1)}></td>
          {/if}
          {#if judged}
            <td class="judged">
              {#if r.outcome === "on_target"}
                <svg viewBox="0 0 16 16" role="img" aria-label="On target"><path d="M4 8.4 7 11l5-6" /></svg>
              {:else if r.word}<span class="word" style:--tone={outcomeTone(r.outcome)}>{r.word}</span>{/if}
            </td>
          {/if}
        </tr>
      {/each}
    </tbody>
  {/each}
</table>

<style>
  .efforts { width: 100%; border-collapse: collapse; font: 500 var(--fs-ui)/1.3 var(--font-ui); font-variant-numeric: tabular-nums; }
  th, td { padding: var(--space-2) 0 var(--space-2) var(--space-2); text-align: right; white-space: nowrap; }
  th:first-child { padding-left: 0; text-align: left; }
  thead th { padding-top: 0; font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  tbody tr { border-top: 1px solid var(--divider); }
  tbody th { font-weight: 600; color: var(--ink-2); }
  /* What one effort of an unlike set was asked: beside its number, or under it where the figures need the width. */
  .asked { display: inline-block; vertical-align: middle; margin-left: var(--space-1); font: 500 var(--fs-meta)/1.3 var(--font-ui); white-space: normal; }
  td { color: var(--ink-1); }
  .out { font-weight: 700; color: var(--ink-0); }
  .head th { padding-top: var(--space-3); font: 600 var(--fs-ui)/1.3 var(--font-ui); color: var(--ink-0); white-space: normal; }
  .quiet th, .quiet td { font-weight: 500; color: var(--ink-2); }
  .judged { width: 1%; }
  .judged svg { display: inline-block; vertical-align: -3px; width: 16px; height: 16px; fill: none; stroke: var(--done-ink); stroke-width: 2;
                stroke-linecap: round; stroke-linejoin: round; }
  .word { display: inline-flex; align-items: center; gap: 6px; font: 600 var(--fs-meta) var(--font-ui); color: var(--ink-1); }
  .word::before { content: ""; width: 8px; height: 8px; border-radius: 50%; background: var(--tone); }
</style>
