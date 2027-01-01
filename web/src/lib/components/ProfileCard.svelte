<script>
  // The frame of a card on the Profile's overview: its title, as high in every card whether or not something stands
  // beside it, then what the card holds. What the cards share looks the same by it: a `ul.rows` of rows that open in
  // place (OpenRow), a `p.hint` (`.gap` sets one off from what is over it) and an `a.more`, the quiet link to where
  // more is kept.
  import SectionHeader from "./SectionHeader.svelte";
  /** `id` is the title's, which names the card; `beside`: its one action, or whose the figures are. */
  let { title, id, beside = null, children } = $props();
</script>

<section class="card" aria-labelledby={id}>
  <div class="head"><SectionHeader {title} {id} />{@render beside?.()}</div>
  {@render children()}
</section>

<style>
  .card { padding: var(--space-1) var(--space-5) var(--space-5); display: flex; flex-direction: column; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: 44px; }
  /* Room for a title that wraps (the narrowest phones), clear of the first row's line; one line stays in the 44 px. */
  .head :global(h2) { padding-block: 6px; }
  .card :global(.rows) { list-style: none; margin: 0; padding: 0; }
  .card :global(.hint) { margin: 0; font: 500 var(--fs-meta)/1.5 var(--font-ui); color: var(--ink-2); }
  .card :global(.hint.gap) { margin-top: var(--space-3); }
  .card :global(.more) { align-self: flex-start; display: inline-block; padding: 13px 0; font: 600 var(--fs-meta)/1.4 var(--font-ui);
                         color: var(--ink-0); text-decoration: underline; text-underline-offset: 3px; text-decoration-thickness: 1px; }
  .card :global(.more:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; border-radius: 4px; }
  @media (hover: hover) and (pointer: fine) { .card :global(.more:hover) { text-decoration-thickness: 2px; } }
</style>
