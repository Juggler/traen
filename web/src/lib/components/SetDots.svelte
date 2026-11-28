<script>
  // One dot per planned set of an exercise in the strength log (StrengthSetTable), from its live
  // draft, in the tone each outcome takes on every set table (status.js `outcomeTone`); the set's
  // outcome is its title, and `label` says the exercise's count for a screen reader.
  import { outcomeTone } from "../status.js";

  let { outcomes = [], label = null } = $props();
</script>

<span class="dots" aria-label={label}>
  {#each outcomes as outcome, index (index)}
    <i style="background:{outcomeTone(outcome)}" title={`Set ${index + 1}: ${outcome.replaceAll("_", " ")}`}></i>
  {/each}
</span>

<style>
  .dots { display: inline-flex; gap: 4px; align-items: center; flex: none; }
  i { display: block; width: 8px; height: 8px; border-radius: 50%; }
</style>
