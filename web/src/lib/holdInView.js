// A column a wide screen holds in view while the column beside it scrolls (DESIGN.md, "Desktop": a
// session's card, an activity's). It is held only while it fits what its scroller shows: a card taller
// than that, held, kept its foot (the intensity profile) out of reach until the page's end. The attachment
// marks the node `data-held` while it fits; the screen's own CSS makes a marked node sticky in its wide
// layout only, so a phone and a narrow panel (the Calendar's side sheet) never hold it. A sticky node stops
// at its scroller's padding (the shell's content keeps 26 px under the top bar), so `top: 0` holds it where
// it starts.
//
//   <div class="held" {@attach holdInView}>…</div>    @container (…) { .held:global([data-held]) { position: sticky; top: 0; } }

/** The nearest ancestor that scrolls vertically: the shell's content on a wide screen, or a screen's own
 *  (an activity's), else the document. Found again on each fit: a window crossing the phone's width
 *  changes which element scrolls. */
function scrollerOf(node) {
  for (let p = node.parentElement; p; p = p.parentElement) {
    const y = getComputedStyle(p).overflowY;
    if (y === "auto" || y === "scroll") return p;
  }
  return document.scrollingElement;
}

/** What a scroller shows inside its padding, where a sticky node is held. */
function shown(scroller) {
  if (!scroller) return 0;
  const style = getComputedStyle(scroller);
  return scroller.clientHeight - parseFloat(style.paddingTop || "0") - parseFloat(style.paddingBottom || "0");
}

/** Whether a node of `height` px is held in a scroller showing `visible` px. */
export const fitsHeld = (height, visible) => height > 0 && height <= visible;

export function holdInView(node) {
  const fit = () => node.toggleAttribute("data-held", fitsHeld(node.offsetHeight, shown(scrollerOf(node))));
  // The node's height changes with its words and its state (a mark, a badge); the scroller's with the window.
  const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(fit);
  watch?.observe(node);
  window.addEventListener("resize", fit);
  fit();
  return () => {
    watch?.disconnect();
    window.removeEventListener("resize", fit);
  };
}
