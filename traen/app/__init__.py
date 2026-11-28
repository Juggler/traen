"""The traen app — the FastAPI host over the core (step 3).

Adapters only: this package wires the authenticated identity to an ``athlete_id``,
serves the dashboard's REST ``/api``, and holds the reads and write-verbs the athlete's
own Claude calls as tools over ``/mcp`` (``traen.app.tools``). The analytics and the
write gates live in the core (analytics/plan/coach), not here.
"""
