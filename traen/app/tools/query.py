"""General data access — one read-only query over the athlete's own data (WORKLOG D206).

The core is ``traen.analytics.training_query``: its ``snapshot`` module says what the snapshot
holds and how it is kept apart per athlete, ``sqlite_run`` how a query is locked down, ``service``
what the answer and a refusal say.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from traen.db.tenancy import athlete_context
from traen.refusal import Refused

MAX_ROWS = 2_000


# Why it exists: the hard data quiz's misses were calculations over many rows (a median over
# months, paces weighted by distance, one week lined up against another), which the fixed reads
# cannot do and claude.ai's code sandbox cannot take a connector's output to do (E-A117 to
# E-A119). A per-athlete SQLite copy keeps athletes apart by construction, where SQL on Postgres
# could switch tenant with set_config (E-A122). The definition names the tables so Claude knows
# what it may ask without a first call, and points one session to activity_detail, which reads
# its notes and streams. Unpublished until the paired quiz shows it earns its definition's budget.
def query_training_data(
    sql: Annotated[
        str,
        Field(min_length=1, max_length=10_000, description="One SELECT or WITH statement in SQLite's dialect."),
    ],
    max_rows: Annotated[
        int, Field(ge=1, le=MAX_ROWS, description="Rows to return; the note says when more exist."),
    ] = 200,
) -> dict:
    """One read-only SQLite query over a snapshot of this athlete's data, answered as rows. Tables:
    days, activities, laps, swim_lengths, zones, wellness, fitness, planned_sessions, thresholds,
    peak_efforts, weekly_by_sport; data_dictionary gives each column's unit, grain and joins. Adds
    median() and stdev(). Use it to count, compare or line up many sessions or days; for one
    session read activity_detail."""
    from traen.analytics.training_query.service import query_training_data as answer
    from traen.db.session import open_session

    if not isinstance(sql, str) or not sql.strip():  # direct-call guards; the schema holds them on the wire
        raise Refused("sql is empty: send one SELECT statement")
    if not 1 <= max_rows <= MAX_ROWS:
        raise Refused(f"max_rows must be 1 to {MAX_ROWS:,}")
    with athlete_context(), open_session() as session:
        return answer(session, sql, max_rows)
