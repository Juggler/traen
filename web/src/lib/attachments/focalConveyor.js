import { activeIndex, focalTransform, innerScrollTakes, wheelToHorizontal } from "../reel/focal.js";

// Svelte attachment: drives focal scaling/opacity/parallax on the cards inside
// a horizontal scroll container, and maps a Shift-held vertical wheel to
// horizontal scrolling (a plain vertical wheel scrolls the page). All per-frame work is transform/opacity writes (rAF-batched,
// reads-before-writes). Returns a teardown that detaches listeners and the rAF.
export function focalConveyor(opts = {}) {
  const {
    cardSelector = "[data-reel-card]",
    onActive = () => {},
    reducedMotion = false,
    falloffRatio = 0.5,
  } = opts;

  return (node) => {
    let rafId = 0;
    let lastActive = -1;

    function update() {
      rafId = 0;
      const rect = node.getBoundingClientRect();
      const viewportCenterX = rect.left + rect.width / 2;
      const falloff = rect.width * falloffRatio;
      const els = Array.from(node.querySelectorAll(cardSelector));

      // READ phase — gather all centers and inner elements before any write
      // (avoids layout thrash; querySelector calls are batched here too).
      const inners = els.map((el) => el.querySelector("[data-reel-inner]"));
      const centers = els.map((el) => {
        const r = el.getBoundingClientRect();
        return r.left + r.width / 2;
      });

      // Under reducedMotion, focalTransform returns identity (scale 1 / opacity 1 / no parallax); we still write it every frame so cards reset correctly even after a runtime motion-preference toggle, and we always compute activeIndex below for keyboard nav + virtualization.
      // WRITE phase.
      for (let i = 0; i < els.length; i++) {
        const t = focalTransform(centers[i] - viewportCenterX, falloff, { reducedMotion });
        els[i].style.transform = `scale(${t.scale.toFixed(4)})`;
        els[i].style.opacity = t.opacity.toFixed(3);
        const inner = inners[i];
        if (inner) inner.style.transform = `translateX(${t.parallax.toFixed(2)}px)`;
      }

      const idx = activeIndex(centers, viewportCenterX);
      if (idx !== lastActive) {
        lastActive = idx;
        onActive(idx);
      }
    }

    function schedule() {
      if (!rafId) rafId = requestAnimationFrame(update);
    }

    function onWheel(e) {
      const dx = wheelToHorizontal(e.deltaX, e.deltaY, e.shiftKey);
      if (dx === 0 || node.scrollWidth <= node.clientWidth) return;
      // A list or table inside a card scrolls itself first (it could not before:
      // every vertical wheel became a reel step).
      const boxes = [];
      for (let el = e.target; el && el !== node; el = el.parentElement) {
        const oy = getComputedStyle(el).overflowY;
        boxes.push({ scrollTop: el.scrollTop, scrollHeight: el.scrollHeight, clientHeight: el.clientHeight,
                     scrolls: oy === "auto" || oy === "scroll" });
      }
      if (innerScrollTakes(boxes, e.deltaY)) return;
      node.scrollLeft += dx;
      e.preventDefault();
    }

    const scrollOpts = { passive: true };
    node.addEventListener("scroll", schedule, scrollOpts);
    node.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("resize", schedule);
    schedule(); // initial paint

    return () => {
      node.removeEventListener("scroll", schedule, scrollOpts);
      node.removeEventListener("wheel", onWheel);
      window.removeEventListener("resize", schedule);
      if (rafId) cancelAnimationFrame(rafId);
    };
  };
}
