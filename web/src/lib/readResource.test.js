import { describe, expect, it, vi } from "vitest";
import { readResource } from "./readResource.js";
const defer = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };

describe("shared resource reads", () => {
  it("deduplicates simultaneous startup and route callers", async () => {
    const gate = defer();
    const read = vi.fn(() => gate.promise);
    const resource = readResource(read);
    const first = resource.ensure();
    expect(resource.ensure()).toBe(first);
    gate.resolve(true);
    await first;
    expect(await resource.ensure()).toBe(true);
    expect(read).toHaveBeenCalledOnce();
  });

  it("a write during startup invalidates publication and queues one non-overlapping read", async () => {
    const gates = [defer(), defer()];
    const checks = [];
    const read = vi.fn((current) => { checks.push(current); return gates[checks.length - 1].promise; });
    const resource = readResource(read);
    const pending = resource.ensure();
    resource.invalidate();
    resource.invalidate();
    expect(resource.ensure()).toBe(pending);
    expect(checks[0]()).toBe(false);
    expect(read).toHaveBeenCalledOnce();
    gates[0].resolve(true);
    await vi.waitFor(() => expect(read).toHaveBeenCalledTimes(2));
    expect(checks[1]()).toBe(true);
    gates[1].resolve(true);
    expect(await pending).toBe(true);
  });

  it("failed reads wait for explicit invalidation before retrying", async () => {
    const read = vi.fn().mockResolvedValue(false);
    const resource = readResource(read);
    expect(await resource.ensure()).toBe(false);
    expect(await resource.ensure()).toBe(false);
    expect(read).toHaveBeenCalledOnce();
    resource.invalidate();
    await resource.ensure();
    expect(read).toHaveBeenCalledTimes(2);
  });

  it("defers a queued invalidation if its page is left before the current read finishes", async () => {
    const gate = defer();
    let wanted = true;
    const read = vi.fn().mockReturnValueOnce(gate.promise).mockResolvedValue(true);
    const resource = readResource(read, () => wanted);
    const pending = resource.ensure();
    resource.invalidate();
    wanted = false;
    gate.resolve(true);
    expect(await pending).toBe(false);
    expect(read).toHaveBeenCalledOnce();
    wanted = true;
    expect(await resource.ensure()).toBe(true);
    expect(read).toHaveBeenCalledTimes(2);
  });
});
