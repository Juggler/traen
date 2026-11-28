// Pointer rules shared by the Stats charts' readouts (Tip.svelte).
//
// A mouse shows a readout on hover and hides it on leave. A finger has no hover:
// the browser fires enter, down, up and leave for one tap, so hiding on leave
// made a tapped readout vanish as the finger lifted, and a phone could never read
// a chart's numbers. A tap therefore pins the readout; the next tap on another
// mark replaces it, and a tap outside the chart clears it (Tip.svelte).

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
