<script>
  // Running dynamics (HRM runs only): the averages with reference ranges, and
  // the per-second trends for the three dynamics channels.
  import StatGrid from "./StatGrid.svelte";
  import StreamChart from "./StreamChart.svelte";
  import { fmtNum } from "../../units.js";
  let { payload } = $props();
  const dy = $derived(payload.dynamics ?? {});
  const ch = $derived(payload.streams?.channels ?? {});
  const hasTrend = $derived(["gct", "vertical_oscillation", "stride_length"].some((k) => Array.isArray(ch[k])));
  const dynChannels = $derived(
    Object.fromEntries(Object.entries(ch).filter(([k]) =>
      ["gct", "vertical_oscillation", "stride_length", "distance"].includes(k)))
  );

  const stats = $derived([
    { label: "Ground contact", value: dy.avg_gct_ms != null ? fmtNum(dy.avg_gct_ms) : null, unit: " ms", sub: "typical 200–300" },
    { label: "GCT balance", value: dy.gct_balance_pct != null ? fmtNum(dy.gct_balance_pct, 1) : null, unit: " %", sub: "even ≈ 50" },
    { label: "Vertical osc", value: dy.avg_vertical_oscillation_cm != null ? fmtNum(dy.avg_vertical_oscillation_cm, 2) : null, unit: " cm", sub: "lower is better" },
    { label: "Vertical ratio", value: dy.avg_vertical_ratio_pct != null ? fmtNum(dy.avg_vertical_ratio_pct, 1) : null, unit: " %", sub: "typical 6–11" },
    { label: "Stride length", value: dy.avg_stride_length_cm != null ? fmtNum(dy.avg_stride_length_cm, 1) : null, unit: " cm" },
  ]);
</script>

<StatGrid title="Averages" stats={stats} />

{#if hasTrend}
  <div class="cap">Trends</div>
  <div class="plate">
    <StreamChart channels={dynChannels} stepS={payload.streams.step_s} sport={payload.sport} mode="time" />
  </div>
{/if}

<style>
  .cap { margin: var(--space-1) 0 var(--space-2); }
  .plate { background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card); padding: 12px 10px; }
</style>
