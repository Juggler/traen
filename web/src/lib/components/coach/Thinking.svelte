<script>
  // The coach at work with nothing to show yet: "Thinking" under a passing light, or the turn's latest
  // progress note in its place ("Looking at last week") when the server sends one. It fades in, so a
  // quick answer that replaces it at once does not flash.
  import Shimmer from "./Shimmer.svelte";
  let { note = null } = $props();
</script>

<p class="thinking" role="status"><Shimmer text={note?.text || "Thinking"} /></p>

<style>
  .thinking { display: flex; align-items: center; min-height: 32px; margin: 0 0 var(--space-2); min-width: 0;
              font: 500 var(--fs-body)/1.4 var(--font-ui); animation: show var(--dur-2) var(--ease-out) 120ms backwards; }
  @keyframes show { from { opacity: 0; } }
</style>
