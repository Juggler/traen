/**
 * Keep a fixed surface clear of the software keyboard (a Svelte attachment). iOS draws the keyboard over the page
 * without resizing it (Android resizes the page, as index.html asks), which would leave the surface's text field under
 * it. The node gets the keyboard's height as `--sheet-lift` and what is still visible as `--sheet-room`.
 */
export function clearKeyboard(node) {
  const vv = window.visualViewport;
  if (!vv) return;
  const fit = () => {
    const page = document.documentElement.clientHeight;
    const zoomed = vv.scale > 1.01; // pinch-zoomed: the two heights no longer compare
    const lift = zoomed ? 0 : Math.max(0, page - vv.height - vv.offsetTop);
    node.style.setProperty("--sheet-lift", `${Math.round(lift)}px`);
    node.style.setProperty("--sheet-room", `${Math.round(zoomed ? page : vv.height)}px`);
  };
  vv.addEventListener("resize", fit);
  vv.addEventListener("scroll", fit);
  fit();
  return () => {
    vv.removeEventListener("resize", fit);
    vv.removeEventListener("scroll", fit);
  };
}
