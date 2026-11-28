// Browser-local marks only: no athlete data and no telemetry request. One opening
// sample per document; reload resets it. DevTools can compare request and visible time.
let requested = false;
let received = false;
let usable = false;
export function todayRequested() {
  if (requested || !globalThis.performance?.mark) return;
  requested = true;
  performance.mark("traen:today:request");
}
export function todayReceived() {
  if (!requested || received) return;
  received = true;
  performance.mark("traen:today:response");
  performance.measure("traen:today:request-duration", "traen:today:request", "traen:today:response");
}
export function todayUsable() {
  if (!received || usable) return;
  usable = true;
  performance.mark("traen:today:usable");
  performance.measure("traen:today:open-to-usable", { start: 0, end: "traen:today:usable" });
}
