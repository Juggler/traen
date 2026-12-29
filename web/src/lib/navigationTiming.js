// Browser-local evidence only. Never record concrete URLs, IDs, query strings,
// athlete identity or payloads. Request IDs correlate with server telemetry.
let sequence = 0;
let navigation = null;
const routes = [
  [/^\/api\/today(?:\?|$)/, "/api/today"],
  [/^\/api\/snapshot(?:\?|$)/, "/api/snapshot"],
  [/^\/api\/plan(?:\?|$)/, "/api/plan"],
  [/^\/api\/plan\/sessions\/[^/]+\/assessment/, "/api/plan/sessions/{session_id}/assessment"],
  [/^\/api\/plan\/sessions\//, "/api/plan/sessions/{session_id}"],
  [/^\/api\/plan\/weeks(?:\?|$)/, "/api/plan/weeks"],
  [/^\/api\/memory(?:\?|$)/, "/api/memory"],
  [/^\/api\/strength(?:\?|$)/, "/api/strength"],
  [/^\/api\/activity\//, "/api/activity/{activity_key}"],
  [/^\/api\/activities(?:\?|$)/, "/api/activities"],
];
const clock = () => globalThis.performance?.now?.() ?? 0;
function measure(name, start, end, detail) {
  try { globalThis.performance?.measure?.(name, { start, end, detail }); } catch { /* telemetry never gates a read */ }
}

export function navigationStarted(screen) {
  navigation = { screen, id: ++sequence, start: clock(), first: false, fresh: false };
}

export function contentRendered(screen, fresh = true) {
  const sample = navigation;
  if (!sample || sample.screen !== screen) return;
  const done = () => {
    if (navigation !== sample) return;
    const detail = { navigation: sample.id };
    if (!sample.first) {
      sample.first = true;
      measure(`traen:${screen}:navigation-to-first-content`, sample.start, clock(), detail);
    }
    if (fresh && !sample.fresh) {
      sample.fresh = true;
      measure(`traen:${screen}:navigation-to-fresh-detail`, sample.start, clock(), detail);
    }
  };
  if (globalThis.requestAnimationFrame) requestAnimationFrame(done);
  else done();
}

export function requestStarted(path) {
  const route = routes.find(([pattern]) => pattern.test(path))?.[1];
  if (!route) return () => {};
  const start = clock();
  const id = navigation?.id ?? null;
  return (response) => {
    const requestId = response?.headers?.get("x-request-id");
    measure("traen:api:request-duration", start, clock(), {
      route, navigation: id, status: response?.status ?? null,
      request_id: /^[a-f0-9]{12}$/.test(requestId ?? "") ? requestId : null,
    });
  };
}
