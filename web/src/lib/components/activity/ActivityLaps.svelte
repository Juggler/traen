<script>
  import LapTable from "./LapTable.svelte";
  import { count } from "../../words.js";
  let { payload } = $props();
</script>

{#if payload.laps?.length}
  <div class="cap">Splits · {count(payload.laps.length, "lap")}</div>
  <LapTable laps={payload.laps} sport={payload.sport} />
{:else}
  <p class="none serif">No lap splits recorded.</p>
{/if}

<style>
  .cap { margin-bottom: var(--space-2); }
  .none { color: var(--ink-3); }
</style>
