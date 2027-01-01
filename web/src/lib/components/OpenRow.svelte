<script>
  // A row of a card that opens in place: the whole of it one control while it is shut, its day in a column of its own
  // where the card has days, then its name and what there is to know of it; the chevron turns over as it opens. What it
  // opens to is the card's (`children`).
  import Parts from "./Parts.svelte";
  /** `id` is the control's, `controls` that of what it opens to. `whenSaid` is how a screen reader hears `when` where it
   *  is cut short. Under the name stand `parts`, one line of them, and while the row is shut `note`, a text or several,
   *  each by its first lines (what it opens to says them whole), and `shut`, what else there is to see then. With `kept`
   *  what it opens to lives on while it is shut. `quiet`: what is over. */
  let { id, controls, open, ontoggle, name, when = null, whenSaid = null, parts = [], note = [], quiet = false, shut = null,
        kept = false, children } = $props();
  const notes = $derived([note].flat().filter(Boolean));
</script>

<li>
  <button type="button" class="row" {id} aria-expanded={open} aria-controls={controls} onclick={ontoggle}>
    {#if when}
      <span class="when tnum">{#if whenSaid}<span aria-hidden="true">{when}</span><span class="sr">{whenSaid}</span>{:else}{when}{/if}</span>
    {/if}
    <span class="what">
      <span class="name tnum" class:quiet>{name}</span>
      {#if parts.length}<span class="sub tnum"><Parts {parts} /></span>{/if}
      {#if !open}{#each notes as line, i (i)}{" "}<span class="sub clamp">{line}</span>{/each}{/if}
    </span>
    <svg class="chev" class:up={open} viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6" /></svg>
  </button>
  {#if !open}{@render shut?.()}{/if}
  {#if open || kept}<div class="opened" id={controls} hidden={!open}>{@render children()}</div>{/if}
</li>

<style>
  li { position: relative; min-width: 0; border-top: 1px solid var(--divider); }
  .row { display: flex; align-items: center; gap: var(--space-3); width: 100%; min-height: 56px; padding: var(--space-2) 0;
         border: none; background: none; color: inherit; text-align: left; cursor: pointer; }
  /* What stands under a shut row opens it too. */
  .row[aria-expanded="false"]::after { content: ""; position: absolute; inset: 0; }
  .row:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: var(--r-tag); }
  .when { flex: 0 0 72px; font: 600 var(--fs-meta)/1.35 var(--font-ui); color: var(--ink-1); overflow-wrap: anywhere; }
  .what { flex: 1 1 auto; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .name { font: 600 var(--fs-ui)/1.35 var(--font-ui); color: var(--ink-0); overflow-wrap: anywhere; }
  .quiet { color: var(--ink-1); }
  .sub { font: 500 var(--fs-small)/1.4 var(--font-ui); color: var(--ink-2); overflow-wrap: anywhere; }
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }
  .chev { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--ink-2); stroke-width: 2; stroke-linecap: round;
          stroke-linejoin: round; transition: transform var(--dur-1) var(--ease); }
  .chev.up { transform: rotate(180deg); }
  .opened { display: flex; flex-direction: column; gap: var(--space-3); padding: 0 0 var(--space-3); }
  .opened[hidden] { display: none; }
  /* Under a pointer alone: a tap leaves its hover behind on a phone. */
  @media (hover: hover) and (pointer: fine) {
    .row:hover .name { text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  }
</style>
