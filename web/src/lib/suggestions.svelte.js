// The "submit a suggestion" channel — report a bug or suggest an improvement.
// Beyond the POST/GET calls this keeps an unsent draft in localStorage so a
// half-typed suggestion survives tab switches, in-app navigation, and reloads;
// the draft only clears once the suggestion is actually sent.

import { fetchJson } from "./api.js";
const DRAFT_KEY = "traen.suggest.draft";
const KINDS = new Set(["idea", "bug", "other"]);

export async function loadSuggestions() {
  return (await fetchJson("/api/suggestions", { cache: "no-store" })).suggestions ?? [];
}

export async function submitSuggestion(body, kind = "idea") {
  const text = (body ?? "").trim();
  if (!text) throw new Error("empty");
  return fetchJson("/api/suggestions", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ body: text, kind: KINDS.has(kind) ? kind : "other" }),
  });
}

// ── draft persistence (localStorage, best-effort) ───────────────────────────
export function loadDraft() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return null;
    const d = JSON.parse(raw);
    return { body: typeof d.body === "string" ? d.body : "", kind: KINDS.has(d.kind) ? d.kind : "idea" };
  } catch {
    return null;
  }
}

export function saveDraft(body, kind) {
  try {
    if (!(body ?? "").trim()) {
      localStorage.removeItem(DRAFT_KEY);
      return;
    }
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ body, kind }));
  } catch {
    /* private mode / quota exceeded — draft persistence is a nicety, never fatal */
  }
}

export function clearDraft() {
  try {
    localStorage.removeItem(DRAFT_KEY);
  } catch {
    /* ignore */
  }
}
