"""The one RPE module (session stimulus W2a; decision D4; the doc's P6f, V-B3, V-B4).

RPE answers two different questions in this app, and each has its own cited table:

- **Bout RPE <-> intensity** (:data:`BOUT_RPE_TABLE`): what intensity an RPE-authored
  bout means, and what RPE a bout at a given intensity is expected to cost. Coggan's
  CR10 ratings per power level (Coggan 2001, the table TrainingPeaks republishes):
  L1 < 2, L2 2-3, L3 3-4, L4 4-5, L5 6-7, L6 > 7. It is consistent with laboratory
  data, which put the second lactate threshold at about CR10 5-6.5 (Dantas 2015) and
  Borg 14-16 (Grummt 2024, n = 6 311). One departure: a rating of 6 reads L4, not L5
  (:data:`VO2MAX_ABOVE_RPE`, WORKLOG D255(b)). The table is applied to every sport through
  the W4a labels: a level's zone in Coggan's power set carries a label in
  :data:`traen.intensity_domains.DOMAIN_TABLE`, and each sport's served zone system
  places that label at its own fractions of its own anchor.
- **Session RPE <-> load** (:data:`SESSION_RPE_TABLE`): the load a whole session rated
  at a given RPE implies. Friel's RPE -> TSS per hour table (implied IF 0.45 to 1.18),
  with IF capped at 1.0 for sessions of 60 min or more, as Friel notes.

An authored range reads as one rating, its midpoint (:func:`authored_rpe`: 2-3 is 2.5,
Coggan's L2). How that rating is read is one rule (:func:`rated_bout_fraction`, through
``estimator.rpe_reading``). An all-day rating (L2 or below, RPE under 3) reads the bout
table at every length. A harder work bout of ``d`` minutes carries the load

    load(d) = max(session-table load(d), bout-table load(min(d, 20 min)), all-day load(d))

and reads the intensity that load implies. Below :data:`SESSION_RATING_MINUTES` (20) that
is the bout table (an interval rating); at 20 min it is continuous; beyond it the load
holds flat until Friel's session table catches up (about 32 min at RPE 5 on a bike), then
it is the session table (a session-like rating), never below the all-day reading
(:func:`all_day_fraction`). Friel's 60-min cap is held the same way. So a bout's load never
falls as it lengthens, its reading never jumps, and a higher rating never reads lower (the
W2a continuation 2: the first cut was a cliff, 31.7 at 19:59 and 20.0 at 20:00 for RPE 5;
the easy-end floor of 2026-11-23: an easy run read tempo at 20 min and recovery at 45).
The forecast's RPE fallback, the audit's distribution, the prescription analysis and
W2b's expected power or pace all read it. A label a declared zone set leaves out reads the
served defaults' zone for it, unless that lands in a declared zone above the label: then the
top of the highest declared zone below it, never up across the boundary (P4-05).

Both are population averages: people differ by about +/-2 points, and RPE rises with
time at a fixed intensity (Garcin 1998; Crewe 2008). So every minute resolved from an
RPE stays ``approximate`` wherever it is read, and a session RPE is never converted to
TSS as though it were a measurement (V-B3) — the manual path's use of the session
table is a stated, deliberately low estimate (:data:`MANUAL_RPE_DISCOUNT_POINTS`).

Before W2a the forecast and the audit read one unsourced table (``_RPE_TO_IF``, IF 0.70
at RPE 5, 0.92 at RPE 8) that sat below every coaching table checked from RPE 3 up,
the efficiency block kept its inverse as a copy, and the manual path read IF as
rpe / 10. All of them read this module now.

The tables are plain frozen data, so a content hash of each can be taken at import
(the prediction record, W2c). A leaf: from traen it imports only :mod:`traen.intensity_domains`
(which imports :mod:`traen.zone_defaults`) and :mod:`traen.intensity_resolver` (for the
open-bottom rule; it imports those two and nothing else), so every layer may import it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict

from traen.intensity_domains import (
    INTENSITY_LABELS,
    DomainBand,
    IntensityLabel,
    ZoneSchemaKey,
    band_at,
    domain_bands,
    zone_class,
)
from traen.intensity_resolver import open_bottom_bounds

#: The RPE scale every authored and reported RPE lives on: 1 (very easy) to 10 (maximal),
#: Foster's modified CR-10 without its 0, not Borg CR10 (E-S37). An authored bout RPE
#: outside it is refused on new writes
#: (``TARGET_RPE_OUT_OF_RANGE``, :mod:`traen.plan.validation`).
RPE_MIN = 1
RPE_MAX = 10

#: Coggan's own zone system: the bout table's levels are its zones.
COGGAN_POWER: ZoneSchemaKey = ("bike", "power")


class BoutRpeLevel(BaseModel):
    """One of Coggan's power levels with its CR10 rating, as he prints it.

    ``zone`` is the level's zone in the served bike power set (``zone_defaults``, whose
    bounds are Coggan's own; they are not restated here). ``rpe_low`` / ``rpe_high`` are
    the printed CR10 bounds: L1 reads "< 2" (no lower), L6 "> 7" (no upper).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    level: int
    name: str
    zone: str
    rpe_low: float | None
    rpe_high: float | None

    @property
    def label(self) -> IntensityLabel:
        """The level's W4a label: its zone's label in Coggan's power set."""
        return zone_class(COGGAN_POWER, self.zone).label


#: Bout RPE <-> intensity: Coggan's CR10 per power level (Coggan 2001). Level 7
#: (neuromuscular power) carries no CR10 rating ("maximal") and is not a row. The rows are
#: Coggan's as printed; how a rating reads them is :func:`bout_level`'s, which departs from
#: them at 6 (:data:`VO2MAX_ABOVE_RPE`).
BOUT_RPE_TABLE: tuple[BoutRpeLevel, ...] = (
    BoutRpeLevel(level=1, name="active recovery", zone="Z1", rpe_low=None, rpe_high=2.0),
    BoutRpeLevel(level=2, name="endurance", zone="Z2", rpe_low=2.0, rpe_high=3.0),
    BoutRpeLevel(level=3, name="tempo", zone="Z3", rpe_low=3.0, rpe_high=4.0),
    BoutRpeLevel(level=4, name="lactate threshold", zone="Z4", rpe_low=4.0, rpe_high=5.0),
    BoutRpeLevel(level=5, name="VO2max", zone="Z5", rpe_low=6.0, rpe_high=7.0),
    BoutRpeLevel(level=6, name="anaerobic capacity", zone="Z6", rpe_low=7.0, rpe_high=None),
)


#: The rating L5 (VO2max) begins above (WORKLOG D255(b), E-S247): 6 itself reads L4, lactate
#: threshold, and 6.5 (an authored 6-7) still reads L5. A departure from Coggan's printed L5 "6-7"
#: (E-S128, practitioner data): laboratory CR10 sits at 7.2 +/- 1.0 at the respiratory compensation
#: point in trained cyclists (Rodriguez-Marroyo 2013), and the second lactate threshold at Borg 15,
#: about CR10 5 (Grummt 2024, n = 6,311), so a bout rated 6 is threshold work, at 0.975 FTP, not
#: 1.125. Its planned load falls to about 0.75 of what L5 gave (0.975**2 / 1.125**2).
VO2MAX_ABOVE_RPE = 6.0


def bout_level(rpe: float | None) -> BoutRpeLevel | None:
    """The Coggan level an authored bout RPE reads as; None outside 1-10 (or no RPE).

    Coggan's printed ranges share their bounds (2-3, 3-4, 4-5) and leave 5-6 open, so
    one rule settles every rating: a rating reads the highest level it has reached
    (the level whose lower bound it meets), L5 only above :data:`VO2MAX_ABOVE_RPE` (6)
    and L6 only above 7 ("> 7"). So 3 is tempo and 4 threshold, and the 5-6 gap and 6
    itself read L4, lactate threshold, where laboratory data put the second threshold
    (CR10 5-6.5; WORKLOG D255(b), E-S247).
    """
    if rpe is None or not RPE_MIN <= rpe <= RPE_MAX:
        return None
    if rpe > 7.0:
        return BOUT_RPE_TABLE[-1]
    if rpe > VO2MAX_ABOVE_RPE:
        return BOUT_RPE_TABLE[-2]
    reached = [row for row in BOUT_RPE_TABLE if (row.rpe_low or 0.0) <= rpe and row.level < 5]
    return reached[-1]


def bout_rpe_range(label: IntensityLabel) -> tuple[float | None, float | None] | None:
    """The CR10 range a bout carrying ``label`` is expected to cost (the expected RPE):
    the union of the levels with that label. ``(None, 3.0)`` for endurance (below 3),
    ``(6.0, None)`` for vo2max (6 and up). None for sprint, which Coggan rates only as
    maximal."""
    rows = [row for row in BOUT_RPE_TABLE if row.label == label]
    if not rows:
        return None
    return rows[0].rpe_low, rows[-1].rpe_high


def zone_bands(key: ZoneSchemaKey, zone_sets: Mapping | None) -> tuple[DomainBand, ...]:
    """The served zone system; a declared set the table cannot key reads the defaults."""
    try:
        return domain_bands(key, zone_sets)
    except KeyError:  # a declared zone set naming a zone the table does not know
        return domain_bands(key)


def _representative(bands: tuple[DomainBand, ...], first: int, last: int) -> float:
    """One fraction for the zones ``bands[first..last]``: their midpoint. An open top
    reads half the width of the zone below above its lower bound; a bottom zone that
    starts at 0 reads the middle of the open-bottom rule's band
    (``intensity_resolver.open_bottom_bounds``, the one the resolver reads a planned bout's
    zone by), as wide as the zone above and ending at its upper bound (Coggan's L1,
    "< 55 %", is ridden at about 45-55 %, not at 27 %)."""
    lower, upper = bands[first].lower, bands[last].upper
    if upper is None:
        if first == 0:
            return lower
        below = bands[first - 1]
        return lower + ((below.upper or lower) - below.lower) / 2.0
    if lower <= 0.0:
        above = bands[last + 1] if last + 1 < len(bands) else None
        lower, upper = open_bottom_bounds(lower, upper, (above.lower, above.upper) if above else None)
    return (lower + upper) / 2.0


def bout_rpe_fraction(
    rpe: float | None, key: ZoneSchemaKey = COGGAN_POWER, zone_sets: Mapping | None = None
) -> float | None:
    """The intensity an RPE-authored bout is read at, as a fraction of the anchor of the
    served zone system ``key`` (the athlete's zone set where ``zone_sets`` holds one).
    None outside 1-10.

    The rating's level (:func:`bout_level`) gives a label; the sport's zones carrying
    that label give the fraction. Where two levels share a label (L1 and L2 are both
    endurance; L5 and L6 both vo2max) they split the label's zones in order; a label
    with one level reads all its zones (Friel's threshold is Z4 and Z5a; swim RPE 3 reads
    Tempo's midpoint, 0.925 of CSS, and RPE 4 Threshold's, 0.985, since D256). A label a
    declared set leaves out reads the defaults' zone for it, or, where that lands in a declared
    zone above the label, the top of the highest declared zone below it (:func:`_top_of`),
    never up across the boundary into the zone above.

    Without a sport's system (``key`` defaulted) this is Coggan's own power levels.
    """
    placed = _placed(rpe, key, zone_sets)
    if placed is None:
        return None
    bands, chunk = placed
    if not chunk:  # no zone for the label: the top of the highest zone below it
        label = bout_level(rpe).label  # type: ignore[union-attr]
        rank = INTENSITY_LABELS.index(label)
        below = [i for i, band in enumerate(bands) if INTENSITY_LABELS.index(band.label) < rank]
        if not below:
            return bands[0].lower
        return round(_top_of(bands, below[-1]), 4)
    return round(_representative(bands, chunk[0], chunk[-1]), 4)


def _top_of(bands: tuple[DomainBand, ...], index: int) -> float:
    """A fraction at the top of the zone ``bands[index]``, inside it: the midpoint of its
    upper half (a zone of 0.85-0.95 reads 0.925). Never its upper bound, which is the next
    zone's lower bound and reads as that zone (``band_at`` is half-open): a label a sport does
    not carry must never round up into the zone above, across the threshold boundary for swim
    tempo before the swim had a Tempo zone (the session stimulus W2a census; D256). An open top
    zone reads its representative."""
    band = bands[index]
    if band.upper is None:
        return _representative(bands, index, index)
    return band.lower + 0.75 * (band.upper - band.lower)


def _placed(
    rpe: float | None, key: ZoneSchemaKey, zone_sets: Mapping | None
) -> tuple[tuple[DomainBand, ...], list[int]] | None:
    """The served bands and the indices of the zones a rating's level reads (empty when the
    sport has no zone for its label); None outside 1-10. Two levels sharing a label split
    its zones in order; one level reads all of them."""
    level = bout_level(rpe)
    if level is None:
        return None
    bands = zone_bands(key, zone_sets)
    label = level.label
    siblings = [row for row in BOUT_RPE_TABLE if row.label == label]
    zones = [i for i, band in enumerate(bands) if band.label == label]
    if not zones and zone_sets:
        defaults = domain_bands(key)
        carried = _share(siblings.index(level), len(siblings), [
            i for i, band in enumerate(defaults) if band.label == label
        ])
        # A declared zone set that leaves out a label the sport carries reads the served defaults'
        # zones for it, unless that reading lands in a declared zone above the label: then the
        # caller reads the top of the highest declared zone below it, the athlete's own, never up
        # across the boundary (a declared five-zone swim set whose Threshold starts at 0.92: the
        # defaults' Tempo, 0.925, would read threshold; the phase-4 review, P4-05).
        if carried and not _above(band_at(bands, _representative(defaults, carried[0], carried[-1])), label):
            return defaults, carried
        return bands, []
    if not zones:  # no zone system carries the label (none since D256): the top of the zone below it
        return bands, []
    return bands, _share(siblings.index(level), len(siblings), zones)


def _share(i: int, n: int, zones: list[int]) -> list[int]:
    """The ``i``-th of ``n`` levels sharing a label reads its share of the label's zones, in order."""
    if not zones:
        return []
    start = (i * len(zones)) // n
    stop = max(start + 1, ((i + 1) * len(zones)) // n)
    return zones[start:stop]


def _above(band: DomainBand, label: str) -> bool:
    return INTENSITY_LABELS.index(band.label) > INTENSITY_LABELS.index(label)


#: Session RPE <-> load: Friel's RPE -> TSS per hour (Friel, "Estimating Training
#: Stress Score"). The implied IF of a row is sqrt(TSS per hour / 100): 0.45 at RPE 1,
#: 0.77 at RPE 5, 1.00 at RPE 8, 1.18 at RPE 10.
SESSION_RPE_TABLE: Mapping[int, float] = MappingProxyType({
    1: 20.0, 2: 30.0, 3: 40.0, 4: 50.0, 5: 60.0, 6: 70.0, 7: 80.0, 8: 100.0, 9: 120.0, 10: 140.0,
})

#: Friel's note on his table: a session (and a session-like bout,
#: :data:`SESSION_RATING_MINUTES`) of this many minutes or more cannot be held
#: above threshold throughout, so its implied IF is capped at :data:`SESSION_IF_CAP`.
SESSION_IF_CAP_MINUTES = 60.0
SESSION_IF_CAP = 1.0


def session_if(rpe: float, minutes: float | None = None) -> float:
    """The IF Friel's table implies for a whole session rated ``rpe`` (1-10), capped at
    1.0 when the session lasted ``minutes`` >= 60. A rating between two rows reads their
    TSS per hour linearly interpolated. KeyError outside 1-10."""
    if not RPE_MIN <= rpe <= RPE_MAX:
        raise KeyError(rpe)
    low = math.floor(rpe)
    high = min(low + 1, RPE_MAX)
    per_hour = SESSION_RPE_TABLE[low] + (rpe - low) * (SESSION_RPE_TABLE[high] - SESSION_RPE_TABLE[low])
    implied = math.sqrt(per_hour / 100.0)
    if minutes is not None and minutes >= SESSION_IF_CAP_MINUTES:
        implied = min(implied, SESSION_IF_CAP)
    return implied


#: The cut between an interval rating and a session-like one, in minutes of an RPE-rated
#: WORK bout. Below it a bout reads the bout table (:func:`bout_rpe_fraction`); from it
#: the bout-table load stops growing, and the session table (:func:`session_if`, Friel's
#: implied IF) takes over once its load catches up (:func:`rated_bout_load`). The two
#: tables answer different questions (the doc's W2 item 3, "one per question"): Coggan's
#: CR10 per level rates an effort as it is held for a bout, while a 40-90 min set rated
#: RPE 4-5 is a rating of the whole long effort, and RPE rises with time at a fixed
#: intensity (V-B4) — read on the bout table, a 90-min swim at RPE 4 sat at threshold
#: (0.985 of CSS), which nobody holds for 90 min. P6f's evidence that the old table was
#: too low was Friel's session table, never the bout table.
#:
#: Why 20 min: it matches structure-hard's threshold band (``HARD_THRESHOLD_MINUTES`` in
#: :mod:`traen.analytics.prescription.analysis`, the low end of a threshold session in the
#: retired coaching skills), so a bout long enough to make a session hard by its minutes is read
#: as a sustained effort. It is a POLICY CHOICE, not a physiological constant, and the
#: owner signs it off (the session stimulus W2a continuation, after the phase-4 census).
#: A bout's minutes are its authored time, else its distance timed at its bout-table
#: reading (``estimator.rpe_reading`` times it).
SESSION_RATING_MINUTES = 20.0


#: The level a rating reads at every duration: Coggan's L2, "all day" (E-S128). A rating of
#: this level or below (RPE under 3) reads the bout table whatever the bout's length, and
#: every rating above it reads no lower than this level does (:func:`all_day_fraction`).
ALL_DAY_LEVEL = 2


def all_day_fraction(key: ZoneSchemaKey = COGGAN_POWER, zone_sets: Mapping | None = None) -> float:
    """The intensity an all-day effort reads in the served zone system ``key``: the bout-table
    reading of Coggan's L2 (run 0.83 of threshold speed, bike 0.65 of FTP, swim 0.875 of CSS on
    the defaults since D256). The floor of the duration rule (:func:`rated_bout_load`).

    Why a floor (E-S130): Friel's session table is power-derived and whole-session, and it
    sits about one point below Coggan's at the easy end (his RPE 4 is low zone 2, E-S108).
    Read as a fraction of a run's threshold speed it put a 45-min easy run at 0.63, below the
    run's endurance zone, where executed easy running scores about 65 per hour (E-S109), and
    the same RPE 2-3 read tempo at 20 min: one rating, three classes by length (2026-11-23).
    An effort a rating calls harder than all-day is never read as easier than all-day,
    however long. The constant is a heuristic anchored on Coggan's L2 definition, not a
    fitted value."""
    return bout_rpe_fraction(float(ALL_DAY_LEVEL), key, zone_sets)  # type: ignore[return-value]


def authored_rpe(rpe_min: float | None, rpe_max: float | None) -> float | None:
    """The one rating an authored RPE target reads as: a range's midpoint, a single bound
    itself, None without either (E-S129, a heuristic).

    Coggan's rows are ranges (L2 is 2-3, L3 3-4), so an authored range means somewhere in
    it, and its midpoint reads the level whose range contains it for every row: 2-3 reads
    2.5 (L2, endurance), 3-4 reads 3.5 (L3), 4-5 reads 4.5 (L4), 6-7 reads 6.5 (L5). A
    midpoint on a shared bound reads the higher level, as :func:`bout_level` reads every
    rating: 2-4 reads 3 (L3, tempo). 5-6 reads 5.5, Coggan's gap, which reads L4, where
    laboratory data put the second threshold (CR10 5-6.5).

    Before 2026-11-23 four readers took the range's top, so an easy run authored 2-3 read 3,
    tempo (the survey's issue 1). Every reader of an authored bout RPE reads it here;
    the expected-output range (``response.expected``) reads both ends on purpose."""
    bounds = [float(r) for r in (rpe_min, rpe_max) if r is not None]
    if not bounds:
        return None
    return (min(bounds) + max(bounds)) / 2.0


def shown_rpe(rpe_min: int | None, rpe_max: int | None) -> int | None:
    """The one whole rating a work set's row shows for an authored target (the analysis's
    ``WorkSet.rpe``): the range's top, as the author wrote it. Display only: never read it as
    an intensity, which :func:`authored_rpe` gives."""
    return rpe_max if rpe_max is not None else rpe_min


def rated_bout_load(
    rpe: float | None,
    minutes: float,
    *,
    key: ZoneSchemaKey = COGGAN_POWER,
    zone_sets: Mapping | None = None,
    exponent: float = 2.0,
) -> float | None:
    """The load an RPE-rated WORK bout of ``minutes`` carries, as minutes at IF 1.0 (its
    minutes x IF**``exponent``; the forecast's TSS is this / 60 x 100). None outside 1-10.

    **An all-day rating** (level :data:`ALL_DAY_LEVEL` or below) reads the bout table at
    every length: ``minutes x bout**exponent``. Coggan's L2 is held all day, so its length
    says nothing about its intensity (E-S128).

    **A harder rating** reads the design session's construction (the W2a continuation 2,
    after the phase-4 census), floored at the all-day reading:
    ``max(session-table load(d), bout-table load(min(d, SESSION_RATING_MINUTES)),
    all-day load(d))``. The first cut was a cliff: at RPE 5 a 19:59 bout cost 31.7 and a
    20:00 one 20.0, because the bout table reads above Friel at every RPE of 3 or more. The
    max makes the load continuous at the cut, flat until the session table catches up, then
    the session table, and never below what an all-day effort of the same length carries
    (:func:`all_day_fraction`, E-S130): a 90-min swim at RPE 4 reads the Endurance zone,
    below threshold, and a 45-min run at RPE 4 reads no easier than an easy run.

    Friel's 60-min cap (:data:`SESSION_IF_CAP`) is a second cut of the same shape (at
    RPE 10 a 59:59 bout read 1.18 and a 60:00 one 1.0), so it is held the same way: the
    uncapped load at :data:`SESSION_IF_CAP_MINUTES` until the capped table catches up
    (about 84 min at RPE 10), then the cap. Together: a bout's load never falls as it
    lengthens, its reading has no jump at either cut, and at a fixed length a higher rating
    never reads lower.

    Every candidate is in TSS units (finish list D106; science pre-review R2 item 2 and its
    post-review). The two session-table terms square Friel's IF on every sport: his table
    gives TSS per hour, with no sport exponent (E-S108). The bout-table terms raise their
    zone fraction to ``exponent`` (3 for a swim, whose zone fraction is a speed ratio
    against CSS, E-S01; 2 otherwise). On a swim this is only how the RPE reads as an
    intensity: the swim's load is the flat rate (``traen/swim_load.py``).
    """
    if rpe is None or not RPE_MIN <= rpe <= RPE_MAX:
        return None
    bout = bout_rpe_fraction(rpe, key, zone_sets)
    if bout_level(rpe).level <= ALL_DAY_LEVEL:  # type: ignore[union-attr]
        return minutes * bout**exponent  # type: ignore[operator]
    uncapped = session_if(rpe)
    candidates = [
        minutes * session_if(rpe, minutes) ** 2,
        min(minutes, SESSION_IF_CAP_MINUTES) * uncapped**2,
        min(minutes, SESSION_RATING_MINUTES) * bout**exponent,  # type: ignore[operator]
        minutes * all_day_fraction(key, zone_sets) ** exponent,
    ]
    return max(candidates)


def rated_bout_fraction(
    rpe: float | None,
    *,
    minutes: float | None,
    work: bool,
    key: ZoneSchemaKey = COGGAN_POWER,
    zone_sets: Mapping | None = None,
    exponent: float = 2.0,
) -> float | None:
    """The intensity an RPE-rated bout is read at, as a fraction of its sport's anchor: the
    ONE rule every reader of a bout's RPE goes through (the forecast's RPE fallback, the
    audit's distribution, the prescription analysis, W2b's expected power or pace; all
    through ``estimator.rpe_reading``). A work bout of known length reads the intensity
    its load implies (:func:`rated_bout_load`): the bout table below
    :data:`SESSION_RATING_MINUTES`, falling continuously from it until the session table
    takes over. A non-work bout (a long warm-up rated RPE 3 is not the session's effort),
    or one whose minutes are unknown, reads the bout table in the served zone system
    ``key``. None outside 1-10 (or no RPE).

    The reading is the fraction whose load at the sport's ``exponent`` is that load: on a
    swim, the CSS fraction whose cube gives Friel's TSS, R2's ``(fraction²)^(1/3)`` (RPE 4
    for 60 min reads 0.875 of CSS: the all-day floor; Friel's 50/h alone would read 0.794).
    A swim's own load never reads it."""
    if rpe is None or not RPE_MIN <= rpe <= RPE_MAX:
        return None
    if not work or minutes is None or minutes <= 0:
        return bout_rpe_fraction(rpe, key, zone_sets)
    load = rated_bout_load(rpe, minutes, key=key, zone_sets=zone_sets, exponent=exponent)
    return (load / minutes) ** (1.0 / exponent)  # type: ignore[operator]


def expected_session_rpe(intensity: float) -> float:
    """The session RPE an intensity (IF) is expected to cost: Friel's table read the
    other way, interpolated linearly between its implied IFs and clamped to 1-10.
    The efficiency block's RPE delta reads it."""
    points = [(rpe, math.sqrt(tss / 100.0)) for rpe, tss in SESSION_RPE_TABLE.items()]
    if intensity <= points[0][1]:
        return float(points[0][0])
    if intensity >= points[-1][1]:
        return float(points[-1][0])
    for (lo_rpe, lo_if), (hi_rpe, hi_if) in zip(points, points[1:], strict=False):
        if lo_if <= intensity <= hi_if:
            return round(lo_rpe + (intensity - lo_if) / (hi_if - lo_if) * (hi_rpe - lo_rpe), 1)
    raise AssertionError("unreachable: intensity inside the clamped range")


#: The manual path's stated discount (decision D4): a self-reported session's RPE is
#: read on Friel's session table this many points lower.
#:
#: Why a discount at all — the owner's decision of 2026-07-09, recorded in
#: :mod:`traen.transformers.manual`: load estimation for a self-report deliberately
#: errs LOW, because a self-reported session carries no device evidence, and an easy
#: 60 min yoga should barely move the load curve.
#:
#: Why an offset in RPE, not a factor on the load: before W2a the path read IF as
#: rpe / 10, which scores 60 min at RPE 2, 5 and 8 as 4, 25 and 64 — about 0.13 of
#: Friel's table at the easy end and 0.64 at the hard end. A factor fitted to either
#: end breaks the other (fitted to hard sessions, an easy self-report weighs five
#: times what it did). Three points lower keeps both ends: RPE 5 and 8 read Friel's
#: RPE 2 and 5 (30 and 60 per hour), and the easy end stays near zero.
#:
#: A rating at or below the offset reads below Friel's first row; there the implied IF
#: keeps falling by the table's own first step (RPE 1 -> 2, 0.10 of IF) per point, so
#: RPE 3, 2 and 1 read about 12, 6 and 2 per hour. Friel's 60-min cap still applies,
#: and the IF is squared on every sport it scores: the table has no sport exponent (E-S108;
#: R2 item 2). A swim is not scored from an RPE (``traen/swim_load.py``).
MANUAL_RPE_DISCOUNT_POINTS = 3


def manual_session_if(rpe: int, minutes: float) -> float:
    """The IF a self-reported session rated ``rpe`` is scored at: Friel's session table
    read :data:`MANUAL_RPE_DISCOUNT_POINTS` lower, capped as :func:`session_if` caps it."""
    read_at = rpe - MANUAL_RPE_DISCOUNT_POINTS
    if read_at >= RPE_MIN:
        return session_if(read_at, minutes)
    first, second = session_if(RPE_MIN), session_if(RPE_MIN + 1)
    return max(0.0, first - (RPE_MIN - read_at) * (second - first))
