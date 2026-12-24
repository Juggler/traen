"""The load census (the review follow-up's item 8): what one athlete's stored load rests on, read only.

The full-history retransform leaves every stored load scored by today's rules on the anchors of
its own day (E-S185). Before any load rule moves (the unmeasured rate, item 8's second step; the
42-day fresh band, item 9), the owner's decisions need the numbers this reads. It changes nothing:
the caller hands it a session scoped to one athlete on a read-only connection
(``traen db load-census``), and every read goes through the readers the app uses.

Sections, each an attribute of :class:`LoadCensus`:

- ``basis_by_year``: per sport and year of the athlete's calendar, the sessions, hours and load by
  what scored them (:func:`basis_key`). The stored ``load_basis`` names ``duration`` for three
  different rules, so the key splits it: a swim's flat rate (its rule, ``traen/swim_load.py``), a
  device recording's fallback (``tss.DURATION_FALLBACK_TSS_PER_HOUR``: 51.8 an hour for a run, 42.3
  for a ride) and a self-report's sport default (``manual.DEFAULT_TSS_PER_HOUR``: 35 for either).
- ``rates`` and ``rates_last_2y``: per sport and basis key, load per hour (the summed load over the
  summed hours, and the spread of the sessions' own rates), so a fallback's rate sits beside the
  rates of the sessions a measurement scored. ``rates_by_label``: the measured ones by the
  executed label (``session_intent.primary``), since an unmeasured session is most often easy.
  The hours are ``duration_minutes``, the timer: a swim's load is on its elapsed clock, so its rate
  reads above 50.
- ``planned_vs_actual``: per sport and the recording's basis key, the sessions matched to a plan
  session, the plan's forecast on the thresholds of the session's day (``estimate_session_tss`` on
  ``resolver_inputs`` at ``scoring_horizon(day)``, the snapshot a tick freezes) against the stored
  load, and the prediction record in force at the start (what ``plan_compare`` scores, W2c)
  against the same load. ``planned_reasons``: per sport, how often each estimator reason fired
  (``rpe_fallback``, ``coarse_strength`` ...) and the forecast load by what each part stands on.
- ``anchors``: per sport, year and anchor field, how the anchor a session of that day was scored on
  was admitted (``fresh``, ``stale_admitted``, ``provisional_estimate``, or ``absent``), and the
  spread of its age in days (the session's day less the anchor's own date): chronic staleness is
  what item 9 widens the band on, and nothing else.
- ``duplicates``: device recordings that overlap another device recording by at least half of the
  shorter one, per sport and year (same sport) with the shorter one's load, and the first pairs by
  activity key. A cross-sport overlap is counted apart.

Ids, days and numbers only: no title, no note, no payload.
"""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.enums import LoadBasis, SportType
from traen.timezone import athlete_day, athlete_today

_CFG = ConfigDict(extra="forbid")

#: The bases a measurement scored: an intensity read against an anchor, a rating, or a stated load.
MEASURED_KEYS = frozenset(b.value for b in (LoadBasis.POWER, LoadBasis.POWER_CURVE, LoadBasis.PACE, LoadBasis.HR))
#: The anchor fields each sport's load or forecast reads (``zones_view.RESOLVER_TO_ANCHOR``'s names).
ANCHOR_FIELDS: dict[str, tuple[str, ...]] = {
    SportType.BIKE.value: ("ftp", "lthr_bike"),
    SportType.RUN.value: ("threshold_speed", "lthr_run"),
    SportType.SWIM.value: ("css",),
}
#: The status of a field the day's set does not hold.
ABSENT = "absent"
#: How many overlapping pairs the census lists by key (it counts all of them).
LISTED_PAIRS = 40
#: The share of the shorter recording two device recordings must overlap to count as one session twice.
OVERLAP_SHARE = 0.5


def basis_key(sport: str, basis: LoadBasis | None, provider: str, load: float | None) -> str:
    """What scored a stored load, with ``duration`` split by the rule behind it (module docstring)."""
    if load is None:
        return "no_load"
    if basis is None:
        return "not_derived"
    if basis is LoadBasis.DURATION:
        if sport == SportType.SWIM.value:
            return "duration_swim_rule"
        return "duration_self_report_default" if provider == "manual" else "duration_device_fallback"
    return basis.value


class Cell(BaseModel):
    model_config = _CFG
    n: int = 0
    hours: float = 0.0
    load: float = 0.0


class Spread(BaseModel):
    """Quantiles of a set of values (None where there are fewer than two)."""

    model_config = _CFG
    p10: float | None = None
    p25: float | None = None
    p50: float | None = None
    p75: float | None = None
    p90: float | None = None


class RateCell(BaseModel):
    model_config = _CFG
    n: int
    hours: float
    load: float
    #: The summed load over the summed hours.
    per_hour: float | None
    #: The spread of the sessions' own load per hour.
    session_rates: Spread


class PlannedCell(BaseModel):
    """Matched sessions of one sport and recording basis: the plan's forecast against the stored load."""

    model_config = _CFG
    n: int = 0
    #: Sessions the day's forecast gave a positive load, and their sums.
    forecast_n: int = 0
    forecast_load: float = 0.0
    actual_load_where_forecast: float = 0.0
    #: The stored load over the day's forecast, per session.
    actual_over_forecast: Spread = Field(default_factory=Spread)
    #: Sessions whose prediction record in force holds a comparable load, and their sums.
    record_n: int = 0
    record_load: float = 0.0
    actual_load_where_record: float = 0.0
    actual_over_record: Spread = Field(default_factory=Spread)
    #: Why the rest have no comparison: the plan session is gone, the record is absent or untimed.
    session_missing: int = 0
    no_record: int = 0


class AnchorCell(BaseModel):
    model_config = _CFG
    status: dict[str, int]
    #: The anchor's age in days on the session's day, over the sessions that had one.
    age_days: Spread


class DuplicatePair(BaseModel):
    model_config = _CFG
    day: str
    sport: str
    keys: tuple[str, str]
    #: The overlap as a share of the shorter recording.
    overlap: float


class PlannedReasons(BaseModel):
    """One sport's forecasts over its matched sessions: how often each estimator reason fired, and the
    forecast load by what each part of it stands on (``SessionEstimate.load_by_basis``)."""

    model_config = _CFG
    reasons: dict[str, int]
    forecast_load_by_basis: dict[str, float]


class LoadCensus(BaseModel):
    model_config = _CFG
    activities: int
    basis_by_year: dict[str, dict[str, dict[str, Cell]]]
    rates: dict[str, dict[str, RateCell]]
    rates_last_2y: dict[str, dict[str, RateCell]]
    rates_by_label: dict[str, dict[str, dict[str, RateCell]]]
    planned_vs_actual: dict[str, dict[str, PlannedCell]]
    planned_reasons: dict[str, PlannedReasons]
    anchors: dict[str, dict[str, dict[str, AnchorCell]]]
    duplicates: dict[str, dict[str, Cell]]
    duplicates_cross_sport: int
    duplicate_pairs: list[DuplicatePair]


class _Row(BaseModel):
    """One stored activity, as much of it as the census reads."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    key: str
    provider: str
    sport: str
    started_at: dt.datetime
    day: dt.date
    minutes: int
    load: float | None
    basis_key: str
    label: str | None
    planned_session_id: str | None


def _round(value: float) -> float:
    return round(value, 1)


def spread(values: Iterable[float]) -> Spread:
    """The 10th to 90th percentiles of ``values`` (inclusive method), one decimal; empty below two values."""
    data = sorted(values)
    if len(data) < 2:
        return Spread(p50=_round(data[0]) if data else None)
    q = statistics.quantiles(data, n=20, method="inclusive")  # q[k-1] is the (5k)th percentile
    return Spread(p10=_round(q[1]), p25=_round(q[4]), p50=_round(statistics.median(data)),
                  p75=_round(q[14]), p90=_round(q[17]))


def _rate_cell(rows: list[_Row]) -> RateCell:
    hours = sum(r.minutes for r in rows) / 60
    load = sum(r.load or 0.0 for r in rows)
    return RateCell(
        n=len(rows), hours=_round(hours), load=_round(load),
        per_hour=_round(load / hours) if hours > 0 else None,
        session_rates=spread(r.load * 60 / r.minutes for r in rows if r.load is not None and r.minutes > 0),
    )


def _read_rows(db: Session) -> list[_Row]:
    rows = db.execute(
        select(RawActivity.provider_activity_id, RawActivity.provider, ActivityResult.sport_type,
               ActivityResult.started_at, ActivityResult.duration_minutes, ActivityResult.load_score,
               ActivityResult.load_basis, ActivityResult.session_intent, ActivityResult.planned_session_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .order_by(ActivityResult.started_at, RawActivity.provider_activity_id)
    ).all()
    out = []
    for key, provider, sport, started_at, minutes, load, basis, intent, planned in rows:
        primary = (intent or {}).get("primary") if isinstance(intent, dict) else None
        out.append(_Row(
            key=str(key), provider=provider, sport=sport.value, started_at=started_at,
            day=athlete_day(started_at), minutes=int(minutes or 0), load=load,
            basis_key=basis_key(sport.value, basis, provider, load),
            label=primary if isinstance(primary, str) else None, planned_session_id=planned,
        ))
    return out


def _basis_by_year(rows: list[_Row]) -> dict[str, dict[str, dict[str, Cell]]]:
    out: dict[str, dict[str, dict[str, Cell]]] = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        cell = out[r.sport][str(r.day.year)].setdefault(r.basis_key, Cell())
        cell.n += 1
        cell.hours += r.minutes / 60
        cell.load += r.load or 0.0
    for years in out.values():
        for cells in years.values():
            for cell in cells.values():
                cell.hours, cell.load = _round(cell.hours), _round(cell.load)
    return {sport: dict(years) for sport, years in out.items()}


def _rates(rows: list[_Row]) -> dict[str, dict[str, RateCell]]:
    groups: dict[str, dict[str, list[_Row]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[r.sport][r.basis_key].append(r)
    return {sport: {key: _rate_cell(g) for key, g in sorted(keys.items())} for sport, keys in groups.items()}


def _rates_by_label(rows: list[_Row]) -> dict[str, dict[str, dict[str, RateCell]]]:
    groups: dict[str, dict[str, dict[str, list[_Row]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for r in rows:
        if r.basis_key in MEASURED_KEYS:
            groups[r.sport][r.label or "none"][r.basis_key].append(r)
    return {
        sport: {label: {key: _rate_cell(g) for key, g in keys.items()} for label, keys in labels.items()}
        for sport, labels in groups.items()
    }


def _planned_vs_actual(
    db: Session, rows: list[_Row], progress: Callable[[str, int, int], None] | None,
) -> tuple[dict[str, dict[str, PlannedCell]], dict[str, PlannedReasons]]:
    from traen.analytics.forecast.estimator import estimate_session_tss
    from traen.analytics.prediction.scoring import record_in_force, session_revisions
    from traen.analytics.zones_view import resolver_inputs, scoring_horizon
    from traen.sync.manual import find_plan_session

    matched = [r for r in rows if r.planned_session_id]
    revisions = session_revisions(db, [r.planned_session_id for r in matched])
    inputs_by_day: dict[dt.date, tuple] = {}
    cells: dict[str, dict[str, PlannedCell]] = defaultdict(dict)
    ratios: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    reasons: dict[str, Counter] = defaultdict(Counter)
    by_basis: dict[str, Counter] = defaultdict(Counter)
    for i, r in enumerate(matched, 1):
        cell = cells[r.sport].setdefault(r.basis_key, PlannedCell())
        cell.n += 1
        found = find_plan_session(db, r.planned_session_id)
        if found is None:
            cell.session_missing += 1
        else:
            if r.day not in inputs_by_day:
                inputs_by_day[r.day] = resolver_inputs(db, as_of=scoring_horizon(r.day))
            profile, zone_sets = inputs_by_day[r.day]
            estimate = estimate_session_tss(found[1], profile, zone_sets)
            for token in (estimate.reason or "").split(","):
                if token:
                    reasons[r.sport][token] += 1
            for part, load in estimate.load_by_basis.items():
                by_basis[r.sport][part] += load
            if estimate.tss > 0 and r.load is not None:
                cell.forecast_n += 1
                cell.forecast_load += estimate.tss
                cell.actual_load_where_forecast += r.load
                ratios[(r.sport, r.basis_key, "forecast")].append(r.load / estimate.tss)
        in_force = record_in_force(revisions.get(r.planned_session_id, []), at=r.started_at)
        load = in_force.record.load if in_force.predicted and in_force.record is not None else None
        if load is None or load.untimed or load.tss <= 0 or r.load is None:
            cell.no_record += 1
        else:
            cell.record_n += 1
            cell.record_load += load.tss
            cell.actual_load_where_record += r.load
            ratios[(r.sport, r.basis_key, "record")].append(r.load / load.tss)
        if progress is not None and i % 100 == 0:
            progress("planned sessions", i, len(matched))
    for sport, keys in cells.items():
        for key, cell in keys.items():
            for name in ("forecast_load", "actual_load_where_forecast", "record_load", "actual_load_where_record"):
                setattr(cell, name, _round(getattr(cell, name)))
            cell.actual_over_forecast = _ratio_spread(ratios[(sport, key, "forecast")])
            cell.actual_over_record = _ratio_spread(ratios[(sport, key, "record")])
    planned_reasons = {
        sport: PlannedReasons(reasons=dict(reasons[sport]),
                              forecast_load_by_basis={k: _round(v) for k, v in by_basis[sport].items()})
        for sport in sorted(set(reasons) | set(by_basis))
    }
    return dict(cells), planned_reasons


def _ratio_spread(values: list[float]) -> Spread:
    """A ratio's spread at two decimals (a load's is at one)."""
    data = sorted(values)
    if len(data) < 2:
        return Spread(p50=round(data[0], 2) if data else None)
    q = statistics.quantiles(data, n=20, method="inclusive")
    return Spread(p10=round(q[1], 2), p25=round(q[4], 2), p50=round(statistics.median(data), 2),
                  p75=round(q[14], 2), p90=round(q[17], 2))


def _anchors(
    db: Session, rows: list[_Row], progress: Callable[[str, int, int], None] | None,
) -> dict[str, dict[str, dict[str, AnchorCell]]]:
    from traen.analytics.zones_view import scoring_horizon, transform_anchors

    scored = [r for r in rows if r.sport in ANCHOR_FIELDS]
    days = sorted({r.day for r in scored})
    sets = {}
    for i, day in enumerate(days, 1):
        sets[day] = transform_anchors(db, as_of=scoring_horizon(day))
        if progress is not None and i % 200 == 0:
            progress("days' anchors", i, len(days))
    status: dict[tuple[str, str, str], Counter] = defaultdict(Counter)
    ages: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for r in scored:
        for field in ANCHOR_FIELDS[r.sport]:
            cell_key = (r.sport, str(r.day.year), field)
            anchor = sets[r.day].get(field)
            status[cell_key][anchor.status if anchor is not None else ABSENT] += 1
            if anchor is not None and anchor.source_date is not None:
                ages[cell_key].append(float((r.day - anchor.source_date).days))
    out: dict[str, dict[str, dict[str, AnchorCell]]] = defaultdict(lambda: defaultdict(dict))
    for (sport, year, field), counts in sorted(status.items()):
        out[sport][year][field] = AnchorCell(status=dict(counts), age_days=spread(ages[(sport, year, field)]))
    return {sport: dict(years) for sport, years in out.items()}


def _duplicates(rows: list[_Row]) -> tuple[dict[str, dict[str, Cell]], int, list[DuplicatePair]]:
    device = sorted((r for r in rows if r.provider != "manual" and r.minutes > 0), key=lambda r: r.started_at)
    cells: dict[str, dict[str, Cell]] = defaultdict(dict)
    cross = 0
    pairs: list[DuplicatePair] = []
    for i, a in enumerate(device):
        a_end = a.started_at + dt.timedelta(minutes=a.minutes)
        for b in device[i + 1:]:
            if b.started_at >= a_end:
                break
            b_end = b.started_at + dt.timedelta(minutes=b.minutes)
            overlap = (min(a_end, b_end) - b.started_at).total_seconds() / 60
            shorter = a if a.minutes <= b.minutes else b
            share = overlap / shorter.minutes
            if share < OVERLAP_SHARE:
                continue
            if a.sport != b.sport:
                cross += 1
                continue
            cell = cells[a.sport].setdefault(str(a.day.year), Cell())
            cell.n += 1
            cell.hours += shorter.minutes / 60
            cell.load += shorter.load or 0.0
            if len(pairs) < LISTED_PAIRS:
                pairs.append(DuplicatePair(day=a.day.isoformat(), sport=a.sport, keys=(a.key, b.key),
                                           overlap=round(share, 2)))
    for years in cells.values():
        for cell in years.values():
            cell.hours, cell.load = _round(cell.hours), _round(cell.load)
    return dict(cells), cross, pairs


def load_census(db: Session, *, progress: Callable[[str, int, int], None] | None = None) -> LoadCensus:
    """The census of the athlete in scope (module docstring). ``progress`` hears ``(stage, done, total)``."""
    rows = _read_rows(db)
    since = athlete_today() - dt.timedelta(days=730)
    planned, reasons = _planned_vs_actual(db, rows, progress)
    duplicates, cross, pairs = _duplicates(rows)
    return LoadCensus(
        activities=len(rows),
        basis_by_year=_basis_by_year(rows),
        rates=_rates(rows),
        rates_last_2y=_rates([r for r in rows if r.day >= since]),
        rates_by_label=_rates_by_label(rows),
        planned_vs_actual=planned,
        planned_reasons=reasons,
        anchors=_anchors(db, rows, progress),
        duplicates=duplicates,
        duplicates_cross_sport=cross,
        duplicate_pairs=pairs,
    )
