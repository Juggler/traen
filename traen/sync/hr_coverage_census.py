"""The read-only census behind BH-126's repair: the stored Garmin runs and rides whose heart rate
covers less than ``MIN_HR_COVERAGE`` of their timer, or whose HR load the summary's longer timer
rescales (E-S177), with their load as stored and as the next transform stores it
(``b5ff3d60:wiki/overall-project/bughunt-2026-10/findings.md``). It repairs nothing.

BH-02 made the stream TRIMP sum the seconds with an HR reading and scale them to the timer, with
no floor, so the full retransform (R1) stores an HR load extrapolated from whatever share the
strap read: its read-only census found a 4.9 h run scored from HR on about an eighth of its
seconds. BH-126 sets the floor (``transformers.garmin.MIN_HR_COVERAGE``); below it the HR load is
None and the load ladder's next rung scores the session. A stored row keeps its old load until a
retransform reaches it, and this census is what the owner reviews before approving one for these
rows.

It reads one athlete's rows in the caller's session: the CLI (``scripts/hr_coverage_census.py``)
opens it on a read-only connection scoped by RLS. It parses the FIT of every stored Garmin run and
ride once, and transforms in memory only the ones below the floor, exactly as the retransform
transforms them (``SyncService.derive``, against the anchors in force on the activity's own day).
It reports activity keys, days and numbers only: no title, no payload.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.models import ActivityResult, RawActivity
from traen.enums import LoadBasis, SportType
from traen.sync.service import SyncService
from traen.timezone import athlete_day, athlete_zone
from traen.transformers.fit_parser import parse_fit
from traen.transformers.garmin import MIN_HR_COVERAGE, active_hr_stream, hr_coverage, session_timer_s

_CFG = ConfigDict(extra="forbid")

#: The sports whose load reads the stream TRIMP (``garmin._stream_load``): a swim never does.
HR_LOAD_SPORTS = (SportType.RUN, SportType.BIKE)
#: The coverage band of a session with no heart-rate reading at all, which the floor never touches
#: (no HR load to stop: the strap-less Zwift ride).
NO_READING = "none"


class HrCoverageRow(BaseModel):
    """One stored run or ride whose heart rate covers less than the floor, or whose HR load the next
    transform rescales to a summary timer longer than its FIT (E-S177), as stored and as the next
    transform stores it."""

    model_config = _CFG

    activity_key: str
    day: str  # on the athlete's calendar
    sport: str
    #: The timer the coverage is a share of: the longer of the FIT's active (non-pause) seconds and the
    #: summary's ``duration`` (``garmin.session_timer_s``, E-S177).
    timer_minutes: float
    hr_minutes: float  # the seconds with a reading
    hr_coverage: float
    #: The longest stretch of that timer without a reading, the summary's unrecorded tail included.
    longest_gap_minutes: float
    load_stored: float | None
    basis_stored: str | None
    hr_load_stored: float | None  # a run's HR load beside its pace load; None on a ride
    load_next: float | None
    basis_next: str | None
    hr_load_next: float | None
    changes: bool  # the next transform moves its load, its basis or its HR load


class HrCoverageCensus(BaseModel):
    model_config = _CFG

    floor: float  # ``MIN_HR_COVERAGE``
    #: Every stored Garmin run and ride with FIT records, by its HR coverage's tenth
    #: (``"0.0-0.1"`` ... ``"0.9-1.0"``); ``"none"`` read no heart rate at all.
    coverage_bands: dict[str, int]
    #: Below the floor, with at least one reading; above it, the ones whose load the summary's longer
    #: timer moves (E-S177).
    rows: list[HrCoverageRow]
    changing: int  # the rows whose load, basis or HR load the next transform moves
    load_stored_total: float  # the rows' load as stored
    load_next_total: float  # and as the next transform stores it
    #: FIT bytes that do not parse, or a transform that fails: a retransform leaves those rows too.
    unreadable: int = 0


def coverage_band(coverage: float) -> str:
    """The tenth a coverage falls in, ``"0.0-0.1"`` ... ``"0.9-1.0"`` (1.0 is the last)."""
    tenth = min(int(coverage * 10), 9)
    return f"{tenth / 10:.1f}-{(tenth + 1) / 10:.1f}"


def longest_gap(hr_stream: Sequence[int | None], *, unread_tail_s: float = 0) -> float:
    """The longest stretch of seconds without a reading (None or 0 bpm), in seconds.
    ``unread_tail_s`` are the summary's timer seconds past the stream's end (E-S177): read by no strap,
    they continue the stream's last stretch."""
    longest = current = 0
    for hr in hr_stream:
        current = current + 1 if hr is None or hr <= 0 else 0
        longest = max(longest, current)
    return max(longest, current + unread_tail_s)


def _basis(basis: LoadBasis | None) -> str | None:
    return basis.value if basis is not None else None


def hr_coverage_census(db: Session, *, progress: Callable[[int, int], None] | None = None) -> HrCoverageCensus:
    """The stored Garmin runs and rides whose HR covers less than the floor, and those above it whose
    load the summary's longer timer moves, as stored and as the next transform stores them.
    ``progress(done, total)`` is called every 100 activities."""
    zone = athlete_zone()
    service = SyncService(db)
    candidates = db.execute(
        select(
            ActivityResult.raw_activity_id,
            ActivityResult.sport_type,
            ActivityResult.started_at,
            ActivityResult.load_score,
            ActivityResult.load_basis,
            ActivityResult.hr_load_score,
            RawActivity.provider_activity_id,
        )
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(
            RawActivity.provider == "garmin",
            RawActivity.fit_data.is_not(None),
            ActivityResult.sport_type.in_(HR_LOAD_SPORTS),
        )
        .order_by(ActivityResult.started_at, RawActivity.id)
    ).all()
    bands: Counter[str] = Counter()
    rows: list[HrCoverageRow] = []
    unreadable = 0
    for done, stored in enumerate(candidates, start=1):
        if progress is not None and done % 100 == 0:
            progress(done, len(candidates))
        fit_bytes, listing = db.execute(
            select(RawActivity.fit_data, RawActivity.raw_data).where(RawActivity.id == stored.raw_activity_id)
        ).one()
        try:
            fit = parse_fit(fit_bytes)
        except ValueError:
            unreadable += 1
            continue
        stream = active_hr_stream(fit.records)
        summary_timer = listing.get("duration") if isinstance(listing, dict) else None
        summary_timer_s = summary_timer if isinstance(summary_timer, (int, float)) else None
        coverage = hr_coverage(stream, summary_timer_s)
        if coverage is None:
            continue  # no record message: the summary path, which has no stream to cover
        if coverage == 0:
            bands[NO_READING] += 1
            continue
        bands[coverage_band(coverage)] += 1
        timer_s = session_timer_s(stream, summary_timer_s)
        if coverage >= MIN_HR_COVERAGE and timer_s <= len(stream):
            continue  # the HR load stands, scaled to the FIT's own seconds as before
        raw = db.get(RawActivity, stored.raw_activity_id)
        try:
            metrics, zone_sets = service.transform_inputs_for(raw)
            derived = service.derive(raw, metrics, zone_sets)
        except ValueError:
            unreadable += 1
            continue
        finally:
            db.expunge(raw)
        if derived is None:
            continue  # a superseded self-report; a Garmin raw is never one
        changes = (stored.load_score, stored.load_basis, stored.hr_load_score) != (
            derived.load_score,
            derived.load_basis,
            derived.hr_load_score,
        )
        if coverage >= MIN_HR_COVERAGE and not changes:
            continue  # above the floor, a rescale too small to move the rounded load
        observed = sum(1 for hr in stream if hr is not None)
        row = HrCoverageRow(
            activity_key=stored.provider_activity_id,
            day=athlete_day(stored.started_at, zone).isoformat(),
            sport=stored.sport_type.value,
            timer_minutes=round(timer_s / 60, 1),
            hr_minutes=round(observed / 60, 1),
            hr_coverage=round(coverage, 3),
            longest_gap_minutes=round(longest_gap(stream, unread_tail_s=timer_s - len(stream)) / 60, 1),
            load_stored=stored.load_score,
            basis_stored=_basis(stored.load_basis),
            hr_load_stored=stored.hr_load_score,
            load_next=derived.load_score,
            basis_next=_basis(derived.load_basis),
            hr_load_next=derived.hr_load_score,
            changes=changes,
        )
        rows.append(row)
    return HrCoverageCensus(
        floor=MIN_HR_COVERAGE,
        coverage_bands=dict(sorted(bands.items())),
        rows=rows,
        changing=sum(1 for row in rows if row.changes),
        load_stored_total=round(sum(row.load_stored or 0.0 for row in rows), 1),
        load_next_total=round(sum(row.load_next or 0.0 for row in rows), 1),
        unreadable=unreadable,
    )
