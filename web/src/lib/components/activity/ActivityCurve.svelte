<script>
  // This activity's peak-effort curve: best power at standard durations (bike)
  // or best pace at standard distances (run), on a log x-axis. Comparison
  // against personal bests is deferred (season aggregation is a separate
  // surface) — this shows the single-activity curve honestly.
  import { hms } from "../../durations.js";
  import { fmtNum, pace } from "../../units.js";
  let { payload } = $props();

  const sport = $derived(payload.sport);
  // One kind of effort, the sport's own, as the server's curve draws it
  // (traen/analytics/duration_curve.py): power for a ride, pace otherwise. A run
  // with a power meter stores both, and power (seconds, watts) and pace (metres,
  // m/s) on one line zigzag between two quantities; such a run draws power only
  // when it has no pace peaks.
  const known = $derived((payload.peaks ?? []).filter((p) => p.value != null));
  const kind = $derived(
    sport === "bike" || !known.some((p) => p.effort_type === "pace") ? "power" : "pace"
  );
  const isPower = $derived(kind === "power");
  // Normalize to {x (log axis quantity), y (plot value, higher=better), label, tick}.
  const pts = $derived.by(() => {
    const raw = known.filter((p) => p.effort_type === kind);
    const mapped = raw.map((p) => {
      if (p.effort_type === "power") {
        return { x: p.duration_seconds, y: p.value, val: `${fmtNum(p.value)} W`, tick: hms(p.duration_seconds) };
      }
      const speed = p.distance_meters && p.value ? p.distance_meters / p.value : null;
      return { x: p.distance_meters, y: speed, val: pace(speed, sport), tick: `${fmtNum(p.distance_meters)} m` };
    }).filter((p) => p.x && p.y != null);
    return mapped.sort((a, b) => a.x - b.x);
  });

  let W = $state(640);
  const H = 220, PAD_L = 44, PAD_R = 14, PAD_T = 16, PAD_B = 30;
  const plotW = $derived(Math.max(10, W - PAD_L - PAD_R));
  const xsLog = $derived(pts.map((p) => Math.log10(p.x)));
  const xmin = $derived(xsLog.length ? Math.min(...xsLog) : 0);
  const xmax = $derived(xsLog.length ? Math.max(...xsLog) : 1);
  const ymin = $derived(pts.length ? Math.min(...pts.map((p) => p.y)) : 0);
  const ymax = $derived(pts.length ? Math.max(...pts.map((p) => p.y)) : 1);
  const xAt = (x) => PAD_L + (xmax === xmin ? plotW / 2 : ((Math.log10(x) - xmin) / (xmax - xmin)) * plotW);
  const yAt = (y) => PAD_T + (ymax === ymin ? (H - PAD_T - PAD_B) / 2 : (1 - (y - ymin) / (ymax - ymin)) * (H - PAD_T - PAD_B));
  const line = $derived(pts.map((p, i) => `${i ? "L" : "M"}${xAt(p.x).toFixed(1)},${yAt(p.y).toFixed(1)}`).join(" "));
</script>

{#if pts.length}
  <div class="cap">{isPower ? "Power curve" : "Pace curve"} · best efforts this activity</div>
  <div class="plate" bind:clientWidth={W}>
    <svg viewBox="0 0 {W} {H}" width={W} height={H} role="img" aria-label="Peak effort curve">
      <path d="{line} L{xAt(pts[pts.length-1].x).toFixed(1)},{(H-PAD_B).toFixed(1)} L{xAt(pts[0].x).toFixed(1)},{(H-PAD_B).toFixed(1)} Z" class="area" />
      <path d={line} class="curve" />
      {#each pts as p, i (p.x)}
        <!-- The last point sits PAD_R from the right edge, less than half its label's width at
             390 px: anchor that label's end there so it grows inwards instead of clipping. -->
        {@const anchor = i === pts.length - 1 && pts.length > 1 ? "end" : "middle"}
        <circle cx={xAt(p.x)} cy={yAt(p.y)} r="3.5" class="pt" />
        <text x={xAt(p.x)} y={yAt(p.y) - 8} class="pv" text-anchor={anchor}>{p.val}</text>
        <text x={xAt(p.x)} y={H - PAD_B + 14} class="xt" text-anchor={anchor}>{p.tick}</text>
      {/each}
    </svg>
  </div>
  <p class="hint serif">Best {isPower ? "power held" : "pace sustained"} for each duration{isPower ? "" : "/distance"}. Personal-best comparison is not shown here.</p>
{:else}
  <p class="none serif">No peak efforts recorded for this activity.</p>
{/if}

<style>
  .cap { margin-bottom: var(--space-2); }
  .plate { background: var(--surface); border: 1px solid var(--border-1); border-radius: var(--r-card); padding: 8px; }
  svg { display: block; width: 100%; height: auto; }
  .area { fill: var(--accent-area); stroke: none; }
  .curve { fill: none; stroke: var(--accent); stroke-width: 2; }
  .pt { fill: var(--accent); }
  .pv { font: 700 10px var(--font-ui); fill: var(--ink-0); }
  .xt { font: 500 9px var(--font-mono); fill: var(--ink-3); }
  .hint { margin: 8px 0 0; font-size: 12px; color: var(--ink-3); }
  .none { color: var(--ink-3); }
</style>
