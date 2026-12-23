<script module>
  import { figureGroups } from "../../recordingFigures.js";

  /** Whether there is anything to add to the card and the trace. */
  export const hasMore = (rec, session = null) => !!rec && !!(figureGroups(rec, session).length || rec.peaks?.length);
</script>

<script>
  // Everything else a recording holds, after how it went: every figure, open, since looking for one is why
  // the athlete is here, then the long ones folded, each under its own name (its laps with every column, its
  // best efforts, a run's dynamics). They were tabs on a second screen.
  import ActivityCurve from "./ActivityCurve.svelte";
  import ActivityDynamics from "./ActivityDynamics.svelte";
  import Fold from "../Fold.svelte";
  import LapTable from "./LapTable.svelte";
  import StatGrid from "./StatGrid.svelte";
  import ZoneCompareBar from "../ZoneCompareBar.svelte";
  import { doneZones } from "../../recordingView.js";
  import { comparesZones } from "../../zones.js";

  let { recording: rec, session = null } = $props();
  const uid = $props.id();

  const groups = $derived(figureGroups(rec, session));
  // The zones "How it went" does not draw: heart rate's on a ride read by its power.
  const zones = $derived.by(() => {
    const compared = session?.execution?.zones ?? [];
    const drawn = comparesZones(compared) ? compared.map((z) => z.metric) : [doneZones(rec)[0]?.[0]?.metric];
    return doneZones(rec).filter((rows) => !drawn.includes(rows[0].metric));
  });
  // The trends, or the averages alone: a watch can summarise a run's dynamics and stream none of them.
  const dynamic = $derived(Object.values(rec.dynamics ?? {}).some(Number.isFinite)
    || ["gct", "vertical_oscillation", "stride_length"].some((k) => Array.isArray(rec.streams?.channels?.[k])));
  const folds = $derived([
    rec.laps?.length > 1 ? { id: "laps", name: "Laps", count: rec.laps.length } : null,
    rec.peaks?.length ? { id: "peaks", name: "Best efforts" } : null,
    dynamic ? { id: "dynamics", name: "Running dynamics" } : null,
  ].filter(Boolean));
  let open = $state({});
</script>

{#if groups.length || zones.length}
  <section class="card" aria-labelledby="{uid}-figures">
    <h2 class="h" id="{uid}-figures">Figures</h2>
    {#each groups as g (g.title ?? "figures")}<StatGrid title={g.title} stats={g.stats} />{/each}
    {#each zones as rows (rows[0].metric)}<ZoneCompareBar zones={rows} />{/each}
  </section>
{/if}
{#each folds as f (f.id)}
  <section class="card fold" aria-labelledby="{uid}-{f.id}-h">
    <h2 class="h" id="{uid}-{f.id}-h">
      <Fold title open={!!open[f.id]} controls="{uid}-{f.id}" ontoggle={() => (open[f.id] = !open[f.id])}>
        {f.name}{#if f.count}{" "}<span class="count">{f.count}</span>{/if}
      </Fold>
    </h2>
    <div id="{uid}-{f.id}" class="in" hidden={!open[f.id]}>
      {#if open[f.id]}
        {#if f.id === "laps"}<LapTable laps={rec.laps} sport={rec.sport} />
        {:else if f.id === "peaks"}<ActivityCurve payload={rec} />
        {:else}<ActivityDynamics payload={rec} />{/if}
      {/if}
    </div>
  </section>
{/each}

<style>
  .card { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-5) var(--space-5); min-width: 0; }
  .fold { padding-block: var(--space-2); gap: 0; }
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .fold .h :global(.fold) { font: inherit; }
  .count { margin-left: var(--space-1); font: 500 var(--fs-meta) var(--font-ui); color: var(--ink-2); }
  .in { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; padding: var(--space-1) 0 var(--space-3); }
  .in[hidden] { display: none; }
</style>
