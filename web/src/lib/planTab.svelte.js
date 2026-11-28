// Whether the navigation shows the Plan tab (P3-SPEC decision 1): the athlete holds a goal, phase,
// week, gate or rule. The flag arrives on Today's read (`has_plan`, the read the app opens on) and on
// the Plan page's own; between them, a start on another screen (a refresh on #/stats) shows what
// this browser last saw for the SAME account: the flag is kept with a digest of the account's email
// (never the email), another account signing in never sees it (`restorePlanTab`, from
// `acceptIdentity`), and signing out removes it (`clearPlanTab`).
import { fnv1a } from "./hash.js";

const KEY = "traen.planTab";

// The account is kept as a digest, never the email itself (FNV-1a, 32 bits, hex): it is only ever
// compared for equality with the signed-in account's own.
export function accountDigest(email) {
  return fnv1a(String(email)).toString(16).padStart(8, "0");
}

function storedFor(email) {
  try { return !!email && globalThis.localStorage?.getItem(KEY) === accountDigest(email); } catch { return false; }
}

export const planTab = $state({ shown: false });

/** The flag this browser last saw for `email`'s account; false for any other account. */
export function restorePlanTab(email) {
  planTab.shown = storedFor(email);
}

/** Take the flag from a fresh read, for the account `email` is signed in as. */
export function setPlanTab(shown, email) {
  planTab.shown = !!shown;
  try {
    if (shown && email) globalThis.localStorage?.setItem(KEY, accountDigest(email));
    else globalThis.localStorage?.removeItem(KEY);
  } catch { /* storage refused: the flag still holds for this tab */ }
}

/** Signing out: the flag leaves this browser. */
export function clearPlanTab() {
  planTab.shown = false;
  try { globalThis.localStorage?.removeItem(KEY); } catch { /* storage refused */ }
}
