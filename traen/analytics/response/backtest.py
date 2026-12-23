"""The personal heart-rate model against the population table, forward in time (``scripts/hr_model_backtest.py``).

**The protocol** (WORKLOG D307) was written before any recording was read, with the science pre-review's musts, and
changed once on the counts alone, before any accuracy was seen: no day before July 2026 has both thresholds, so the
scored period opens there.

- **Forward only.** A session is forecast from the stretches of earlier days (:func:`personal.fit`) and the thresholds
  at its own ``scoring_horizon`` (E-S185); both sides read the same thresholds. Stale thresholds are read too, each
  row saying so. The fit places every earlier stretch by the thresholds of the day it is for, so a stretch from
  before the first thresholds counts as history and is not itself scored.
- **The same bouts for both**: steady stretches (:mod:`.steady`) at or below 1.00 of the day's threshold output,
  heart rate not from the wrist sensor, the recording not flagged and no stored heart-rate finding over the stretch,
  under 30 C. What these leave out is counted, but not a run's climbs or its stretches without altitude. The zones are
  the ones traen serves, the same for every athlete.
- **The first test: neither knows the output, only its zone.** The table answers per zone and widens with the bout's
  length; the model answers with the zone's outputs pooled, and also knows the bout's place in the session and
  whether it is indoors, as a plan does ("zone and length alone" reads it without them). It is read in the zones the
  table bounds on both sides and that end below threshold (bike Z2 and Z3, run Z2 and Z3).
- **The second test: the model also knows the output held.** What a score after the session would read.
- **Passing**, per sport, on the first test: the interval score (E-S269; lower is better) is lower than the
  table's with a 95 % interval, bootstrapped by session, that excludes no difference; **and** the owner's own bar: with
  its range set to the table's width, bout by bout, the model covers more than the table (so at the table's
  coverage it is narrower); **and** at its own width it holds at least ``expected.COVERAGE_BAR`` of the bouts. Under
  20 sessions a cell reads too few.
- **Rivals**: the model with its slope fitted too, with the thresholds' level kept (only drift and spread fitted), and
  the thresholds' line with nothing fitted.

**The settings** (:class:`personal.Settings`) were chosen on the 1,249 stretches before the scored period, which have no
thresholds and read a stand-in made of still earlier stretches; walks above 0.6 were added when that sat at the grid's
edge, and it stayed. There a fitted slope was no better than the level alone (interval score -0.17 on rides, 95 %
-0.77 to 0.45; -0.05 on runs, -0.28 to 0.20). Drift in log time at 4 and 8 bpm per e-fold, 3 more indoors, was worse
on the scored rides (by 2.47, 1.15 to 4.52).

**The result**: rides passed and runs did not. July to 2026-12-23 was read twice with the settings frozen: the first
reading left a ride's coasting out of its power, and nothing was chosen on either. What it does not show:

- It is one athlete, mostly indoors. Rides gained in Z2 and not in Z3, and Z2 was singled out after the scoring.
- The table never claimed 80 %, so the result at equal width is the like-for-like one.
- The fitted level was not measurably better than the thresholds' own (by 0.80 on rides, 95 % -0.50 to 2.16): most of
  the gain is a range sized to the athlete's spread.
- Late in a session it reads low by about 5 bpm on rides.

**The next test**, fixed now: sessions after 2026-12-23 alone, rides in Z2 indoors and outdoors apart, and runs, each
by the same passing rule.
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
from traen.plan.dates import iso_week_of
from traen.rpe import zone_bands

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
    anchors: personal.Anchors | None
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
    #: The model knowing the zone (None outside :data:`BOUNDED`), and the same at the table's width.
    by_zone: Judged | None
    at_table_width: Judged | None
    #: ``by_zone`` with the bout's place in the session and the place it was done left out.
    by_zone_alone: Judged | None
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
        by_zone = same_width = alone = None
        if (row.sport, band.name) in BOUNDED and band.upper is not None:
            step = (band.upper - band.lower) / _ZONE_POINTS
            outputs = [(band.lower + (k + 0.5) * step) * anchors.output for k in range(_ZONE_POINTS)]
            across = [model.forecast(replace(effort, output=x)) for x in outputs]
            middle = statistics.fmean(f.mean for f in across)
            by_zone = _judge(personal.pooled(across), middle, hr)
            placeless = replace(effort, session_minutes=personal.SESSION_REFERENCE_MIN, indoor=False)
            plain = [model.forecast(replace(placeless, output=x)) for x in outputs]
            alone = _judge(personal.pooled(plain), statistics.fmean(f.mean for f in plain), hr)
            half = (table.width or 0.0) / 2
            same_width = Judged(low=middle - half, high=middle + half, middle=middle, hr=hr)
        out.append(Scored(row=row, zone=band.name, table=table, by_zone=by_zone, at_table_width=same_width,
                          by_zone_alone=alone, by_output=_judge(held.range(), held.mean, hr)))
    return out


def forward(
    rows: Sequence[Row], active_days: Sequence[dt.date], settings: personal.Settings,
    first: dt.date, last: dt.date, *, min_sessions: int = personal.MIN_SESSIONS, ahead: int = 0,
) -> tuple[list[Scored], int]:
    """Every stretch from ``first`` to ``last`` with thresholds, judged on what was known before its day (``ahead``:
    so many days before it, the thresholds still the day's own), and how many of them had no range."""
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
            before = [o for _, o in under if o.day < day - dt.timedelta(days=ahead)]
            model = personal.fit(before, day, anchors, active_days, settings, min_sessions=min_sessions)
            if model is None:
                silent += len(today)
                continue
            scored += score_day(today, anchors, model)
    return scored, silent


def rivals(settings: personal.Settings) -> dict[str, tuple[personal.Settings, int]]:
    """The model and what it is read against beside the table, each with the sessions it asks for."""
    return {
        "the model": (settings, personal.MIN_SESSIONS),
        "slope fitted too": (replace(settings, slope_spread=0.3), personal.MIN_SESSIONS),
        "thresholds' level kept": (replace(settings, level_sd=0.0, level_walk=0.0), personal.MIN_SESSIONS),
        "thresholds' line, nothing fitted": (replace(settings, window_days=0), 0),
    }


def change(items: Iterable[tuple[personal.Observed, float]]) -> dict:
    """The mean of ``items`` with its 95 % interval over whole sessions, and over whole weeks: sessions of one week
    share a level and their thresholds."""
    held = [(o.session, iso_week_of(o.day), value) for o, value in items]
    out: dict = {"mean": round(statistics.fmean(v for *_, v in held), 2)}
    for name, at in (("", 0), ("_by_week", 1)):
        groups: dict[str, list[float]] = {}
        for row in held:
            groups.setdefault(row[at], []).append(row[2])
        low, high = interval(list(groups.values()))
        out |= {f"low{name}": round(low, 2), f"high{name}": round(high, 2)}
    return out


def interval(groups: Sequence[Sequence[float]], *, draws: int = 2000, seed: int = 7) -> tuple[float, float]:
    """The 95 % interval of the mean over whole groups drawn again with replacement."""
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
        out["score_change"] = change((s.row.observed, j.score - s.table.score) for s, j in closed)
    return out


def between(ours: Sequence[Scored], theirs: Sequence[Scored], side: Callable[[Scored], Judged | None]) -> dict | None:
    """``ours``' interval score less ``theirs``' on the bouts both gave a range for, with its 95 % interval."""
    other = {(s.row.observed.session, s.row.observed.effort): side(s) for s in theirs}
    gaps = [
        (s.row.observed, mine.score - held.score) for s in ours
        if (mine := side(s)) is not None and (held := other.get((s.row.observed.session, s.row.observed.effort)))
    ]
    if not gaps:
        return None
    return {"bouts": len(gaps), "sessions": len({o.session for o, _ in gaps}), **change(gaps)}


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
