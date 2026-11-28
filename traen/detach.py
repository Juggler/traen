"""Spawning work that must OUTLIVE the request which started it.

``asyncio.create_task`` copies the current context. That is usually what you
want — the athlete scope, the subject, the request id all travel with the task —
but it is wrong for anything *request-scoped*, because the copy keeps working
after the request it belongs to has been answered and logged.

The concrete case this exists for: a swim parse is a job the server owns, which
the request only starts (``traen/interactions/swim_jobs.py``). A pump spawned the
ordinary way inherits the request's database counter, so a whole parse's queries
would be attributed to whichever HTTP request happened to spawn it — and, worse,
queries it makes *before* the request finishes would land on that request's
telemetry line as though the athlete's POST had done them. (The coach chat hit
this first, until it was deleted.)

Why a neutral module rather than fixing it at either end:

- ``traen/interactions`` must not import ``traen/app``: it would invert the
  dependency direction (``architecture.md``), since the core does not know it is
  being served over HTTP.
- ``traen/app`` cannot reach into the job's pump to change how it spawns.

So the two meet here, in a leaf module that imports nothing of either. The
observability layer REGISTERS the vars that must not survive detachment; the
spawner ASKS for a context without them. Neither knows about the other.

An empty registry (a CLI run, a Job, a test that never imported the
telemetry middleware) makes ``detached_context()`` an ordinary context copy, so
this is inert wherever it is not needed.
"""

from __future__ import annotations

import contextvars

# Vars whose value belongs to ONE request and must not be inherited by work that
# outlives it. Registered by whoever owns the var, so this module needs no
# knowledge of what is being cleared.
_REQUEST_SCOPED: list[contextvars.ContextVar] = []


def register_request_scoped(var: contextvars.ContextVar) -> None:
    """Declare that ``var`` must be cleared in any detached context.

    Idempotent: the app builds its middleware more than once in tests, and a
    var registered twice would be cleared twice for no benefit.
    """
    if var not in _REQUEST_SCOPED:
        _REQUEST_SCOPED.append(var)


def detached_context() -> contextvars.Context:
    """A copy of the current context with every request-scoped var cleared.

    Pass to ``asyncio.create_task(coro, context=...)``. Everything else is
    preserved deliberately — the athlete scope and the subject are exactly what
    a detached job still needs (the swim-report pump, the shoe-pick sweeper); it
    is only the per-request observability that must not travel.

    ``copy_context()`` returns a snapshot, and running a callable inside it
    mutates that snapshot rather than the caller's context — which is what makes
    the clearing invisible to the request still being served.
    """
    ctx = contextvars.copy_context()

    def _clear() -> None:
        for var in _REQUEST_SCOPED:
            var.set(None)

    ctx.run(_clear)
    return ctx
