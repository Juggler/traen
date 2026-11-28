"""The observed environment of one effort — a BOUNDARY schema (gap 13).

Lives here rather than in ``traen/analytics/environment/`` because it is
published on the dashboard's activity-detail payload, and ``traen/schemas`` sits
BELOW ``traen/analytics`` in the dependency direction the harness enforces: the
analytics layer imports schemas, never the reverse. Typing the response field as
``dict[str, Any]`` instead — which is what the first cut did — publishes a
generated schema that accepts arbitrary properties and advertises none of the
state contract. That is the repo's Pydantic invariant, and gap 19's review found
the same defect one boundary over (``list[dict]`` on an MCP tool).

Nothing here is a physiological claim. ``strain`` is reserved (gap 2: a
physiological response is not identifiable from dry-bulb temperature and
humidity), and so are ``response`` (gap 3), ``significant`` (gap 6),
``cause``/``because`` (gap 19), ``readiness`` (gap 1) and ``prediction``
(gap 2). Gap 13 adds two: **``adjusted`` and ``corrected``**. Nothing here
corrects a number for the weather, and a field called ``adjusted_pace`` would be
this whole gap's failure in one identifier.
"""

from __future__ import annotations

import enum

from pydantic import BaseModel, ConfigDict, Field


class ConditionsState(str, enum.Enum):
    """Why an effort does or does not carry an observed environment.

    A single null cannot distinguish 555 Zwift rides — where there was no
    outdoor environment to observe — from a run whose watch lost its GPS fix,
    where there was one and it was missed. Any coverage figure over the union of
    those is meaningless, and gap 3's determinant rows are built on coverage
    figures. This is gap 1's "UNKNOWN is a value, never a zero" and gap 20's
    ``unresolved_duration()``, one channel over.

    ``NOT_OUTDOOR`` says *there was no outdoor environment*, never *there was no
    environment*. A gym at 28 C and a pool at 27 C are real environments this
    system cannot observe from any source, and a pool swim is governed by water
    temperature, which is recorded on **zero** rows anywhere in this archive.
    """

    #: Located, outdoor by type, and the provider returned a record.
    OBSERVED = "observed"
    #: Indoor, virtual, or pool: an outdoor weather lookup is not a fact about
    #: this session, whatever the provider would return for its coordinates.
    NOT_OUTDOOR = "not_outdoor"
    #: Outdoor by type, but with no position, so no lookup was possible.
    UNLOCATED = "unlocated"
    #: Located and looked up; the provider returned an empty record.
    NOT_RETURNED = "not_returned"
    #: A manual self-report. No device, no position, no lookup ever attempted —
    #: distinct from a device row whose lookup came back empty.
    NO_LOOKUP = "no_lookup"


#: The trainer rides and indoor runs, one table for every reader: the transform's
#: ``conditions`` and the environment reader take them through ``NOT_OUTDOOR_TYPE_KEYS``,
#: and the overview reads them as its indoor ride and treadmill lists. Until BH-39 the
#: overview kept three keys of its own, leaving out ``indoor_running`` and
#: ``virtual_cycling``, and nothing held ``virtual_run``, the Zwift-run key Garmin sends.
#:
#: Rides on a trainer: no wind and no terrain.
INDOOR_RIDE_TYPE_KEYS: frozenset[str] = frozenset({"virtual_ride", "virtual_cycling", "indoor_cycling"})
#: Runs indoors, whose speed the watch or a foot pod estimates rather than GPS measures.
#: ``virtual_running`` is the display-name spelling the map once held for ``virtual_run``.
INDOOR_RUN_TYPE_KEYS: frozenset[str] = frozenset(
    {"treadmill_running", "indoor_running", "virtual_run", "virtual_running"}
)


#: Activity types for which an outdoor weather lookup is NOT a fact about the
#: session, whatever the provider would return for its coordinates.
#:
#: This is an EXPLICIT set and everything else is outdoor-by-type — the
#: complement, not an allow-list. A Garmin type key
#: nobody has seen therefore reads as outdoor, and its missing weather counts
#: AGAINST coverage instead of being silently dropped from the denominator.
#: Under-claiming coverage is the safe direction; over-claiming it would make
#: coverage improve without anything being observed.
#:
#: The TYPE decides before the PAYLOAD does, deliberately. The alternative —
#: "a real record means it was outdoors" — would attribute a garden's weather to
#: a basement trainer the moment the provider starts answering for indoor rows.
#: The cost of the stricter rule is measured and is **two rows in 2 844**: one
#: ``indoor_cycling`` at 25.0 C and one ``indoor_running`` at 17.2 C, both more
#: plausibly mislabelled outdoor sessions than indoor ones with real weather.
#:
#: ``swimming`` is Garmin's generic swim key and is here on evidence: all 361 of
#: them lack a position fix, a separate ``open_water_swimming`` key exists and is
#: NOT in this set, and a pool swim is governed by water temperature — which is
#: recorded on **zero** rows from any source in this system.
#:
#: Lives beside ``ConditionsState`` rather than in ``analytics/environment/``
#: (its original home; ``resolve.py`` still re-exports it) because the sync
#: transform writes ``activity_results.conditions`` from it, and
#: ``traen/transformers`` sits below ``traen/analytics`` in the dependency
#: direction — the stored column and every reader must decide from ONE set, and
#: the one place both can import is here.
#:
#: Its trainer rides and indoor runs are ``INDOOR_RIDE_TYPE_KEYS`` and
#: ``INDOOR_RUN_TYPE_KEYS``, which the overview reads as its indoor lists too.
NOT_OUTDOOR_TYPE_KEYS: frozenset[str] = INDOOR_RIDE_TYPE_KEYS | INDOOR_RUN_TYPE_KEYS | frozenset(
    {
        # other trainers
        "indoor_rowing",
        "elliptical",
        "stair_climbing",
        "indoor_cardio",
        "fitness_equipment",
        "indoor_climbing",
        # pool
        "swimming",
        "lap_swimming",
        # gym / studio
        "strength_training",
        "yoga",
        "pilates",
        "breathwork",
        "meditation",
    }
)


class ObservedConditions(BaseModel):
    """The provider's own values for one effort, plus why they are or are not there.

    Values are carried VERBATIM, in the units ``transformers/garmin.py::
    _convert_weather`` already converted them to, and are not re-derived here.
    No band and no index is stored: a derived quantity written into a row
    freezes a code vintage into that row, which is gaps 3 and 4's reason for
    storing nothing computed.

    Two of the provider's nine fields are deliberately dropped:
    ``wind_direction`` and ``wind_direction_deg``. A compass bearing is a fact
    about the wind, not about the athlete — without a route heading it cannot
    say whether the wind was a headwind, and this system has no route model, so
    carrying it would invite exactly that inference. ``wind_speed_ms`` and
    ``wind_gust_ms`` survive because a speed is directionless.

    ``apparent_temp_c`` is kept but is NOT a heat index and must not be used as
    one: measured over this archive it equals ``temp_c`` on 1 044 of 1 387 rows,
    its greatest excess over dry-bulb is +1.1 C, and its minimum is -6.2 C. It
    is a wind-chill adjustment.
    """

    model_config = ConfigDict(extra="forbid")

    state: ConditionsState
    temp_c: float | None = None
    apparent_temp_c: float | None = Field(
        None, description="Provider 'feels like'. A wind-chill adjustment, NOT a heat index."
    )
    dew_point_c: float | None = None
    humidity_pct: float | None = None
    wind_speed_ms: float | None = None
    wind_gust_ms: float | None = None
    description: str | None = None

    @property
    def observed(self) -> bool:
        return self.state is ConditionsState.OBSERVED

    @property
    def outdoor_expected(self) -> bool:
        """Was an outdoor environment there to be observed at all?

        The denominator of every coverage figure this gap publishes. A manual
        self-report is excluded for the same reason an indoor session is: no
        lookup was ever possible, so counting it as a miss reports a hole where
        nothing could have been observed (gap 9's fuelling-eligible rule).
        """
        return self.state not in (
            ConditionsState.NOT_OUTDOOR,
            ConditionsState.NO_LOOKUP,
        )
