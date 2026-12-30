"""The athlete's own settings — the calendar zone (audit §2.14) and the recorded sex
(the MCP pivot's D2).

``athletes.timezone`` is an athlete FACT (where they live and train), never a
coaching judgment: the write verbs here are reached from the CLI
(`traen athlete set-timezone`) and the `set_athlete_timezone` tool. Both validate
through the one leaf (``traen.timezone.zone_from_name``) so a name that resolves on a developer box
but not on the deployed image can never be stored.

``athletes.sex`` is the one input of the HR load's weighting (Banister's TRIMP,
published for women and for men) and a word on the dashboard Profile, nothing else:
the harness's ``life-stage-boundary`` guard holds this module, the field's one
writer, to storing and printing it. The operator sets it at onboarding with
`traen athlete set-sex`; no tool writes it.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from traen.db.context import current_athlete_id
from traen.db.identity import Athlete
from traen.timezone import athlete_zone, local_zone, set_scope_zone, zone_from_name, zone_label


class AthleteTimezone(BaseModel):
    """What the athlete's calendar runs on — stored, and effective right now."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    athlete_id: str
    timezone: str | None = Field(description="The stored IANA name; None when nothing is stored.")
    effective_zone: str = Field(
        description="The zone every day-keyed read converts through in this scope right now."
    )
    source: Literal["athlete", "process"] = Field(
        description="'athlete' when the stored zone is in force, 'process' for the deployment's pinned TZ."
    )
    note: str


def _describe(athlete: Athlete) -> AthleteTimezone:
    """What this athlete's calendar is, not what this process happens to read.

    ``effective_zone`` is the STORED zone whenever there is one: that is the
    calendar every scoped surface converts on (the app, an ``--athlete`` command), and
    the answer must not depend on whether the caller
    that asked was inside a tenancy scope. The CLI's implicit default tenant
    enters none — reporting the process zone there would have said "UTC" one line
    after storing "Europe/Copenhagen", and making it say otherwise was what the
    leaking ``set_scope_zone`` used to buy.
    """
    stored = athlete.timezone
    zone = athlete_zone()
    if stored:
        try:
            zone = zone_from_name(stored)
        except ValueError:  # stored past the validator, e.g. by hand
            pass
    source: Literal["athlete", "process"] = "athlete" if stored else "process"
    if stored:
        note = (
            f"activity days, load days, ISO weeks, plan matching and sync windows run on "
            f"{stored}. Reads convert on the fly; links the sync wrote before this setting "
            f"(planned_session_id, supersession) re-key only through `traen db retransform`."
        )
    else:
        note = (
            f"no timezone stored: the athlete's calendar is the process zone "
            f"({zone_label(local_zone())}, pinned by the deployment)."
        )
    return AthleteTimezone(
        athlete_id=str(athlete.id),
        timezone=stored,
        effective_zone=zone_label(zone),
        source=source,
        note=note,
    )


def _current(session: Session) -> Athlete:
    athlete = session.get(Athlete, current_athlete_id())
    if athlete is None:
        raise LookupError("the current athlete is not provisioned")
    return athlete


def read_athlete_timezone(session: Session) -> AthleteTimezone:
    """The stored zone and the zone in force for the current athlete."""
    return _describe(_current(session))


def set_athlete_timezone(session: Session, name: str) -> AthleteTimezone:
    """Store ``name`` (an IANA zone) as the current athlete's calendar zone.

    Validated before the write; ``ValueError`` names what was wrong. The SAME
    scope reads the new calendar at once (``set_scope_zone``) — a caller that
    sets it and then reads the week does not have to re-enter ``use_athlete``.
    Does not commit — the caller's session context does.
    """
    zone = zone_from_name(name)
    athlete = _current(session)
    athlete.timezone = zone.key
    session.flush()
    set_scope_zone(zone)
    return _describe(athlete)


class RecordedSex(StrEnum):
    """What `traen athlete set-sex` records: the two weightings Banister's TRIMP is
    published with. Spelled as the season plan's profile spelled them, so a value the
    migration copied and one set here read alike."""

    FEMALE = "Female"
    MALE = "Male"


class AthleteSex(BaseModel):
    """The sex stored for the athlete, and what it is used for."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    athlete_id: str
    sex: str | None = Field(description="The stored value, as recorded; None when nothing is.")
    note: str


#: What the stored value does, said the same way whatever it is.
_SEX_NOTE = (
    "used for one thing besides the dashboard Profile: the HR load's weighting (Banister's "
    "TRIMP, women's or men's) on a sport with an observed HRmax above LTHR; nothing recorded "
    "takes the men's. Sync, forecasts and predictions read it at once; activities transformed "
    "before a change keep their stored load until `traen db retransform`."
)


def _sex_view(athlete: Athlete) -> AthleteSex:
    return AthleteSex(athlete_id=str(athlete.id), sex=athlete.sex, note=_SEX_NOTE)


def read_athlete_sex(session: Session) -> AthleteSex:
    """The sex stored for the current athlete (``athletes.sex``)."""
    return _sex_view(_current(session))


def set_athlete_sex(session: Session, sex: RecordedSex | str) -> AthleteSex:
    """Store ``sex`` as the current athlete's recorded sex — the field's one writer.

    ``RecordedSex`` validates it first (``ValueError`` names an unknown value), so only
    the two published weightings are ever written here. Does not commit — the caller's
    session context does.
    """
    recorded = RecordedSex(sex)
    athlete = _current(session)
    athlete.sex = recorded.value
    session.flush()
    return _sex_view(athlete)
