// FNV-1a: a small, stable 32-bit hash of a string, by code point. It picks a session's photo
// (photos.js) and keeps the Plan tab's account as a digest (planTab.svelte.js); it is no secret.
export function fnv1a(text) {
  let h = 0x811c9dc5;
  for (const ch of text) {
    h ^= ch.codePointAt(0);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}
