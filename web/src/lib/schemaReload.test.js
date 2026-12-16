// An open tab that kept its bundle through a deploy reloads itself once, for a snapshot of a newer
// schema than the one it was built for (schemaReload.js).
import { describe, expect, it, vi } from "vitest";
import { SNAPSHOT_SCHEMA, reloadForNewerSchema, tabStorage } from "./schemaReload.js";
import { memoryStorage } from "./testing.js";

describe("reloadForNewerSchema", () => {
  it("reloads once for a snapshot of a newer schema, and marks the tab", () => {
    const storage = memoryStorage();
    const reload = vi.fn();
    expect(reloadForNewerSchema({ schema_version: SNAPSHOT_SCHEMA + 1 }, storage, reload)).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
    expect(storage.keys()).toEqual([`traen:schema-reload:${SNAPSHOT_SCHEMA + 1}`]);
  });

  it("never loops: the same newer schema again leaves the page as it is", () => {
    const storage = memoryStorage();
    const reload = vi.fn();
    reloadForNewerSchema({ schema_version: 7 }, storage, reload, 6);
    expect(reloadForNewerSchema({ schema_version: 7 }, storage, reload, 6)).toBe(false);
    expect(reload).toHaveBeenCalledOnce();
    // A later deploy's schema reloads once more.
    expect(reloadForNewerSchema({ schema_version: 8 }, storage, reload, 6)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("leaves a snapshot of this bundle's schema, an older one or one that names none", () => {
    const reload = vi.fn();
    for (const snapshot of [{ schema_version: 6 }, { schema_version: 5 }, {}, null, { schema_version: "7a" }]) {
      expect(reloadForNewerSchema(snapshot, memoryStorage(), reload, 6)).toBe(false);
    }
    expect(reload).not.toHaveBeenCalled();
  });

  it("does not reload where the tab keeps no session storage, since nothing would stop a loop", () => {
    const reload = vi.fn();
    const refusing = { getItem: () => { throw new Error("SecurityError"); }, setItem: () => {} };
    expect(reloadForNewerSchema({ schema_version: 7 }, null, reload, 6)).toBe(false);
    expect(reloadForNewerSchema({ schema_version: 7 }, refusing, reload, 6)).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });
});

describe("tabStorage", () => {
  it("is the tab's session storage, null where there is none, and null where reading it throws", () => {
    const kept = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
    const storage = memoryStorage();
    try {
      vi.stubGlobal("sessionStorage", storage);
      expect(tabStorage()).toBe(storage);
      vi.stubGlobal("sessionStorage", undefined);
      expect(tabStorage()).toBeNull();
      vi.unstubAllGlobals();
      Object.defineProperty(globalThis, "sessionStorage", {
        configurable: true, get: () => { throw new Error("SecurityError"); },
      });
      expect(tabStorage()).toBeNull();
    } finally {
      vi.unstubAllGlobals();
      Object.defineProperty(globalThis, "sessionStorage", kept);
    }
  });
});
