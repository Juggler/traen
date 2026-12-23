"""The personal heart-rate model against the population table, forward in time (``scripts/hr_model_backtest.py``).

**The protocol, written before any recording was read** (2026-12-23, WORKLOG D307; the science pre-review's musts),
and changed once, on the counts alone and before any accuracy was seen: no day before July 2026 has both thresholds, so
the table can be scored from July on only, and what came before can settle the model's settings and nothing else.

- **Forward only.** A session is forecast from the stretches of earlier days (:func:`personal.fit`) and the thresholds
  at its own ``scoring_horizon`` (E-S185); both sides read the same thresholds. Stale thresholds are read too, each
  row saying so, since the model is meant for the days the table's are stale.
- **Two periods.** Every choice (:data:`GRID`) is made on the days before the scored period, which is read once, with
  the chosen settings. Those days have no thresholds, so they read a stand-in made of still earlier stretches
  (:func:`stood_in`); it is never read in the scored period. The starting settings stay unless another's interval
  score is lower with a 95 % interval that excludes no difference.
- **One reading of the past.** The fit places every earlier stretch by the thresholds of the day it is for, so a
  stretch from before the thresholds counts as history and is not itself scored.
- **The same bouts for both**: steady stretches (:mod:`.steady`) at or below 1.00 of the day's threshold output,
  heart rate not from the wrist sensor, the recording not flagged and no stored heart-rate finding over the stretch,
  under 30 C. What each rule leaves out is counted.
- **The first test, the fair one: both know only the bout's zone.** The table answers per zone; the model answers
  with the zone's outputs pooled. It is read in the zones the table bounds on both sides and that end below threshold
  (bike Z2 and Z3, run Z2 and Z3).
- **The second test: the model also knows the output held.** What a score after the session would read.
- **Passing**, per sport, on the first test: the interval score (E-S269; lower is better) is lower than the
  table's with a 95 % interval, bootstrapped by session, that excludes no difference; **and** the owner's own bar: with
  its range set to the table's width, bout by bout, the model covers more than the table (so at the table's
  coverage it is narrower); **and** at its own width it holds at least ``expected.COVERAGE_BAR`` of the bouts. Under
  20 sessions a cell reads too few.
- **Simpler rivals**: the thresholds' line with nothing fitted, and the same line with only its level moved. If the
  fitted slope does not beat the second, the second is what ships.

**What the development period settled** (2026-12-23, before the scored period was read; 1,249 stretches of 369
sessions): 90 days, a walk of 0.6 and linear drift, 18.72 against the starting point's 19.28 (-0.54, 95 % interval
-0.98 to -0.12). A fitted slope did not beat the thresholds' own (bike -0.17, -0.77 to 0.45; run -0.05, -0.28 to
0.20), so by the rule above the model under test moves the level alone, and the fitted slope is the rival.
"""

from __future__ import annotations

import datetime as dt
import random
import statistics
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.response import personal
from traen.analytics.response.expected import expected_hr
from traen.intensity_domains import DomainBand, band_at
from traen.rpe import zone_bands

#: The development period's options. The first is the starting point. The slope's spread is not among them: it is
#: about the thresholds' slope, which that period does not have (it stays at the people's spread, E-S63). The walks
#: over 0.6 were added when 0.6 came out best at the grid's edge, still on the development period alone.
GRID: tuple[personal.Settings, ...] = tuple(
    personal.Settings(window_days=window, level_walk=walk, slope_spread=0.3, drift=drift)
    for window in (90, 60)
    for walk in (0.3, 0.0, 0.15, 0.6, 1.0, 1.5)
    for drift in ("log", "linear")
)
#: The stand-in for the thresholds: the median of so many sessions' hardest steady stretch, the hardest sessions of the
#: days before, with at least so many sessions to pick from.
STAND_IN_DAYS, STAND_IN_BEST, STAND_IN_FEWEST = 90, 3, 6
#: The zones of the first test (the module docstring).
BOUNDED = {("bike", "Z2"), ("bike", "Z3"), ("run", "Z2"), ("run", "Z3")}
#: How many outputs a zone is pooled from.
_ZONE_POINTS = 5
FEW_SESSIONS = 20


@dataclass(frozen=True, slots=True)
class Row:
    """One steady stretch with its day's thresholds (None: history for later days, not scored) and what the report
    groups it by."""

    sport: str
    observed: personal.Observed
    seconds: int
    #: The median resting heart rate of the nights before.
    resting: float | None
    anchors: personal.Anchors | None
    #: The day's LTHR and threshold output were both ones the app stands behind (not stale, not provisional).
    fresh: bool
    groups: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Judged:
    """One range against the heart rate that came."""

    low: float | None
    high: float | None
    middle: float | None
    hr: float

    @property
    def within(self) -> bool:
        return (self.low is None or self.hr >= self.low) and (self.high is None or self.hr <= self.high)

    @property
    def width(self) -> float | None:
        return None if self.low is None or self.high is None else self.high - self.low

    @property
    def score(self) -> float | None:
        """The interval score at the share the model's range is meant to hold (E-S269)."""
        if self.low is None or self.high is None:
            return None
        miss = max(self.low - self.hr, self.hr - self.high, 0.0)
        return self.high - self.low + 2.0 / (1.0 - personal.RANGE_SHARE) * miss


@dataclass(frozen=True, slots=True)
class Scored:
    row: Row
    zone: str
    table: Judged
    #: The model knowing the zone alone (None outside :data:`BOUNDED`), the same at the table's width, and the
    #: model knowing the output held.
    by_zone: Judged | None
    at_table_width: Judged | None
    by_output: Judged


def band_of(sport: str, output: float, anchors: personal.Anchors) -> DomainBand:
    return band_at(zone_bands(DEFAULT_REFERENCE_FOR_SPORT[sport], None), output / anchors.output)


def placed(row: Row, anchors: personal.Anchors) -> personal.Observed | None:
    """The stretch under ``anchors``, its effort told whether it sits in the mid domain, which its drift goes by; None
    above threshold, where no line holds."""
    output = row.observed.effort.output
    if output > anchors.output:
        return None
    mid = band_of(row.sport, output, anchors).domain != "low"
    return replace(row.observed, effort=replace(row.observed.effort, mid=mid))


def stood_in(rows: Sequence[Row]) -> list[Row]:
    """``rows`` with a threshold made of the sport's own stretches of the days before each, for the development period:
    the output and the heart rate of the hardest steady stretch in the hardest sessions."""
    out = []
    for row in rows:
        day, best = row.observed.day, {}
        for r in rows:
            o = r.observed
            if r.sport == row.sport and dt.timedelta(0) < day - o.day <= dt.timedelta(days=STAND_IN_DAYS) and (
                o.session not in best or o.effort.output > best[o.session].effort.output
            ):
                best[o.session] = o
        hardest = sorted(best.values(), key=lambda o: -o.effort.output)[:STAND_IN_BEST]
        anchors = None if len(best) < STAND_IN_FEWEST or row.resting is None else personal.Anchors(
            lthr=statistics.median(o.hr for o in hardest), output=statistics.median(o.effort.output for o in hardest),
            resting=row.resting,
        )
        out.append(replace(row, anchors=anchors, fresh=False))
    return out


def _judge(range_: tuple[float, float], middle: float, hr: float) -> Judged:
    return Judged(low=round(range_[0]), high=round(range_[1]), middle=middle, hr=hr)


def score_day(rows: Sequence[Row], anchors: personal.Anchors, model: personal.PersonalHr) -> list[Scored]:
    """The day's stretches of one sport, already :func:`placed`, under ``model`` and the table."""
    out = []
    for row in rows:
        hr, effort = row.observed.hr, row.observed.effort
        band = band_of(row.sport, effort.output, anchors)
        told = expected_hr(row.sport, band.name, anchors.lthr, row.seconds)
        if told is None:
            continue
        table = Judged(low=told.low_bpm, high=told.drift_high_bpm, middle=None, hr=hr)
        held = model.forecast(effort)
        by_zone = same_width = None
        if (row.sport, band.name) in BOUNDED and band.upper is not None:
            step = (band.upper - band.lower) / _ZONE_POINTS
            across = [model.forecast(replace(effort, output=(band.lower + (k + 0.5) * step) * anchors.output))
                      for k in range(_ZONE_POINTS)]
            middle = statistics.fmean(f.mean for f in across)
            by_zone = _judge(personal.pooled(across), middle, hr)
            half = (table.width or 0.0) / 2
            same_width = Judged(low=middle - half, high=middle + half, middle=middle, hr=hr)
        out.append(Scored(row=row, zone=band.name, table=table, by_zone=by_zone, at_table_width=same_width,
                          by_output=_judge(held.range(), held.mean, hr)))
    return out


def forward(
    rows: Sequence[Row], active_days: Sequence[dt.date], settings: personal.Settings,
    first: dt.date, last: dt.date, *, min_sessions: int = personal.MIN_SESSIONS,
) -> tuple[list[Scored], int]:
    """Every stretch from ``first`` to ``last`` with thresholds, judged on what was known before its day, and how many
    of them had no range."""
    scored: list[Scored] = []
    silent = 0
    for sport in sorted({r.sport for r in rows}):
        mine = [r for r in rows if r.sport == sport]
        known = {r.observed.day: r.anchors for r in mine if r.anchors and first <= r.observed.day <= last}
        for day, anchors in sorted(known.items(), key=lambda item: item[0]):
            oldest = day - dt.timedelta(days=settings.window_days)
            recent = [r for r in mine if oldest <= r.observed.day <= day]
            under = [(r, o) for r in recent if (o := placed(r, anchors))]
            today = [replace(r, observed=o) for r, o in under if o.day == day]
            model = personal.fit([o for _, o in under], day, anchors, active_days, settings, min_sessions=min_sessions)
            if model is None:
                silent += len(today)
                continue
            scored += score_day(today, anchors, model)
    return scored, silent


def rivals(settings: personal.Settings) -> dict[str, tuple[personal.Settings, int]]:
    """The model and what it is read against, each with the sessions it asks for."""
    return {
        "the model": (settings, personal.MIN_SESSIONS),
        "slope fitted too": (replace(settings, slope_spread=0.3), personal.MIN_SESSIONS),
        "thresholds' line, nothing fitted": (replace(settings, window_days=0), 0),
        "drift in log time": (replace(settings, drift="log"), personal.MIN_SESSIONS),
        "a session's stretches nearly apart (rho 0.3)": (replace(settings, rho=0.3), personal.MIN_SESSIONS),
        "a session's stretches as one (rho 1)": (replace(settings, rho=1.0), personal.MIN_SESSIONS),
    }


def by_session(items: Iterable[tuple[str, float]]) -> list[list[float]]:
    groups: dict[str, list[float]] = {}
    for session, value in items:
        groups.setdefault(session, []).append(value)
    return list(groups.values())


def interval(groups: Sequence[Sequence[float]], *, draws: int = 2000, seed: int = 7) -> tuple[float, float]:
    """The 95 % interval of the mean over whole sessions drawn again with replacement."""
    rng = random.Random(seed)
    sums = [(sum(g), len(g)) for g in groups]
    means = []
    for _ in range(draws):
        drawn = rng.choices(sums, k=len(sums))
        means.append(sum(s for s, _ in drawn) / sum(n for _, n in drawn))
    means.sort()
    return means[int(0.025 * draws)], means[int(0.975 * draws) - 1]


def _side(judged: Sequence[Judged]) -> dict[str, float | None]:
    widths = [j.width for j in judged if j.width is not None]
    scores = [j.score for j in judged if j.score is not None]
    errors = [j.hr - j.middle for j in judged if j.middle is not None]
    return {
        "coverage": round(statistics.fmean(j.within for j in judged), 3),
        "width": round(statistics.fmean(widths), 1) if len(widths) == len(judged) else None,
        "score": round(statistics.fmean(scores), 2) if len(scores) == len(judged) else None,
        "bias": round(statistics.fmean(errors), 1) if errors else None,
        "error": round(statistics.fmean(abs(e) for e in errors), 1) if errors else None,
    }


def compare(scored: Sequence[Scored], side: Callable[[Scored], Judged | None]) -> dict | None:
    """The table and ``side`` on the bouts where both give a range; None with none."""
    pairs = [(s, j) for s in scored if (j := side(s)) is not None]
    if not pairs:
        return None
    sessions = len({s.row.observed.session for s, _ in pairs})
    out: dict = {"bouts": len(pairs), "sessions": sessions, "few": sessions < FEW_SESSIONS,
                 "table": _side([s.table for s, _ in pairs]), "model": _side([j for _, j in pairs])}
    closed = [(s, j) for s, j in pairs if s.table.score is not None and j.score is not None]
    if closed:
        gaps = by_session((s.row.observed.session, j.score - s.table.score) for s, j in closed)
        low, high = interval(gaps)
        change = statistics.fmean(v for g in gaps for v in g)
        out["score_change"] = {"mean": round(change, 2), "low": round(low, 2), "high": round(high, 2)}
    return out


def between(ours: Sequence[Scored], theirs: Sequence[Scored], side: Callable[[Scored], Judged | None]) -> dict | None:
    """``ours``' interval score less ``theirs``' on the bouts both gave a range for, with its 95 % interval."""
    other = {(s.row.observed.session, s.row.observed.effort): side(s) for s in theirs}
    gaps = by_session(
        (s.row.observed.session, mine.score - held.score) for s in ours
        if (mine := side(s)) is not None and (held := other.get((s.row.observed.session, s.row.observed.effort)))
    )
    if not gaps:
        return None
    low, high = interval(gaps)
    mean = statistics.fmean(v for g in gaps for v in g)
    return {"bouts": sum(map(len, gaps)), "sessions": len(gaps), "mean": round(mean, 2), "low": round(low, 2),
            "high": round(high, 2)}


def verdict(scored: Sequence[Scored], sport: str) -> dict:
    """The protocol's passing rule for one sport, each part apart."""
    mine = [s for s in scored if s.row.sport == sport and s.by_zone is not None]
    fair, same = compare(mine, lambda s: s.by_zone), compare(mine, lambda s: s.at_table_width)
    if fair is None or same is None:
        return {"passes": False, "why": "no bout in a zone the table bounds"}
    parts = {
        "enough_sessions": not fair["few"],
        "score_lower": fair["score_change"]["high"] < 0,
        "covers_more_at_the_tables_width": same["model"]["coverage"] > same["table"]["coverage"],
        "holds_the_bar": fair["model"]["coverage"] >= 0.70,
    }
    return {"passes": all(parts.values()), **parts}


def choose(rows: Sequence[Row], active_days: Sequence[dt.date], first: dt.date, last: dt.date) -> list[dict]:
    """The options by their mean interval score on the development period, the output known, best first; each
    sport weighs the same, an option is read on the bouts every option gave a range for, and its score less the
    starting point's has its 95 % interval."""
    results = [(s, forward(rows, active_days, s, first, last)[0]) for s in GRID]
    keys = [{(x.row.observed.session, x.row.observed.effort) for x in scored} for _, scored in results]
    common = set.intersection(*keys) if keys else set()
    kept = [[x for x in scored if (x.row.observed.session, x.row.observed.effort) in common] for _, scored in results]
    table = []
    for (settings, _), mine in zip(results, kept, strict=True):
        sports = {}
        for sport in sorted({x.row.sport for x in mine}):
            judged = [x.by_output for x in mine if x.row.sport == sport]
            sports[sport] = {"bouts": len(judged), **_side(judged)}
        mean = statistics.fmean(v["score"] for v in sports.values()) if sports else float("inf")
        table.append({"settings": settings, "score": round(mean, 3), "sports": sports,
                      "less_the_start": between(mine, kept[0], lambda x: x.by_output)})
    return sorted(table, key=lambda t: t["score"])
