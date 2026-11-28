<script>
  // A module's heading (m003 UX-002): sentence case in the text face, never a capital label
  // above the module. `id` names the heading for a region that is labelled by it.
  let { title, id = undefined } = $props();
</script>

<div class="sh">
  <h2 class="t" {id}>{title}</h2>
</div>

<style>
  .sh { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-3); }
  .t { margin: 0; font: 700 var(--fs-lead)/1.25 var(--font-ui); color: var(--ink-0); }
</style>
