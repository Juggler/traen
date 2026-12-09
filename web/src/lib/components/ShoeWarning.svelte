<script>
  // A shoe's warning sentence, exactly as the server gives it (the shoe has reached the distance the
  // athlete set), behind its flag: in a run's shoe pick (ShoePick) and on Profile's shoes (ShoesCard). The
  // Garmin card's key near its expiry wears the same flag (GarminCard), one look for "keep an eye on it".
  // A flag, never a hazard sign. The flag carries the colour and the words the ink: a sentence in an amber near
  // the accent read as a second orange on Profile (the audit of 2026-12-03).
  let { warning } = $props();
</script>

<p class="warn"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5.5 21V4" /><path d="M5.5 4.5h11.5l-2.5 4 2.5 4H5.5" /></svg>{warning}</p>

<style>
  .warn { display: flex; align-items: flex-start; gap: var(--space-2); margin: 0; font: 400 var(--fs-meta)/1.4 var(--font-ui);
          color: var(--ink-0); }
  .warn svg { flex: 0 0 auto; width: 16px; height: 16px; margin-top: 1px; fill: none; stroke: var(--warn); stroke-width: 1.8;
              stroke-linejoin: round; stroke-linecap: round; }
</style>
