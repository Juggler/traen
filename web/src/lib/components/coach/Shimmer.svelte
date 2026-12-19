<script>
  // Words that say the coach is at work ("Thinking", "Reading your week"), with a light passing over
  // them left to right, as the chat apps do. Drawn with opacity alone (DESIGN.md, principle 8; no
  // gradient): the words in `--ink-2`, and over them the same words in `--ink-0`, each letter of which
  // brightens in turn, so the text never reads fainter than its own ink. Under reduced motion the light
  // stays off and the words hold still. The copy is hidden from a screen reader, which reads the words once.
  let { text = "" } = $props();
  const STEP_MS = 45;
  const letters = $derived([...text]);
  // A pass runs the words' length, then rests before the next: two seconds, or longer for a long label.
  const period = $derived(Math.max(2000, letters.length * STEP_MS + 700));
</script>

<span class="shimmer">
  <span class="words">{text}</span>
  <span class="light" aria-hidden="true" style="--period: {period}ms">{#each letters as letter, i (i)}<span
    style="animation-delay: {i * STEP_MS}ms">{letter}</span>{/each}</span>
</span>

<style>
  .shimmer { position: relative; display: inline-block; max-width: 100%; vertical-align: bottom; }
  .words { display: block; color: var(--ink-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .light { position: absolute; inset: 0; color: var(--ink-0); white-space: pre; overflow: hidden; pointer-events: none; }
  .light span { opacity: 0; animation: glint var(--period) linear infinite; }
  @keyframes glint {
    0% { opacity: 0; }
    8% { opacity: 1; }
    22% { opacity: 0; }
    100% { opacity: 0; }
  }
  @media (prefers-reduced-motion: reduce) { .light { display: none; } }
</style>
