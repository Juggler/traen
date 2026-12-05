// Pointer rules shared by the Stats charts' readouts (Tip.svelte) and by the marks that open a page.
//
// A mouse shows a readout on hover and hides it on leave. A finger has no hover:
// the browser fires enter, down, up and leave for one tap, so hiding on leave
// made a tapped readout vanish as the finger lifted, and a phone could never read
// a chart's numbers. A tap therefore pins the readout; the next tap on another
// mark replaces it, and a tap outside the chart clears it (Tip.svelte).
//
// A mark that opens a page (a week on the Calendar, a session, an activity) is a link, one way on
// every chart (`opener`, `rove`). A mouse click or a key opens it at once. A finger's first tap only
// pins the mark's readout, with a line that says a second tap opens it, and the second tap on the same
// mark opens it: a bar can be 3 px wide under a fingertip, so the first tap shows which one it hit.
// A chart's marks are one tab stop: the arrow keys, Home and End move between them.

/** A touch or pen pointer: one with no hover. */
export function isTap(event) {
  return event?.pointerType === "touch" || event?.pointerType === "pen";
}

/**
 * A pointerleave handler that clears the readout for a mouse only.
 * `clear` is called with no arguments.
 */
export function leave(clear) {
  return (event) => {
    if (!isTap(event)) clear();
  };
}

/**
 * One chart's opening marks: `down` on each mark's pointerdown, `arm` on its click. `arm` answers
 * true when the click was a finger's first tap on that mark: the link is held, and the caller pins
 * the readout with a "Tap again" line. Otherwise the link opens. `disarm` when the readout is cleared,
 * so the next tap arms again. `focus` shows a mark's readout when a key moved focus to it (`show`), and
 * `blur` clears that readout (`clear`) as focus leaves; a mark a pointer focused keeps the pointer's.
 */
export function opener() {
  let pointer = "mouse";
  let armed = null;
  let keyed = false;
  return {
    down(event) { pointer = event.pointerType || "mouse"; },
    arm(event, key) {
      // detail 0: a key pressed Enter on the link, which opens it.
      if (event.detail === 0 || !isTap({ pointerType: pointer }) || armed === key) return false;
      event.preventDefault();
      armed = key;
      return true;
    },
    disarm() { armed = null; },
    focus(event, show) {
      if (!event.currentTarget.matches(":focus-visible")) return;
      keyed = true;
      show();
    },
    blur(clear) {
      if (keyed) clear();
      keyed = false;
    },
  };
}

/** A mark's keydown: the arrow keys, Home and End move focus among its chart's marks ([data-mark]). */
export function rove(event) {
  const marks = [...(event.currentTarget.ownerSVGElement?.querySelectorAll("[data-mark]") ?? [])];
  const at = marks.indexOf(event.currentTarget);
  const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: marks.length - 1 }[event.key];
  if (to === undefined || at < 0) return;
  // The reel's own arrow keys step to the next card: these stay on the chart.
  event.preventDefault();
  event.stopPropagation();
  marks[Math.max(0, Math.min(marks.length - 1, to))]?.focus();
}
