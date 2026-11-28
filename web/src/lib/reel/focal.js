export const FOCAL_DEFAULTS = { minScale: 0.82, minOpacity: 0.5, parallaxMax: 24 };

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

// Visual transform for one card given its signed distance (px) from the
// viewport center and the falloff distance (px) over which it decays to the
// floor. Cards never scale above 1 (canvas-crispness rule).
export function focalTransform(distance, falloff, opts = {}) {
  const cfg = { ...FOCAL_DEFAULTS, ...opts };
  if (cfg.reducedMotion) return { scale: 1, opacity: 1, parallax: 0 };
  const safe = falloff > 0 ? falloff : 1;
  const n = Math.min(Math.abs(distance) / safe, 1); // 0 at center → 1 at/after falloff
  return {
    scale: 1 - n * (1 - cfg.minScale),
    opacity: 1 - n * (1 - cfg.minOpacity),
    parallax: clamp((distance / safe) * cfg.parallaxMax, -cfg.parallaxMax, cfg.parallaxMax),
  };
}

// Index of the card whose center is nearest the viewport center (first on
// ties), or -1 if there are no cards.
export function activeIndex(centers, viewportCenterX) {
  let best = -1;
  let bestDist = Infinity;
  for (let i = 0; i < centers.length; i++) {
    const d = Math.abs(centers[i] - viewportCenterX);
    if (d < bestDist) {
      bestDist = d;
      best = i;
    }
  }
  return best;
}

// Decide the horizontal scroll delta from a wheel event. A plain vertical wheel
// is the page's: cards are as tall as their content (m003 TASK-013), so it
// scrolls down to the takeaway and the action. Shift with a vertical wheel steps
// the reel ("scroll down = advance"); horizontal-dominant wheels (trackpads) are
// left to native handling, which scrolls the reel itself.
export function wheelToHorizontal(deltaX, deltaY, shift = false) {
  return shift && Math.abs(deltaY) > Math.abs(deltaX) ? deltaY : 0;
}

// Whether a vertical wheel belongs to scrollable content inside a card (a list, a
// table) rather than to the conveyor: true when any box between the pointer and
// the track can still scroll in the wheel's direction. `boxes` is that chain,
// innermost first, each { scrollTop, scrollHeight, clientHeight, scrolls } where
// `scrolls` says its overflow-y is auto or scroll. At the content's end the wheel
// goes back to moving the reel.
export function innerScrollTakes(boxes, deltaY) {
  if (!deltaY) return false;
  return boxes.some((b) => b.scrolls && b.scrollHeight > b.clientHeight + 1 &&
    (deltaY > 0 ? b.scrollTop + b.clientHeight < b.scrollHeight - 1 : b.scrollTop > 0));
}
