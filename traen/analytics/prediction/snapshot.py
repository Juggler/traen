"""The one anchor snapshot a plan write reads (session stimulus W2c).

:class:`AnchorSnapshot` is what a plan write's one anchor read returns
(``zones_view.anchor_snapshot``, through ``zones_view.anchor_reader``): the usable anchors
with the provenance the selection pipeline returned for each, the zone sets in force, the
executed instrument and resting HR (W3c), the content hash of every table a prediction
applies (:mod:`traen.analytics.prediction.tables`) and the build that read it. The write
derives the minutes (W3e), the effective intensity (W1b) and the prediction record from
this one snapshot, so the three agree. It is narrow and typed on purpose (the design
session's condition (a) on W3e): it carries anchor values and zone bands, never a
commitment.

A leaf: ``zones_view`` builds it, so it imports nothing that reaches back there.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.forecast.models import EXECUTED_INSTRUMENT_KEY, ExecutedInstrument
from traen.analytics.response.own_hr import OwnHr
from traen.timezone import athlete_today

_CFG = ConfigDict(extra="forbid", frozen=True)

#: ``(profile, zone_sets)`` in the form the estimator, the analysis and the expected response read
#: (:meth:`AnchorSnapshot.resolver`).
ResolverInputs = tuple[dict[str, Any], dict[tuple[str, str], list[dict[str, Any]]]]


class AnchorProvenance(BaseModel):
    """One usable anchor, with the provenance the selection pipeline returned for it."""

    model_config = _CFG
    value: float
    #: The selected candidate's source type (``protocol_test``, ``manual_entry`` ...).
    source: str | None = None
    #: The selected candidate's own date.
    date: dt.date | None = None
    #: The pipeline's confidence in it (``high``, ``moderate`` ...).
    confidence: str | None = None


class AnchorSnapshot(BaseModel):
    """One anchor read: what a plan write derives its minutes, its effective intensity and
    its prediction records from."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    #: The athlete's day the read is as of.
    read_on: dt.date
    #: The usable (targeting-pass) anchors by resolver field, each with its provenance.
    anchors: dict[str, AnchorProvenance] = Field(default_factory=dict)
    #: The zone sets in force, in resolver form: ``(sport, metric)`` -> zones.
    zone_sets: dict[tuple[str, str], list[dict[str, Any]]] = Field(default_factory=dict)
    #: What the executed side would score a run or a ride with, and the resting HR (W3c).
    instrument: ExecutedInstrument = Field(default_factory=lambda: ExecutedInstrument(run="hr", bike="hr"))
    #: The athlete's own heart-rate line (WORKLOG D307), for a prediction alone; None when there is
    #: none to use, and on every read but a plan write's (``zones_view.anchor_reader``).
    own_hr: OwnHr | None = None
    #: Table name -> content hash, as this process applies them.
    tables: dict[str, str] = Field(default_factory=dict)
    #: The commit of the build that read it, handed in by the adapter that built the
    #: reader (``traen.build_info.build_commit``); a record issued from it names it.
    build: str | None = None
    #: The set a session dated ``read_on`` itself is derived and forecast on, read at that day's
    #: scoring horizon; None when the read skipped it (``zones_view.anchor_snapshot``'s
    #: ``same_day``). :meth:`for_day` chooses.
    same_day: AnchorSnapshot | None = None

    def for_day(self, day: dt.date | None) -> AnchorSnapshot:
        """The snapshot a session dated ``day`` is derived and forecast on, each part at that
        session's own scoring horizon (E-S185): :attr:`same_day` for a session on the read day
        when there is one, else this one. A session dated before the read day reads this one,
        the threshold now: a write lets such a session through only unchanged
        (``traen.coach.past_guard``), so nothing is derived for it, and a reader projects
        nothing before today. ``None`` (no day) reads this one."""
        if self.same_day is not None and day == self.read_on:
            return self.same_day
        return self

    def by_day(self) -> DayInputs:
        """Its two sets in resolver form, for a reader that costs many days at once."""
        later = self.resolver()
        return DayInputs(self.read_on, later, later if self.same_day is None else self.same_day.resolver())

    @classmethod
    def from_values(
        cls,
        profile: dict[str, Any],
        zone_sets: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
        *,
        read_on: dt.date | None = None,
        build: str | None = None,
    ) -> AnchorSnapshot:
        """A snapshot built from anchor values alone, with no provenance: a hand-built
        read (a test double). The production read is ``zones_view.anchor_snapshot``."""
        from traen.analytics.prediction.tables import TABLE_HASHES

        return cls(
            read_on=read_on or athlete_today(),
            anchors={k: AnchorProvenance(value=float(v)) for k, v in profile.items()
                     if k != EXECUTED_INSTRUMENT_KEY and v is not None},
            zone_sets=dict(zone_sets or {}),
            instrument=ExecutedInstrument.of(profile),
            tables=dict(TABLE_HASHES),
            build=build,
        )

    def resolver(self) -> ResolverInputs:
        """``(profile, zone_sets)`` in the form the estimator, the analysis and the expected
        response read: anchor values with the instrument under its key."""
        profile: dict[str, Any] = {key: anchor.value for key, anchor in self.anchors.items()}
        profile[EXECUTED_INSTRUMENT_KEY] = self.instrument
        return profile, {key: [dict(z) for z in zones] for key, zones in self.zone_sets.items()}


class DayInputs(NamedTuple):
    """A multi-day reader's resolver inputs (``zones_view.day_inputs``): what a session is
    costed on by its date, as :meth:`AnchorSnapshot.for_day` chooses for a write."""

    #: The athlete's day the read is as of.
    read_on: dt.date
    #: Every other day's: the threshold now.
    later: ResolverInputs
    #: The read day's own, at its scoring horizon (``later`` itself when the read skipped it).
    same_day: ResolverInputs

    def on(self, day: dt.date | None) -> ResolverInputs:
        """The inputs a session dated ``day`` is costed on."""
        return self.same_day if day == self.read_on else self.later


AnchorSnapshot.model_rebuild()
