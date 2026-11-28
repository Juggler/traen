<script>
  // A line of short parts joined by "·" (m003 UX-002, UX-017): "Tue 6 Oct · Swim · Key session",
  // "Duration · planned 46 min". It breaks only between parts, never inside one, and never leaves
  // a separator at either end of a line: each part carries its separator in front of it, and the
  // separator of a part that starts a line falls just outside the line's left edge, where it is
  // clipped. A part wider than the whole line wraps inside itself, as plain text would, so nothing
  // ever runs out of its column. A screen reader hears the parts with commas between them.
  //
  //   <Parts parts={["Duration", "planned 46 min"]} />
  let { parts = [] } = $props();
  const shown = $derived((parts ?? []).filter((p) => p != null && p !== ""));
</script>

<span class="parts"><span class="in">{#each shown as p, i (i)}<span class="p">{#if i}<span class="sr">{", "}</span>{/if}{p}</span>{/each}</span></span>

<style>
  .parts { display: block; overflow: hidden; }
  /* Every line starts one separator's width to the left of the column, so a line's first separator
     is outside it. */
  .in { display: block; margin-left: -1em; }
  /* The separator sits in the part's own left padding, so a part that wraps inside itself keeps
     its second line inside the column too. */
  .p { position: relative; display: inline-block; padding-left: 1em; }
  .p::before { content: "·" / ""; position: absolute; left: 0; width: 1em; text-align: center; }
</style>
