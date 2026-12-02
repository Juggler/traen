<script>
  // How a plan-matched activity went against its session, the first section of the activity's sheet,
  // drawn as the Session screen draws its "How it went" (ExecutionSummary, then the sets and the
  // zones), with how closely it followed the plan in the Week screen's words. The result comes before
  // the recorded detail (DESIGN.md, principle 6). Its table keeps the rows the plan set: a done figure
  // with nothing planned is on the card or in the Overview already (the design critic of 2026-12-02).
  import ExecutionSummary from "../ExecutionSummary.svelte";
  import SetTableCompare from "../SetTableCompare.svelte";
  import ZoneCompareBar from "../ZoneCompareBar.svelte";
  import { deltaRows } from "../../sessionView.js";
  import { comparesZones } from "../../zones.js";
  import { verdictWords } from "../../weekView.js";

  let { execution, sport, labelledby } = $props();
  const verdict = $derived(verdictWords({ status: execution.status, execution }));
  const unplanned = $derived(deltaRows(execution).filter((d) => !d.planned).map((d) => d.metric));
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
