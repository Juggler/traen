<script>
  // A screen whose data did not load (m003 UX-017): what failed, in words (failureLine), and a way
  // to try again. The server's own message is kept, small, for whoever reports the problem, with
  // the status only when it is an error's: a cut-off answer's 2xx is no "HTTP 200" failure.
  import Button from "./Button.svelte";
  import { failureLine } from "../api.js";
  let { what = "your training", error = null, onretry, retrying = false } = $props();
  const line = $derived(failureLine(error));
  const detail = $derived(error == null ? null
    : error.status >= 400 ? `HTTP ${error.status}: ${error.message}` : String(error));
</script>

<section class="err card" role="alert">
  <h2 class="t">Couldn’t load {what}</h2>
  <p class="b">{line}</p>
  {#if detail}<p class="d">{detail}</p>{/if}
  <Button variant="primary" chevron={false} onclick={onretry} busy={retrying}>{retrying ? "Trying again…" : "Try again"}</Button>
</section>

<style>
  .err { width: 100%; max-width: 640px; margin: 0 auto; display: flex; flex-direction: column; align-items: stretch;
         gap: var(--space-3); padding: var(--space-5); }
  .t { margin: 0; font: 700 var(--fs-title)/1.05 var(--font-display); font-stretch: var(--display-stretch); color: var(--ink-0); }
  .b { margin: 0; font: 400 var(--fs-body)/1.5 var(--font-ui); color: var(--ink-1); }
  .d { margin: 0; font: 400 var(--fs-meta)/1.4 var(--font-mono); color: var(--ink-2); overflow-wrap: anywhere; }
</style>
