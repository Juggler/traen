"""Findings in the store: the transform's write of the detector's findings, and the operator's scan
(WP47 PR 1).

The detector raises findings and nothing acts on them: the correction layer that once answered a finding, its
evaluation job and its operator commands were dropped on the owner's word of 2026-11-29 (``wiki/decisions.md``
D197).

- :func:`record_findings`: the transform's write of the detector's findings (``SyncService``), under the raw's
  lock, once each.
- :func:`findings_by_raw`: the findings of a set of recordings, read in one query (``week_review``, D245).
- :func:`scan_findings` (``traen findings scan``): the detector over every stored recording; ``dry_run``
  writes nothing and reports counts only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.hr_quality_models import Finding
from traen.db.models import ActivityResult, RawActivity
from traen.hr_quality.detector import FindingDraft, FindingShape, detect, low_reading_on_bins
from traen.hr_quality.series import series_from_fit
from traen.transformers.fit_parser import parse_fit

_CFG = ConfigDict(extra="forbid")
_FINDING_TYPE = "hr_stretch"


# --- the transform's write -----------------------------------------------------------------------------------


def record_findings(db: Session, raw: RawActivity, drafts: list[FindingDraft]) -> int:
    """Store each finding the recording does not hold yet (one per shape, stretch and version): a retransform
    finds the same ones and writes nothing. Returns how many it wrote."""
    held = {
        (f.shape, f.start_s, f.end_s, f.detector_version)
        for f in db.execute(select(Finding).where(
            Finding.provider == raw.provider, Finding.provider_activity_id == raw.provider_activity_id,
            Finding.finding_type == _FINDING_TYPE,
        )).scalars()
    }
    wrote = 0
    for draft in drafts:
        if (draft.shape.value, draft.start_s, draft.end_s, draft.detector_version) in held:
            continue
        db.add(Finding(
            finding_type=_FINDING_TYPE, provider=raw.provider, provider_activity_id=raw.provider_activity_id,
            shape=draft.shape.value, start_s=draft.start_s, end_s=draft.end_s,
            detector_version=draft.detector_version, numbers=draft.numbers, output_channel=draft.output_channel,
            status="open",
        ))
        wrote += 1
    if wrote:
        db.flush()
    return wrote


class StoredFinding(NamedTuple):
    """One stored finding as a reader names it: its shape and its stretch in elapsed seconds."""

    shape: str
    start_s: int
    end_s: int


def findings_by_raw(db: Session, raw_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[StoredFinding]]:
    """The stored findings of the raw rows ``raw_ids``, by raw id, earliest stretch first: one query, in the
    caller's athlete scope (row-level security), joined on the provider's key as the findings are keyed. A
    recording keeps the findings of the newest detector version stored for it, so a retransform after a
    version change is not read twice. A raw with none is left out."""
    if not raw_ids:
        return {}
    rows = db.execute(
        select(RawActivity.id, Finding.shape, Finding.start_s, Finding.end_s, Finding.detector_version)
        .join(Finding, (Finding.provider == RawActivity.provider)
              & (Finding.provider_activity_id == RawActivity.provider_activity_id))
        .where(RawActivity.id.in_(raw_ids), Finding.finding_type == _FINDING_TYPE)
    ).all()
    newest: dict[uuid.UUID, int] = {}
    for raw_id, *_, version in rows:
        newest[raw_id] = max(version, newest.get(raw_id, version))
    out: dict[uuid.UUID, list[StoredFinding]] = {}
    for raw_id, shape, start_s, end_s, version in rows:
        if version == newest[raw_id]:
            out.setdefault(raw_id, []).append(StoredFinding(shape=shape, start_s=start_s, end_s=end_s))
    return {raw_id: sorted(found, key=lambda f: (f.start_s, f.end_s, f.shape)) for raw_id, found in out.items()}


# --- the operator's scan -------------------------------------------------------------------------------------


def _recordings(db: Session, since: dt.date | None):
    """Every stored device recording with a FIT and a result: ``(raw, result)``, oldest first. The FIT bytes
    are read one recording at a time."""
    query = (
        select(RawActivity.id, ActivityResult.id)
        .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        .where(RawActivity.provider == "garmin", RawActivity.fit_data.is_not(None))
        .order_by(ActivityResult.started_at, ActivityResult.id)
    )
    if since is not None:
        query = query.where(ActivityResult.started_at >= dt.datetime.combine(since, dt.time()))
    for raw_id, result_id in db.execute(query).all():
        yield db.get(RawActivity, raw_id), db.get(ActivityResult, result_id)


class ScanGroup(BaseModel):
    """One cell of the scan's count: recordings of one sport, sensor and output channel, and how many
    findings of one shape they carry (shape None: the cell's recordings scanned)."""

    model_config = _CFG

    sport: str
    sensor: str
    output_channel: str
    shape: str | None
    recordings: int
    findings: int


class LowReadingCell(BaseModel):
    """The low-reading check at 1 s against 5 s bins in one cell (its 60 s floor was measured on 5 s bins):
    recordings it fires on at 1 s, of which also at the bins, and recordings only the bins find."""

    model_config = _CFG

    sport: str
    sensor: str
    output_channel: str
    at_1s: int
    also_at_5s_bins: int
    only_at_5s_bins: int


class NotChecked(BaseModel):
    """Recordings of one sport and sensor a shape could not be checked on, and why: counted, so a shape's
    count of findings is never read as "nothing found" on them."""

    model_config = _CFG

    sport: str
    sensor: str
    shape: str
    reason: str
    recordings: int


#: Why a shape cannot be checked on a recording: the plateau and the sudden change read output (power; no
#: per-second grade-adjusted speed exists), the low reading power or raw speed (``validity/dropout.py``).
_NO_POWER = "no power"
_NO_SECOND_SIGNAL = "no power and no speed"


class ScanReport(BaseModel):
    """What ``traen findings scan`` did: counts only, no key, date or value of any recording."""

    model_config = _CFG

    dry_run: bool
    recordings: int
    unreadable: int
    written: int
    groups: list[ScanGroup]
    low_reading: list[LowReadingCell]
    not_checked: list[NotChecked]

    def render(self) -> str:
        lines = [
            f"scanned {self.recordings} recordings ({self.unreadable} unreadable); "
            + ("dry run: wrote nothing" if self.dry_run else f"wrote {self.written} new findings"),
            "## findings",
            "sport\tsensor\toutput\tshape\trecordings\tfindings",
        ]
        for g in self.groups:
            lines.append(
                f"{g.sport}\t{g.sensor}\t{g.output_channel}\t{g.shape or '(scanned)'}\t{g.recordings}\t{g.findings}"
            )
        lines += [
            "## low reading: 1 s records against 5 s bins (the 60 s floor was measured on 5 s bins)",
            "sport\tsensor\toutput\trecordings at 1 s\talso at 5 s bins\tat 5 s bins only",
        ]
        for c in self.low_reading:
            lines.append(
                f"{c.sport}\t{c.sensor}\t{c.output_channel}\t{c.at_1s}\t{c.also_at_5s_bins}\t{c.only_at_5s_bins}"
            )
        lines += ["## not checked", "sport\tsensor\tshape\tnot checked\trecordings"]
        for n in self.not_checked:
            lines.append(f"{n.sport}\t{n.sensor}\t{n.shape}\tnot checked: {n.reason}\t{n.recordings}")
        return "\n".join(lines)


def scan_findings(db: Session, *, dry_run: bool, since: dt.date | None = None) -> ScanReport:
    """The detector over every stored recording. With ``dry_run`` it writes nothing (it runs on the read-only
    role) and reports counts per sport, sensor, output channel and shape, the low reading at 1 s against 5 s
    bins (both ways), and the recordings each shape could not be checked on."""
    scanned: Counter = Counter()
    with_shape: Counter = Counter()
    found: Counter = Counter()
    at_1s: Counter = Counter()
    at_bins: Counter = Counter()
    bins_only: Counter = Counter()
    not_checked: Counter = Counter()
    total = unreadable = written = 0
    for raw, result in _recordings(db, since):
        total += 1
        try:
            fit = parse_fit(raw.fit_data)
        except ValueError:
            unreadable += 1
            db.expunge(raw)
            continue
        series = series_from_fit(fit, result.sport_type)
        sensor = result.hr_source.value if result.hr_source else "unclassified"
        cell = (result.sport_type.value, sensor, series.output_channel or "none")
        scanned[cell] += 1
        if series.output_channel is None:
            for shape in (FindingShape.START_PLATEAU, FindingShape.SUDDEN_CHANGE):
                not_checked[(cell[0], sensor, shape.value, _NO_POWER)] += 1
            if not any(v is not None for v in series.speed):
                not_checked[(cell[0], sensor, FindingShape.LOW_READING.value, _NO_SECOND_SIGNAL)] += 1
        drafts = detect(series)
        shapes = {d.shape.value for d in drafts}
        for shape in shapes:
            with_shape[(*cell, shape)] += 1
        on_bins = low_reading_on_bins(series)
        if FindingShape.LOW_READING.value in shapes:
            at_1s[cell] += 1
            at_bins[cell] += on_bins
        elif on_bins:
            bins_only[cell] += 1
        for draft in drafts:
            found[(*cell, draft.shape.value)] += 1
        if not dry_run:
            written += record_findings(db, raw, drafts)
        db.expunge(raw)
    groups = [ScanGroup(sport=s, sensor=h, output_channel=o, shape=None, recordings=n, findings=0)
              for (s, h, o), n in sorted(scanned.items())]
    groups += [
        ScanGroup(
            sport=s, sensor=h, output_channel=o, shape=shape, recordings=with_shape[(s, h, o, shape)], findings=n,
        )
        for (s, h, o, shape), n in sorted(found.items())
    ]
    low_reading = [
        LowReadingCell(sport=s, sensor=h, output_channel=o, at_1s=at_1s[cell], also_at_5s_bins=at_bins[cell],
                       only_at_5s_bins=bins_only[cell])
        for cell in sorted(set(at_1s) | set(bins_only))
        for s, h, o in [cell]
    ]
    return ScanReport(
        dry_run=dry_run, recordings=total, unreadable=unreadable, written=written, groups=groups,
        low_reading=low_reading,
        not_checked=[NotChecked(sport=s, sensor=h, shape=shape, reason=why, recordings=n)
                     for (s, h, shape, why), n in sorted(not_checked.items())],
    )
