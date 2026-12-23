<script module>
  import { doneZones, effortTable, FLAT_M, lapTable, LAPS_LISTED, resultParts } from "../../recordingView.js";
  import { comparesZones } from "../../zones.js";

  /** Whether the recording holds more than its card says: a chart, efforts, laps, zones or a comparison. */
  export function recordingShows(rec, session = null) {
    return !!rec && !!(rec.streams || rec.parts?.length || rec.laps?.length > 1 || doneZones(rec).length
      || session?.swim_report || session?.execution?.sets?.length || resultParts(session, rec.parts).length);
  }
</script>

<script>
  // How a session went, from its recording: whether it followed its plan, the trace with the plan drawn on
  // it, each effort against what was asked (a session without efforts lists its laps), and the time in each
  // zone. One component for a done session and for an activity with no plan behind it (`session` null), so
  // the two screens show one recording alike.
  import EffortTable from "./EffortTable.svelte";
  import StreamChart from "./StreamChart.svelte";
  import Parts from "../Parts.svelte";
  import SetTableCompare from "../SetTableCompare.svelte";
  import SwimReportTable from "../SwimReportTable.svelte";
  import ZoneCompareBar from "../ZoneCompareBar.svelte";
  import { fmtDuration } from "../../durations.js";

  let { recording: rec, session = null } = $props();

  // A run's dynamics have a fold of their own (RecordingMore), and a flat course no profile worth a strip.
  const channels = $derived.by(() => {
    const { gct, vertical_oscillation, stride_length, ...drawn } = rec.streams?.channels ?? {};
    const heights = (drawn.altitude ?? []).filter((v) => v != null);
    if (heights.length && Math.max(...heights) - Math.min(...heights) < FLAT_M) delete drawn.altitude;
    return drawn;
  });
  const swimReport = $derived(rec.sport === "swim" ? session?.swim_report : null);
  const efforts = $derived(effortTable(rec.parts, rec.sport));
  const laps = $derived(!efforts && !swimReport && rec.laps?.length > 1 && rec.laps.length <= LAPS_LISTED ? lapTable(rec.laps, rec.sport) : null);
  const result = $derived(resultParts(session, rec.parts));
  const compared = $derived(session?.execution?.zones ?? []);
  const zones = $derived(comparesZones(compared) ? compared : doneZones(rec)[0] ?? []);
  // The sensor lost the pulse while the power or the speed shows work: every heart rate figure holds it.
  const lost = $derived(rec.headline?.hr_dropout?.affected_seconds ?? 0);
</script>

{#if result.length}<p class="result"><Parts parts={result} /></p>{/if}
{#if rec.streams}
  <StreamChart {channels} stepS={rec.streams.step_s} sport={rec.sport} parts={rec.parts} labels={efforts?.labels} />
{/if}
{#if lost}
  <p class="lost">The heart rate sensor read far too low for {fmtDuration(lost / 60)} of this session, so its heart rate figures are too low as well.</p>
{/if}
{#if swimReport}
  <SwimReportTable report={swimReport} compare={session.execution?.sets ?? []} />
{:else if efforts}
  <EffortTable table={efforts} label="Efforts" distance={rec.sport !== "bike"} />
{:else if session?.execution?.sets?.length}
  <!-- Compared by the watch's laps: the efforts have no place on the trace, so the sets stand on their own. -->
  <SetTableCompare sets={session.execution.sets} />
{:else if laps}
  <EffortTable table={laps} label="Laps" />
{/if}
{#if zones.length}<ZoneCompareBar {zones} />{/if}

<style>
  .result { margin: calc(-1 * var(--space-2)) 0 0; font: 500 var(--fs-ui)/1.4 var(--font-ui); color: var(--ink-1); }
  .lost { margin: 0; font: 400 var(--fs-meta)/1.45 var(--font-ui); color: var(--ink-2); }
</style>
