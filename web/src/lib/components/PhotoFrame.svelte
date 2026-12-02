<script>
  // A session's or activity's photo (m003 FEAT-006, UX-005): AVIF, then WebP, then the 800 px
  // WebP, with its own width and height so nothing shifts as it loads. The "sweep" crop curves
  // it out of the card's top-right corner, and a few quiet contour lines follow that curve
  // inside the photo's own box, so they never run under text. No text is ever set on a photo.
  // `contours` is how many: the session card, whose text flows around the curve, draws two, so
  // none comes near the text beside it.
  let { photo, crop = "sweep", sizes = "(max-width: 720px) 45vw, 260px", eager = false, contours = 4 } = $props();

  let w = $state(0);
  let h = $state(0);
  /** The contour lines' spacing: the scale's --space-2 step. */
  const CONTOUR_GAP = 8;

  /** Arcs parallel to the sweep's elliptical edge, centred on the box's top-right corner. */
  function arcs(width, height, n, gap) {
    const out = [];
    for (let k = 1; k <= n; k += 1) {
      const a = width + k * gap;
      const b = height + k * gap;
      out.push(`M${(width - a).toFixed(1)},0 A${a.toFixed(1)},${b.toFixed(1)} 0 0 0 ${width.toFixed(1)},${b.toFixed(1)}`);
    }
    return out;
  }
</script>

{#if photo}
  <div class="frame {crop}" bind:clientWidth={w} bind:clientHeight={h}>
    {#if crop === "sweep" && w && h}
      <svg class="contour" width={w} height={h} aria-hidden="true">
        {#each arcs(w, h, contours, CONTOUR_GAP) as d}<path {d} />{/each}
      </svg>
    {/if}
    <picture>
      <source type="image/avif" srcset={photo.avif} {sizes} />
      <source type="image/webp" srcset={photo.webp} {sizes} />
      <img src={photo.src} alt={photo.decorative ? "" : photo.alt} width={photo.width} height={photo.height}
           loading={eager ? "eager" : "lazy"} decoding="async" />
    </picture>
  </div>
{/if}

<style>
  .frame { position: relative; width: 100%; height: 100%; overflow: hidden; }
  .frame picture, .frame img { display: block; width: 100%; height: 100%; }
  .frame img { object-fit: cover; }
  .sweep picture { clip-path: ellipse(100% 100% at 100% 0%); }
  .contour { position: absolute; inset: 0; pointer-events: none; }
  .contour path { fill: none; stroke: var(--contour); stroke-width: 1; }
</style>
