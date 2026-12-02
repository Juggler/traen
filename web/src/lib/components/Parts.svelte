<script>
  // A line of short parts joined by "·" (m003 UX-002, UX-017): "Tue 6 Oct · Swim · Key session",
  // "Duration · planned 46 min". It breaks only between parts, never inside one, and never leaves
  // a separator at either end of a line: each part carries its separator in front of it, and the
  // separator of a part that starts a line falls just outside the line's left edge, where it is
  // clipped. A part wider than the whole line wraps inside itself, as plain text would, so nothing
  // ever runs out of its column. A screen reader hears the parts with commas between them.
  // The clip is `overflow: clip`, which starts no formatting context of its own, so a line of parts
  // beside a float (the session card's photo) flows around the float's shape like any text.
  //
  //   <Parts parts={["Duration", "planned 46 min"]} />
  let { parts = [] } = $props();
  const shown = $derived((parts ?? []).filter((p) => p != null && p !== ""));
</script>

<span class="parts"><span class="in">{#each shown as p, i (i)}<span class="p">{#if i}<span class="sr">{", "}</span>{/if}{p}</span>{/each}</span></span>

<style>
  .parts { display: block; overflow: hidden; overflow: clip; }
  /* Every line starts one separator's width to the left of the column, so a line's first separator
     is outside it. The separator's room is the scale's --space-3. */
  .in { display: block; margin-left: calc(-1 * var(--space-3)); }
  /* The separator sits in the part's own left padding, so a part that wraps inside itself keeps
     its second line inside the column too. */
  .p { position: relative; display: inline-block; padding-left: var(--space-3); }
  .p::before { content: "·" / ""; position: absolute; left: 0; width: var(--space-3); text-align: center; }
</style>
