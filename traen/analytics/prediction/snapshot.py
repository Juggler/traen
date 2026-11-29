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
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from traen.analytics.forecast.models import EXECUTED_INSTRUMENT_KEY, ExecutedInstrument
from traen.timezone import athlete_today

_CFG = ConfigDict(extra="forbid", frozen=True)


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
    #: Table name -> content hash, as this process applies them.
    tables: dict[str, str] = Field(default_factory=dict)
    #: The commit of the build that read it, handed in by the adapter that built the
    #: reader (``traen.build_info.build_commit``); a record issued from it names it.
    build: str | None = None
    #: The set a session dated ``read_on`` itself is derived and forecast on, when that day's
    #: own activities move it; None when no activity started that day, the two being the same.
    #: :meth:`for_day` chooses (``zones_view.anchor_snapshot``).
    same_day: AnchorSnapshot | None = None

    def for_day(self, day: dt.date | None) -> AnchorSnapshot:
        """The snapshot a session dated ``day`` is derived and forecast on, each part at that
        session's own scoring horizon (E-S185): :attr:`same_day` for a session on the read day
        (or before it) when there is one, else this one. ``None`` (no day) reads this one."""
        if self.same_day is not None and day is not None and day <= self.read_on:
            return self.same_day
        return self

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

    def resolver(self) -> tuple[dict[str, Any], dict[tuple[str, str], list[dict[str, Any]]]]:
        """``(profile, zone_sets)`` in the form the estimator, the analysis and the expected
        response read: anchor values with the instrument under its key."""
        profile: dict[str, Any] = {key: anchor.value for key, anchor in self.anchors.items()}
        profile[EXECUTED_INSTRUMENT_KEY] = self.instrument
        return profile, {key: [dict(z) for z in zones] for key, zones in self.zone_sets.items()}


AnchorSnapshot.model_rebuild()
