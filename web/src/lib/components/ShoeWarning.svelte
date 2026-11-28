<script>
  // A shoe's warning sentence, exactly as the server gives it (the shoe has reached the distance the
  // athlete set), behind its flag: in a run's shoe pick (ShoePick) and on Profile's shoes (ShoesCard).
  // A flag, never a hazard sign.
  let { warning } = $props();
</script>

<p class="warn"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 21V4" /><path d="M5.5 4.5h11.5l-2.5 4 2.5 4H5.5" /></svg>{warning}</p>

<style>
  .warn { display: flex; align-items: flex-start; gap: var(--space-2); margin: 0; font: 600 var(--fs-meta)/1.4 var(--font-ui);
          color: var(--warn); }
  .warn svg { flex: 0 0 auto; width: 16px; height: 16px; margin-top: 1px; fill: none; stroke: currentColor; stroke-width: 1.8;
              stroke-linejoin: round; stroke-linecap: round; }
</style>
