// Shared media query for the Reel's immersive landscape mode: a phone held
// sideways. Orientation + a short viewport + a coarse pointer reliably isolates
// phones — a desktop (fine pointer, tall window) never matches, so PCs always
// keep the normal layout regardless of window width.
export const IMMERSIVE_QUERY =
  "(orientation: landscape) and (max-height: 600px) and (pointer: coarse)";
