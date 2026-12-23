"""The athlete's own heart-rate range on a planned zone 2 ride, from the line the hourly sync fits (WORKLOG D307).

:mod:`.personal` is the line, :mod:`.backtest` how it was judged against the table, ``traen.sync.own_hr`` the job that
fits and stores it. A plan write reads the stored one with its anchors (``zones_view.anchor_reader``) and records the
range on the revision it cuts (:mod:`traen.analytics.prediction`), so a refit moves no range already recorded.

**Where a range is given**, and nowhere else: what the backtest read, on 31 indoor stretches of 22 rides, 26 held.

- A steady ride in :data:`ZONE`, its range **for riding indoors**: outdoors was nine stretches of four rides, too few
  to say, so a ride outdoors is not compared with it (:func:`why_not_compared`).
- The bout known by its zone alone, at its planned place in the session: the zone's outputs pooled, as it was scored.
  A bout written at a percent of FTP is read by its zone too, between the percents of :data:`WRITTEN`: the rides
  written so kept within a point or two of them and the range held 21 of 23, but near an edge of the zone it would
  miss about one in three.
- No longer than :data:`LONGEST_BOUT_S`, over by :data:`LATEST_END_S` of the session and planned no more than
  :data:`FURTHEST_AHEAD_DAYS` ahead: beyond these nothing was tested. A sync that stopped fitting falls silent so too.
  From minute 60 on it held seven of eight.
- Not after a bout above the zone: three stretches, too few to say.
- On a usable FTP and LTHR, as every expected heart rate.
- For an athlete whose own rides it has held: :func:`replayed` forecasts each of the last months' indoor rides from
  the ones before it, and :func:`read_own_hr` returns a line only when that share passes ``expected.coverage_passes``.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.response import personal
from traen.analytics.response.expected import SCORED_FROM_SECONDS, coverage_passes
from traen.analytics.response.models import ExpectedHr
from traen.intensity_domains import DomainBand, band_at
from traen.rpe import zone_bands

logger = structlog.get_logger(__name__)

SPORT, ZONE = "bike", "Z2"
#: The longest bout and the latest end the backtest read in the zone indoors, to the nearest five minutes.
LONGEST_BOUT_S = 105 * 60.0
LATEST_END_S = 115 * 60.0
#: How far past those a ride done as planned may run.
RIDDEN_SLACK_S = 120.0
#: The shares of FTP the backtest's rides in the zone were written at, lowest and highest.
WRITTEN = (0.59, 0.66)
#: The furthest ahead of its newest day the line was tested.
FURTHEST_AHEAD_DAYS = 14


def within_reach(fitted_for: dt.date, day: dt.date) -> bool:
    """Whether a line for ``fitted_for`` was tested as far ahead as a session on ``day``. Asked again of a recorded
    range wherever it is read, since a moved session keeps its record (``prediction.record.PREDICTION_INPUTS``)."""
    return (day - fitted_for).days <= FURTHEST_AHEAD_DAYS


def why_not_compared(
    seconds: float, end_s: float, *, indoor: bool, wrist: bool, flagged: bool, faulty: bool
) -> str | None:
    """Why a ridden bout is not compared with the range: the line is fitted to no such ride, or was not tested on one.
    None when it can be. ``seconds`` and ``end_s``, its length and where it ended, count recorded time alone: a pause
    is not riding (``steady.Stretch.active_minutes``)."""
    if not indoor:
        return "the expected range is for riding indoors"
    if wrist:
        return "heart rate from the wrist sensor"
    if flagged:
        return "the recording is flagged"
    if faulty:
        return "a heart-rate fault in the recording"
    if seconds > LONGEST_BOUT_S + RIDDEN_SLACK_S or end_s > LATEST_END_S + RIDDEN_SLACK_S:
        return "ridden longer than the expected range was tested on"
    return None


class OwnHr(BaseModel):
    """One athlete's stored line, and how it has held on their own indoor rides in the zone."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    #: The day the line is for: every stretch before it counts.
    fitted_for: dt.date
    line: personal.PersonalHr
    #: The stretches it was replayed on, from how many rides, and how many its range held.
    judged: int
    judged_rides: int
    held: int

    @property
    def passes(self) -> bool:
        return coverage_passes(self.held / self.judged if self.judged else None, self.judged, self.judged_rides)

    def expected(
        self, band: DomainBand, seconds: float, written: float | None, *, start_s: float, after_harder: bool,
        day: dt.date, ftp: float, lthr: float,
    ) -> ExpectedHr | None:
        """The range of a ride's steady bout of ``seconds`` in ``band``, ``start_s`` into a session on ``day``; None
        where none is given (the module docstring). ``written`` is the share of FTP it is written at, None when it
        names the whole zone; ``after_harder`` whether a bout above the low domain came before it in the session."""
        ahead = max(0, (day - self.fitted_for).days)
        if (
            band.name != ZONE or band.upper is None or not within_reach(self.fitted_for, day)
            or seconds > LONGEST_BOUT_S or start_s + seconds > LATEST_END_S or after_harder
            or (written is not None and not WRITTEN[0] <= round(written, 4) <= WRITTEN[1])
        ):
            return None
        middle = (seconds + SCORED_FROM_SECONDS) / 2
        effort = personal.Effort(output=0.0, session_minutes=(start_s + middle) / 60, bout_minutes=middle / 60,
                                 mid=band.domain != "low", indoor=True)
        low, high = _zone_range(self.line.ahead(ahead), effort, band, ftp)
        return ExpectedHr(zone=band.name, low_bpm=low, high_bpm=high, drift_high_bpm=high, lthr_bpm=float(lthr),
                          basis="own_rides_indoors", seconds=float(seconds))


def _zone_range(line: personal.PersonalHr, effort: personal.Effort, band: DomainBand, output: float) -> tuple[int, int]:
    low, high = personal.pooled(personal.across_zone(line, effort, band.lower * output, band.upper * output))
    return round(low), round(high)


def band_of(sport: str, output: float, threshold: float, zone_sets: Mapping | None = None) -> DomainBand:
    return band_at(zone_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], zone_sets), output / threshold)


def placed(
    sport: str, observed: personal.Observed, anchors: personal.Anchors, zone_sets: Mapping | None = None
) -> personal.Observed | None:
    """The stretch under ``anchors``, its effort told whether it sits in the mid domain, which its drift goes by; None
    above threshold, where no line holds."""
    output = observed.effort.output
    if output > anchors.output:
        return None
    mid = band_of(sport, output, anchors.output, zone_sets).domain != "low"
    return replace(observed, effort=replace(observed.effort, mid=mid))


def fit_own_hr(
    rides: Sequence[personal.Observed], day: dt.date, anchors: personal.Anchors, active_days: Collection[dt.date],
    *, replay_from: dt.date, zone_sets: Mapping | None = None,
) -> OwnHr | None:
    """The line for ``day`` from the steady stretches of ``rides``, with its replay from ``replay_from`` on; None where
    :func:`personal.fit` gives none."""
    under = [o for ride in rides if (o := placed(SPORT, ride, anchors, zone_sets))]
    line = personal.fit(under, day, anchors, active_days)
    if line is None:
        return None
    judged = replayed(under, anchors, active_days, first=replay_from, last=day, zone_sets=zone_sets)
    return OwnHr(fitted_for=day, line=line, judged=len(judged), judged_rides=len({ride for ride, _ in judged}),
                 held=sum(held for _, held in judged))


def replayed(
    rides: Sequence[personal.Observed], anchors: personal.Anchors, active_days: Collection[dt.date], *,
    first: dt.date, last: dt.date, zone_sets: Mapping | None = None,
) -> list[tuple[str, bool]]:
    """Each indoor stretch in the zone from ``first`` to before ``last``, forecast from the days before its own: its
    ride, and whether the range held it. Forward in time but for the thresholds, which are today's throughout: the
    question is whether the line as it is drawn now fits the athlete (the backtest read each day's own)."""
    out = []
    due = [o for o in rides if first <= o.day < last and o.effort.indoor
           and band_of(SPORT, o.effort.output, anchors.output, zone_sets).name == ZONE]
    for day in sorted({o.day for o in due}):
        line = personal.fit(rides, day, anchors, active_days)
        for o in (o for o in due if o.day == day and line is not None):
            band = band_of(SPORT, o.effort.output, anchors.output, zone_sets)
            low, high = _zone_range(line, o.effort, band, anchors.output)
            out.append((o.session, low <= o.hr <= high))
    return out


def read_own_hr(session: Session) -> OwnHr | None:
    """The athlete's stored line when it has held on their own rides (:attr:`OwnHr.passes`), else None. A row an
    older build stored in another shape reads as none until the next sync writes it again."""
    from traen.db.own_hr_models import OwnHrLine

    fitted = session.execute(select(OwnHrLine.fitted)).scalar_one_or_none()
    if fitted is None:
        return None
    try:
        own = OwnHr.model_validate(fitted)
    except ValidationError:
        logger.warning("own_hr.unreadable")
        return None
    return own if own.passes else None
