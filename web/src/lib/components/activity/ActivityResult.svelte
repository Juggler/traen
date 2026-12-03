<script module>
  import { deltaRows, scoreShown } from "../../sessionView.js";
  import { comparesZones } from "../../zones.js";
  import { verdictWords } from "../../weekView.js";

  // The metrics the table leaves out: a done figure with nothing planned, and what the card states
  // with its plan (`stated`, ActivityDetail).
  const omitted = (ex, stated) => [...deltaRows(ex).filter((d) => !d.planned).map((d) => d.metric), ...stated];

  /** Whether "How it went" has anything the card does not already say: a verdict, a status word, the
   *  score, a row, the sets, the zones, or a logged session's sentence. With nothing, the section goes. */
  export function saysMore(ex, stated = []) {
    if (!ex) return false;
    const omit = omitted(ex, stated);
    const rows = deltaRows(ex, { omit });
    return !!(verdictWords({ status: ex.status, execution: ex }) || ex.status === "partial" || ex.status === "modified"
      || ex.strength || ex.no_device_data || rows.length || scoreShown(ex, { omit, rows })
      || ex.sets?.length || comparesZones(ex.zones));
  }
</script>

<script>
  // How a plan-matched activity went against its session, the first section of the activity's sheet,
  // drawn as the Session screen draws its "How it went" (ExecutionSummary, then the sets and the
  // zones), with how closely it followed the plan in the Week screen's words. The result comes before
  // the recorded detail (DESIGN.md, principle 6). Its table keeps the rows the plan set and the card
  // does not state: a done figure with nothing planned is on the card or in the Overview already (the
  // design critic of 2026-12-02), and the card captions its time and distance with their plan.
  import ExecutionSummary from "../ExecutionSummary.svelte";
  import SetTableCompare from "../SetTableCompare.svelte";
  import ZoneCompareBar from "../ZoneCompareBar.svelte";

  let { execution, sport, labelledby, stated = [] } = $props();
  const verdict = $derived(verdictWords({ status: execution.status, execution }));
  const unplanned = $derived(omitted(execution, stated));
  // Drawn only with a planned and a done minute to compare (zones.js), as the Session screen draws it.
  const hasZones = $derived(comparesZones(execution.zones));
</script>

<h2 class="h" id={labelledby}>How it went</h2>
{#if verdict}<p class="verdict">{verdict}</p>{/if}
<ExecutionSummary {execution} status={execution.status} {sport} omit={unplanned} />
{#if execution.sets?.length}<SetTableCompare sets={execution.sets} />{/if}
{#if hasZones}<ZoneCompareBar zones={execution.zones} />{/if}

<style>
  .h { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
  .verdict { margin: calc(-1 * var(--space-2)) 0 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--ink-2); }
</style>
