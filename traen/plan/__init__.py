"""traen.plan — plan schemas, loaders, checks and the plan store's reads.

Postgres holds the canonical plan store; YAML remains
the interchange format for a session a write takes (``put_sessions``) and for test
fixtures. The store's reads sit here, below the analytics that read them; its writes are
``traen.coach`` (``layer-order``).

Public surface:
  traen.plan.schema     — WeekFile, PlannedSession (Pydantic models)
  traen.plan.loader     — load_week_file(), load_all_weeks(), load_weeks(), in the caller's session:
                          plan-store rows → models
  traen.plan.file_io    — the YAML boundary: text → objects, with agent-readable errors
  traen.plan.prescriptions — per-sport session models (BikeSession, RunSession, …)
  traen.plan.session_read, items_read, commitment_read — the sessions', items' and
                          standing commitments' reads; revision (the tokens), drift,
                          session_change and overlay (the plan as a draft leaves it)
"""
