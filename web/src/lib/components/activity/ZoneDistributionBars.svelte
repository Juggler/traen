<script>
  // Time-in-zone as horizontal bars (minutes), zone-colored. One titled instance
  // per available map — our zones and Garmin's, side by side on the Charts page.
  import { fmtNum } from "../../units.js";
  import { zoneTone as tone } from "../../zones.js";
  let { title, zones } = $props();

  const rows = $derived.by(() => {
    if (!zones) return [];
    return Object.entries(zones)
      .filter(([, m]) => m != null && m > 0)
      .map(([zone, min]) => ({ zone, min }));
  });
  const total = $derived(rows.reduce((a, r) => a + r.min, 0) || 1);

</script>

{#if rows.length}
  <div class="zd">
    <div class="cap">{title}</div>
    {#each rows as r (r.zone)}
      <div class="row">
        <span class="zl tnum">{r.zone}</span>
        <span class="track"><span class="fill" style="width:{(100 * r.min) / total}%;background:{tone(r.zone)}"></span></span>
        <span class="min tnum">{fmtNum(r.min, 1)}<small>{" min"}</small></span>
      </div>
    {/each}
  </div>
{/if}

<style>
  .zd { display: flex; flex-direction: column; gap: 5px; padding: 12px 14px;
        border: 1px solid var(--border-1); border-radius: var(--r-card); background: var(--surface); }
  .cap { margin-bottom: 2px; }
  .row { display: flex; align-items: center; gap: 9px; }
  .zl { width: 26px; font: 700 11px var(--font-ui); color: var(--ink-2); flex: 0 0 auto; }
  .track { flex: 1; height: 7px; background: var(--surface-2); border-radius: 4px; overflow: hidden; }
  .fill { display: block; height: 100%; border-radius: 4px; min-width: 2px; }
  .min { font: 600 11px var(--font-ui); color: var(--ink-2); white-space: nowrap; flex: 0 0 auto; }
  .min small { color: var(--ink-3); font-weight: 500; }
</style>
