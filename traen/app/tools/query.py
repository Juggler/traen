"""General data access — one read-only query over the athlete's own data (WORKLOG D206).

The core is ``traen.analytics.training_query``: its ``snapshot`` module says what the snapshot
holds and how it is kept apart per athlete, ``sqlite_run`` how a query is locked down, ``service``
what the answer and a refusal say.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from traen.analytics.training_query.sqlite_run import MAX_ROWS
from traen.app.surface import given_up
from traen.app.tools.entry import tool_entry
from traen.refusal import Refused


# Why it exists: the hard data quiz's misses were calculations over many rows (a median over
# months, paces weighted by distance, one week lined up against another), which the fixed reads
# cannot do and claude.ai's code sandbox cannot take a connector's output to do (E-A117 to
# E-A119). A per-athlete SQLite copy keeps athletes apart by construction, where SQL on Postgres
# could switch tenant with set_config (E-A122). The definition names the tables so Claude knows
# what it may ask without a first call, and points one session to activity_detail, which reads
# its notes and streams. The paired quiz (12-02) saw Claude guess a column on its first query in
# 12 of 18 runs and call data_dictionary as a tool twice, so the definition names it a table and
# the parameter says where a column's name is found.
def query_training_data(
    sql: Annotated[
        str,
        Field(min_length=1, max_length=10_000, description=(
            "One SELECT or WITH in SQLite's dialect. Unsure of a column? Query data_dictionary for its table.")),
    ],
    max_rows: Annotated[
        int, Field(ge=1, le=MAX_ROWS, description="Rows to return; the note says when more exist."),
    ] = 200,
) -> dict:
    """One read-only SQLite query over a snapshot of this athlete's data. Tables: days, activities,
    laps, swim_lengths, zones, wellness, fitness, planned_sessions, thresholds, estimates (what AI
    agents estimated of the power or pace curve and zones), peak_efforts, shoes, strength_sets,
    strength_exercises (each lift's best and estimated one and three rep max), weekly_by_sport,
    data_dictionary (each column's unit, grain, joins). Adds median(), stdev(). Use it to count,
    compare or line up many sessions or days; for one session read activity_detail."""
    from traen.analytics.training_query.service import query_training_data as answer

    if not isinstance(sql, str) or not sql.strip():  # direct-call guards; the schema holds them on the wire
        raise Refused("sql is empty: send one SELECT statement")
    if not 1 <= max_rows <= MAX_ROWS:
        raise Refused(f"max_rows must be 1 to {MAX_ROWS:,}")
    with tool_entry() as session:
        return answer(session, sql, max_rows, given_up=given_up)
