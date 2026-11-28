import { acceptIdentity, accessDenied, auth, loadMe, signedOut } from "./auth.svelte.js";
import { loadToday } from "./pages.js";

export async function readTodayState({ onData, onError }) {
  const version = auth.version;
  try {
    const data = await loadToday();
    if (!acceptIdentity(data.identity, version)) return false;
    onData(data);
    return true;
  } catch (e) {
    if (version !== auth.version) return false;
    if (e.status === 401) signedOut();
    else if (e.status === 403) accessDenied();
    else {
      // The backend resolves identity before computation, including its 500 response.
      // Only a transport/proxy failure needs a separate identity read on recovery.
      if (e.data?.identity) {
        if (!acceptIdentity(e.data.identity, version)) return false;
      } else if (!auth.checked) {
        await loadMe();
      }
      if (version === auth.version) onError(e);
    }
    return false;
  }
}

/** Today authenticates itself. Other entry points retain their independent /me read,
 * so a broken Today computation cannot gate Calendar, sessions or Stats. */
export async function bootstrapApp(screen, reads) {
  // App's active-route effect starts the required data once identity is known.
  // There is no independent startup data queue to race a navigation or refresh.
  return screen === "today" ? reads.readToday() : loadMe();
}
