"""The athlete's own heart rate at an output: an estimate with a range, moved by their recent steady stretches.

One line per sport, ``HR = level + slope * (output - centre) + drift``, linear up to about the second threshold
(E-S262). The level and the drift are fitted to the athlete; the slope is not:

- **slope**: :func:`slope_k`'s, from the resting heart rate + 26 at no output to the LTHR at threshold (E-S219;
  on a ride the 26 is a heuristic carried over, E-S263). A slope fitted as well
  (:attr:`Settings.slope_spread` above 0) was not measurably better (:mod:`.backtest`).
- **level**: starts at that line's heart rate, +/- :attr:`Settings.level_sd`, and moves toward what the stretches show
  in proportion to how many there are. It walks from day to day (:attr:`Settings.level_walk`), so recent sessions
  count more and the range widens with days since the last one (E-S267).
- **drift**: a straight line in time from 0.1 bpm a minute, on the session's minutes below the mid domain and on the
  bout's own in it. The sources read it as front-loaded (E-S265); drawn that way, at their 4 to 8 bpm per e-fold, it
  predicted worse on rides (:mod:`.backtest`), which says this drift is smaller, not that it is straight.

The spread around the line is estimated with it, from :data:`RESIDUAL_SD` counted as :data:`RESIDUAL_DOF` sessions
(E-S264), so a range is a Student-t's, never narrower than :data:`FLOOR_SD` allows. A session's stretches share its
day, so ``n`` of them count as ``n / (1 + (n - 1) * rho)``. No range before :data:`MIN_SESSIONS` sessions since the
last gap of :data:`BREAK_DAYS` days between sessions of any kind (E-S219: 14 days off moved it 11 bpm; the gap is one
day shorter, on the safe side).

An estimate beside a prescription: never a target, a threshold, a zone or a statement about readiness. How it was
judged, and where it did not beat the table: :mod:`.backtest`.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from statistics import NormalDist

#: bpm added to the resting heart rate for the heart rate standing, where the slope starts: Vesterinen 2014's, as
#: Nuuttila 2021 gives it (E-S219).
STANDING_ABOVE_RESTING = 26
#: The minutes the line is read at, where the drift terms are zero: about where an LTHR test reads its heart rate.
SESSION_REFERENCE_MIN = 30.0
BOUT_REFERENCE_MIN = 20.0
#: Drift in bpm over one reference length, and its spread: 0.1 bpm a minute, the table's own 2 % per 30 minutes, a
#: little over E-S225's 7.5 bpm from minute 20 to 120. On the session's minutes below the mid domain, on the bout's in
#: it, and what indoors adds.
DRIFT_SESSION = (3.0, 2.0)
DRIFT_BOUT = (2.0, 2.0)
DRIFT_INDOOR = (0.0, 2.0)
#: Drift is read from this minute on, and as at this one beyond it (no source past two hours at a fixed output).
DRIFT_MINUTES = (5.0, 120.0)
#: The spread around the line before any stretch, bpm, and how many sessions it counts as (heuristic; E-S264).
RESIDUAL_SD = 5.0
RESIDUAL_DOF = 5.0
#: The least spread a forecast is given: the laboratory's day-to-day variation at a fixed output (E-S264).
FLOOR_SD = 3.0
#: The centre of the line, as a share of the threshold output.
CENTRE = 0.80
#: Days from one run, ride or swim to the next after which the earlier stretches no longer count.
BREAK_DAYS = 14
MIN_SESSIONS = 3
#: The share of outcomes the range is meant to hold: about one steady bout in five falls outside with nothing wrong.
RANGE_SHARE = 0.80


def slope_k(lthr: float, resting_hr: float, threshold_output: float) -> float:
    """bpm per m/s or watt: from the heart rate standing (``resting_hr`` + :data:`STANDING_ABOVE_RESTING`) to
    ``lthr`` over the threshold output. ``hr_at_pace`` reads easy runs with it too."""
    return (lthr - (resting_hr + STANDING_ABOVE_RESTING)) / threshold_output


@dataclass(frozen=True, slots=True)
class Anchors:
    """The thresholds of the day the fit is for: LTHR (bpm), FTP (W) or threshold speed (m/s), and the median
    resting heart rate of the nights before it."""

    lthr: float
    output: float
    resting: float

    def slope(self) -> float:
        return slope_k(self.lthr, self.resting, self.output)

    def line(self, output: float) -> float:
        return self.resting + STANDING_ABOVE_RESTING + self.slope() * output


@dataclass(frozen=True, slots=True)
class Effort:
    """Where a steady bout sits: its output, its minutes on both clocks, and whether it is in the mid domain or
    indoors."""

    output: float
    session_minutes: float
    bout_minutes: float
    mid: bool = False
    indoor: bool = False


@dataclass(frozen=True, slots=True)
class Observed:
    """One steady stretch as the fit reads it."""

    session: str
    day: dt.date
    effort: Effort
    hr: float


@dataclass(frozen=True, slots=True)
class Settings:
    """What the backtest's development period chose; frozen before the scored period was read."""

    window_days: int = 90
    #: The level's spread before any stretch, bpm (heuristic, wide on purpose); 0 keeps the thresholds' level.
    level_sd: float = 12.0
    #: How far the level may wander, bpm per square root of a day.
    level_walk: float = 0.6
    #: How far a fitted slope may leave the thresholds', as a share of it; 0 keeps theirs.
    slope_spread: float = 0.0
    rho: float = 0.7


@dataclass(frozen=True, slots=True)
class Forecast:
    """A Student-t forecast of a steady bout's mean heart rate."""

    mean: float
    sd: float
    dof: float

    def below(self, bpm: float) -> float:
        """The share of outcomes expected below ``bpm``."""
        t = (bpm - self.mean) / self.sd
        z = math.sqrt(self.dof * math.log1p(t * t / self.dof)) * (8 * self.dof + 1) / (8 * self.dof + 3)
        return NormalDist().cdf(math.copysign(z, t))

    def range(self, share: float = RANGE_SHARE) -> tuple[float, float]:
        """The central range expected to hold ``share`` of outcomes."""
        z = NormalDist().inv_cdf(0.5 + share / 2) * (8 * self.dof + 3) / (8 * self.dof + 1)
        half = self.sd * math.sqrt(self.dof * math.expm1(z * z / self.dof))
        return self.mean - half, self.mean + half


@dataclass(frozen=True, slots=True)
class PersonalHr:
    """One sport's fitted line for one day. ``cov`` is in units of the residual variance."""

    centre: float
    coef: tuple[float, ...]
    cov: tuple[tuple[float, ...], ...]
    variance: float
    dof: float
    sessions: int
    stretches: int

    def ahead(self, days: int, settings: Settings = Settings()) -> PersonalHr:
        """The same line read ``days`` after the day it is for: the level has wandered on, so the range is wider."""
        (level, *rest), *rows = self.cov
        level += days * settings.level_walk**2 / RESIDUAL_SD**2
        return replace(self, cov=((level, *rest), *rows))

    def forecast(self, effort: Effort) -> Forecast:
        x = _terms(effort, self.centre)
        mean = sum(a * b for a, b in zip(self.coef, x, strict=True))
        spread = 1.0 + sum(x[i] * self.cov[i][j] * x[j] for i in range(len(x)) for j in range(len(x)))
        return Forecast(mean=mean, sd=max(FLOOR_SD, math.sqrt(self.variance * spread)), dof=self.dof)


def _terms(effort: Effort, centre: float) -> tuple[float, ...]:
    def since(minutes: float, reference: float) -> float:
        return min(max(minutes, DRIFT_MINUTES[0]), DRIFT_MINUTES[1]) / reference - 1.0

    session = since(effort.session_minutes, SESSION_REFERENCE_MIN)
    bout = since(effort.bout_minutes, BOUT_REFERENCE_MIN)
    return (1.0, effort.output - centre, 0.0 if effort.mid else session, bout if effort.mid else 0.0,
            session if effort.indoor else 0.0)


def pooled(forecasts: Sequence[Forecast], share: float = RANGE_SHARE) -> tuple[float, float]:
    """The central range of an equal mixture of ``forecasts``: a bout known only by its zone is one of several
    outputs in it."""

    def quantile(p: float) -> float:
        low = min(f.mean - 12 * f.sd for f in forecasts)
        high = max(f.mean + 12 * f.sd for f in forecasts)
        for _ in range(40):
            at = (low + high) / 2
            if sum(f.below(at) for f in forecasts) < p * len(forecasts):
                low = at
            else:
                high = at
        return (low + high) / 2

    return quantile(0.5 - share / 2), quantile(0.5 + share / 2)


#: How many outputs a zone is pooled from.
ZONE_POINTS = 5


def across_zone(line: PersonalHr, effort: Effort, lower: float, upper: float) -> list[Forecast]:
    """The forecasts at :data:`ZONE_POINTS` outputs spread evenly over ``lower`` to ``upper``, everything else of
    ``effort`` kept: :func:`pooled`, the range of a bout known only by its zone."""
    step = (upper - lower) / ZONE_POINTS
    return [line.forecast(replace(effort, output=lower + (k + 0.5) * step)) for k in range(ZONE_POINTS)]


def _since_break(active_days: Sequence[dt.date], day: dt.date) -> dt.date | None:
    """The first day of training since the last break before ``day``; None after a break that has not ended."""
    before = sorted({d for d in active_days if d < day}, reverse=True)
    if not before or (day - before[0]).days >= BREAK_DAYS:
        return None
    for later, earlier in zip(before, before[1:], strict=False):
        if (later - earlier).days >= BREAK_DAYS:
            return later
    return before[-1]


def fit(
    observed: Sequence[Observed], day: dt.date, anchors: Anchors, active_days: Sequence[dt.date],
    settings: Settings = Settings(), *, min_sessions: int = MIN_SESSIONS,
) -> PersonalHr | None:
    """The line for a session on ``day``, from the stretches of earlier days alone; None where the thresholds imply
    no rising line, or with too few sessions since a break. ``active_days`` are the days with a run, ride or swim, in
    any sport: weeks of running with no ride are no break for the ride's line, whose range widens instead."""
    if anchors.slope() <= 0:
        return None
    since = _since_break(active_days, day)
    first = day - dt.timedelta(days=settings.window_days)
    rows = [o for o in observed if first <= o.day < day and since is not None and o.day >= since]
    counts: dict[str, int] = {}
    for o in rows:
        counts[o.session] = counts.get(o.session, 0) + 1
    if len(counts) < min_sessions:
        return None

    centre = CENTRE * anchors.output
    slope = anchors.slope()
    unit = RESIDUAL_SD**2
    drifts = (DRIFT_SESSION, DRIFT_BOUT, DRIFT_INDOOR)
    coef = [anchors.line(centre), slope, *(mean for mean, _ in drifts)]
    spreads = (settings.level_sd, settings.slope_spread * slope, *(sd for _, sd in drifts))
    size = len(coef)
    cov = [[spreads[i] ** 2 / unit if i == j else 0.0 for j in range(size)] for i in range(size)]
    walk = settings.level_walk**2 / unit
    dof, total = RESIDUAL_DOF, RESIDUAL_DOF * unit
    at = first
    for o in sorted(rows, key=lambda o: (o.day, o.session, o.effort.session_minutes)):
        cov[0][0] += walk * (o.day - at).days
        at = o.day
        x = _terms(o.effort, centre)
        shared = 1.0 + (counts[o.session] - 1) * settings.rho
        px = [sum(cov[i][j] * x[j] for j in range(size)) for i in range(size)]
        spread = shared + sum(x[i] * px[i] for i in range(size))
        error = o.hr - sum(a * b for a, b in zip(coef, x, strict=True))
        for i in range(size):
            coef[i] += px[i] * error / spread
            for j in range(size):
                cov[i][j] -= px[i] * px[j] / spread
        dof += 1.0 / shared
        total += error * error / spread
    cov[0][0] += walk * (day - at).days
    return PersonalHr(
        centre=centre, coef=tuple(coef), cov=tuple(tuple(r) for r in cov), variance=total / dof, dof=dof,
        sessions=len(counts), stretches=len(rows),
    )
