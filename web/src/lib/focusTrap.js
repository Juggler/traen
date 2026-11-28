// Focus containment for a modal surface such as the bottom sheet (m003 UX-014 and its
// interaction states: "The sheet traps focus while it is open and returns focus to its opener
// when it closes"). Plain DOM, no runes, so it is tested against a real document; everything
// is resolved through the container's own document rather than a global one.

// What Tab can reach. Elements a sheet hides are not rendered at all ({#if}), so no layout
// test is needed, and none would work in the test DOM, which does no layout.
const TABBABLE = [
  "a[href]",
  "area[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "iframe",
  "audio[controls]",
  "video[controls]",
  "summary",
  "[contenteditable]:not([contenteditable='false'])",
  "[tabindex]",
].join(",");

/** The elements inside `root` that Tab reaches, in document order. */
export function tabbables(root) {
  return [...root.querySelectorAll(TABBABLE)].filter((el) => {
    const index = el.getAttribute("tabindex");
    return (index === null || Number(index) >= 0) && !el.closest("[hidden], [inert]");
  });
}

/**
 * Keep Tab inside `root`: Tab from its last stop wraps to the first, and Shift+Tab from the
 * first (or from `root` itself, which holds focus after a click on the sheet's text) wraps to
 * the last. Between those the browser moves focus as usual.
 * @param {HTMLElement} root
 * @param {KeyboardEvent} event a keydown inside `root`
 */
export function wrapTab(root, event) {
  if (event.key !== "Tab" || event.altKey || event.ctrlKey || event.metaKey) return;
  const stops = tabbables(root);
  const active = root.ownerDocument.activeElement;
  if (!stops.length) {
    event.preventDefault();
    root.focus({ preventScroll: true });
    return;
  }
  const first = stops[0];
  const last = stops[stops.length - 1];
  const within = active !== root && root.contains(active);
  if (event.shiftKey && (!within || active === first)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (!within || active === last)) {
    event.preventDefault();
    first.focus();
  }
}

/**
 * Focus containment for a modal's container (it needs `tabindex="-1"`): move focus into it,
 * hold it there while it is mounted, and hand it back to the element that had it before when
 * the container goes. Focus lands on `initial`, a visible stop such as the close button, so the
 * athlete sees where it is; without one it lands on the container. Focus moved outside by other
 * means (a script, an assistive technology) comes back the same way. Called from a Svelte
 * attachment, it reads no reactive state, so it runs once per mount.
 * @param {HTMLElement} root
 * @param {{ initial?: HTMLElement | null }} [options]
 */
export function trapFocus(root, { initial = null } = {}) {
  const doc = root.ownerDocument;
  const opener = doc.activeElement;
  const land = () => (initial && root.contains(initial) ? initial : root).focus({ preventScroll: true });
  const onKeydown = (event) => wrapTab(root, event);
  const onFocusIn = (event) => {
    if (!root.contains(event.target)) land();
  };
  root.addEventListener("keydown", onKeydown);
  doc.addEventListener("focusin", onFocusIn);
  if (!root.contains(doc.activeElement)) land();
  return () => {
    root.removeEventListener("keydown", onKeydown);
    doc.removeEventListener("focusin", onFocusIn);
    // Back to the opener, unless it went with the screen behind (a route change) or never
    // held focus (iOS Safari does not focus a tapped button).
    if (opener && opener !== doc.body && opener.isConnected && typeof opener.focus === "function") {
      opener.focus({ preventScroll: true });
    }
  };
}
