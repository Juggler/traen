// Today bootstraps identity with its data. Other entries and recovery use /me.
// A generation prevents a response started before sign-out replacing the new state.
import { clearPlanTab, restorePlanTab } from "./planTab.svelte.js";
import { fetchJson, setUnauthorizedHandler } from "./api.js";

export const auth = $state({ email: null, checked: false, error: null, forbidden: false, version: 0 });

export function acceptIdentity(identity, version = auth.version) {
  if (version !== auth.version) return false;
  if (auth.email && auth.email !== identity?.email) {
    // Do not display a payload fetched while another account's state was mounted.
    signedOut();
    return false;
  }
  auth.email = identity?.email ?? null;
  // The Plan tab as this browser last saw it for this account, never another's. Signed out
  // (`/me` answers 200 with no email after `/logout`) clears the stored flag at once.
  if (auth.email) restorePlanTab(auth.email);
  else clearPlanTab();
  auth.checked = true;
  auth.error = null;
  auth.forbidden = false;
  return true;
}

export function accessDenied() {
  signedOut();
  auth.forbidden = true;
}

export async function loadMe() {
  const version = auth.version;
  try {
    const data = await fetchJson("/me", { cache: "no-store" });
    return acceptIdentity(data, version);
  } catch (e) {
    if (version !== auth.version) return false;
    if (e.status === 401) signedOut();
    else if (e.status === 403) accessDenied();
    else {
      auth.error = e;  // the Error, for LoadError
      auth.checked = true;
    }
    return false;
  }
}

export function signedOut() {
  clearPlanTab();
  auth.version += 1;
  auth.email = null;
  auth.checked = true;
  auth.error = null;
  auth.forbidden = false;
}

setUnauthorizedHandler(signedOut);
