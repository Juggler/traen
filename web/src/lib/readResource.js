// One in-flight read per resource, shared by startup, navigation and refresh.
// Invalidation during a read queues a fresh pass; its obsolete result must not
// publish. This is not a timed cache: callers invalidate on writes/wake/sync.
export function readResource(read, wanted = () => true) {
  let revision = 0;
  let settled = -1;
  let success = false;
  let pending = null;
  return {
    invalidate() { revision += 1; },
    ensure() {
      if (settled === revision) return Promise.resolve(success);
      if (pending) return pending;
      pending = (async () => {
        for (;;) {
          // A write may invalidate a request just before its page is left.
          // Keep it dirty until needed; never start trailing offscreen work.
          if (!wanted()) return false;
          const started = revision;
          const current = () => started === revision;
          const ok = await read(current);
          if (!current()) continue;
          settled = started;
          success = ok !== false;
          return success;
        }
      })().finally(() => { pending = null; });
      return pending;
    },
  };
}
