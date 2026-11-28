"""The athlete's calendar zone — one athlete-owned write (audit §2.14).

The docstring is the contract: `toolspec.description_for` publishes it verbatim
to every agent, so what the tool governs and what it
refuses is said where the agent reads it.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from traen.db.tenancy import athlete_context


# What the zone governs, beyond the description: every day-keyed read converts the UTC
# start instant on this calendar — the day an activity falls on, daily load and the ISO
# week, plan matching, the duplicate guard and device supersession of a logged activity,
# the sync windows, and "today" for every athlete-local window. Links the sync wrote
# before a change (`planned_session_id`, supersession — keyed at transform time) re-key
# only through `traen db retransform`. Unset is the deployment's pinned process zone
# (Europe/Copenhagen), what every athlete had before the setting existed. An invalid name
# is refused with nothing written.
def set_athlete_timezone(
    timezone: Annotated[
        str,
        Field(description="IANA zone, e.g. 'Europe/Copenhagen' or 'America/New_York'; never a UTC offset."),
    ],
) -> dict:
    """Set the time zone the athlete's calendar runs on: the day an activity falls on,
    daily load, ISO weeks, plan matching and "today". Use it only when the athlete says
    where they live or train. Reads apply it at once; activity-to-plan links made at sync
    keep the old zone until the operator runs `traen db retransform`. Returns the stored
    and the effective zone."""
    from traen.coach.athlete import set_athlete_timezone as _set
    from traen.db.session import open_session

    with athlete_context(), open_session() as session:
        return _set(session, timezone).model_dump(mode="json")
