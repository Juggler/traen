"""Findings and corrections in the store: the transform's reads, apply and undo, and the operator's two
measuring commands (WP47 PR 1).

The pattern (D114, D115): code detects, a model job evaluates (PR 2), code corrects with an undo. This module
is the part with no model, and **nothing here applies by itself**: :func:`apply_correction` and
:func:`withdraw_correction` are called by the operator's command (``traen corrections``) and the tests only
(``tests/traen/hr_quality/test_nothing_applies_by_itself.py``).

- :func:`layer_input` and :func:`record_findings`: the transform's read of the standing corrections and its
  write of the detector's findings (``SyncService``), under the raw's lock.
- :func:`apply_correction` / :func:`withdraw_correction`: store the correction (or stamp it withdrawn, never
  delete it), then retransform that one recording as a flag does (``traen.sync.activity_flags._apply``):
  the row is stamped with ``hr_not_measured`` first, so the thresholds its own transform reads already see the
  correction, and an apply then an undo lands exactly where it began.
- :func:`scan_findings` (``traen findings scan``): the detector over every stored recording; ``dry_run``
  writes nothing and reports counts only.
- :func:`measure_estimate` (``traen corrections holdout``): the estimate's error on clean recordings, by hiding
  a start stretch and comparing; read-only, numbers only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.hr_quality_models import Correction, Finding
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.hr_quality.detector import FindingDraft, FindingShape, detect, low_reading_on_bins
from traen.hr_quality.estimate import (
    DriftEstimateParams,
    EstimateParams,
    EstimateRefusal,
    fit_drift_estimate,
    fit_estimate,
)
from traen.hr_quality.holdout import (
    EXCLUDED_NOT_RUN_OR_RIDE,
    EXCLUDED_UNREADABLE,
    HoldoutCase,
    HoldoutReport,
    consider,
    summarize,
)
from traen.hr_quality.layer import (
    HR_NOT_MEASURED,
    CorrectionAuthor,
    CorrectionMethod,
    HrCorrectionSpec,
    HrLayerInput,
    HrLayerSummary,
)
from traen.hr_quality.series import series_from_fit
from traen.transformers.fit_parser import parse_fit

_CFG = ConfigDict(extra="forbid")
_CHANNEL = "heart_rate"
_FINDING_TYPE = "hr_stretch"


# --- the transform's reads and writes ------------------------------------------------------------------


def _standing(db: Session, provider: str, key: str) -> list[Correction]:
    return list(db.execute(
        select(Correction).where(
            Correction.provider == provider,
            Correction.provider_activity_id == key,
            Correction.channel == _CHANNEL,
            Correction.withdrawn_at.is_(None),
        ).order_by(Correction.start_s)
    ).scalars())


#: Each estimate's stored parameters.
_PARAMS = {
    CorrectionMethod.ESTIMATE_SAME_OUTPUT: EstimateParams,
    CorrectionMethod.ESTIMATE_DRIFT_AWARE: DriftEstimateParams,
}
#: Each estimate's fit.
_FITS = {
    CorrectionMethod.ESTIMATE_SAME_OUTPUT: fit_estimate,
    CorrectionMethod.ESTIMATE_DRIFT_AWARE: fit_drift_estimate,
}


def _spec(row: Correction) -> HrCorrectionSpec:
    method = CorrectionMethod(row.method)
    return HrCorrectionSpec(
        start_s=row.start_s,
        end_s=row.end_s,
        method=method,
        params=_PARAMS[method].model_validate(row.params) if row.params is not None else None,
    )


def layer_input(db: Session, raw: RawActivity) -> HrLayerInput | None:
    """The recording's standing heart-rate corrections as the transform lays them, with the athlete's reported
    session RPE (the load's rung below the 80 % floor), or None when it has none: the one read every transform
    of the recording makes, so no transform can drop a correction."""
    rows = _standing(db, raw.provider, raw.provider_activity_id)
    if not rows:
        return None
    from traen.db.scoped import session_reports_by_raw_id

    report = session_reports_by_raw_id(db, [raw.id]).get(raw.id)
    rpe = getattr(report, "session_rpe", None)
    return HrLayerInput(corrections=[_spec(row) for row in rows], reported_rpe=float(rpe) if rpe is not None else None)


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


# --- apply and undo --------------------------------------------------------------------------------------


class CorrectionError(ValueError):
    """The request cannot be carried out as asked. Nothing was written."""


class CorrectionRequest(BaseModel):
    """One correction to apply: the activity, the stretch ``[start_s, end_s)`` in elapsed seconds, the method,
    who made it, and the finding it answers, if any."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    #: The ``activity_key`` (``traen tool recent_activities`` lists it), or an id prefix.
    activity: str = Field(min_length=1)
    start_s: int = Field(ge=0)
    end_s: int = Field(gt=0)
    method: CorrectionMethod
    made_by: CorrectionAuthor
    finding_id: uuid.UUID | None = None


class WithdrawRequest(BaseModel):
    """Undo: the standing correction's id and why."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    correction_id: uuid.UUID
    reason: str = Field(min_length=1, max_length=500)


class CorrectionView(BaseModel):
    """One correction as the operator reads it. Instants in UTC."""

    model_config = _CFG

    id: uuid.UUID
    activity_key: str
    channel: str
    start_s: int
    end_s: int
    method: CorrectionMethod
    made_by: CorrectionAuthor
    finding_id: uuid.UUID | None
    made_at: dt.datetime
    withdrawn_at: dt.datetime | None
    withdraw_reason: str | None


class CorrectionOutcome(BaseModel):
    """What an apply or an undo did: the correction, and the recording's layer and anomalies after its one
    retransform (no layer once nothing stands)."""

    model_config = _CFG

    correction: CorrectionView
    hr_layer: HrLayerSummary | None
    anomalies: list[str]


def _view(row: Correction) -> CorrectionView:
    return CorrectionView(
        id=row.id, activity_key=row.provider_activity_id, channel=row.channel, start_s=row.start_s,
        end_s=row.end_s, method=CorrectionMethod(row.method), made_by=CorrectionAuthor(row.made_by),
        finding_id=row.finding_id, made_at=row.made_at, withdrawn_at=row.withdrawn_at,
        withdraw_reason=row.withdraw_reason,
    )


def _lock(db: Session, raw: RawActivity) -> None:
    """The raw's row lock, the one a transform takes: an apply, an undo and a transform of one recording queue
    behind each other, so none reads the corrections another is changing."""
    db.execute(select(RawActivity.id).where(RawActivity.id == raw.id).with_for_update())


def _raw_for(db: Session, handle: str) -> tuple[RawActivity, ActivityResult]:
    from traen.analytics.activity_view import resolve_activity

    result = resolve_activity(db, handle)
    if result is None:
        raise CorrectionError(
            f"activity {handle!r} not found, ambiguous, or without a result: pass the activity_key "
            "`traen tool recent_activities` lists"
        )
    return db.get(RawActivity, result.raw_activity_id), result


def _stamp(db: Session, raw: RawActivity, *, live: bool) -> None:
    """Write the correction's state into the recording's current row before its retransform, as a flag does
    (``activity_flags._stamp`` says why): the thresholds the transform resolves first then already see it."""
    current = db.execute(
        select(ActivityResult).where(ActivityResult.raw_activity_id == raw.id)
    ).scalar_one_or_none()
    if current is None:
        return
    codes = [code for code in current.anomalies or [] if code != HR_NOT_MEASURED]
    current.anomalies = [*codes, HR_NOT_MEASURED] if live else (codes or None)
    db.flush()


def _retransform(db: Session, raw: RawActivity) -> ActivityResult | None:
    """The one recording, transformed again against thresholds that see the change.

    Unlike a flag, a correction changes the stored stream (its heart rate is measured seconds only), and the
    provisional LTHR's 20-minute windows read that stream. So after the first pass, whose thresholds were
    resolved over the row as it stood (stamped, but with the old stream), the recording is transformed once
    more over its new rows: an undo then scores it against exactly the thresholds it had before the apply
    (``tests/traen/hr_quality/test_corrections_rescore.py``).
    """
    from traen.memo import memo_suspended
    from traen.sync.service import SyncService

    live = bool(_standing(db, raw.provider, raw.provider_activity_id))
    with memo_suspended():
        _stamp(db, raw, live=live)
        SyncService(db, match_plan=True).transform_one(raw)
        return SyncService(db, match_plan=True).transform_one(raw)


def _outcome(row: Correction, activity: ActivityResult | None) -> CorrectionOutcome:
    layer = activity.hr_layer if activity is not None else None
    return CorrectionOutcome(
        correction=_view(row),
        hr_layer=HrLayerSummary.model_validate(layer) if layer is not None else None,
        anomalies=list(activity.anomalies or []) if activity is not None else [],
    )


def apply_correction(db: Session, request: CorrectionRequest) -> CorrectionOutcome:
    """Store one correction and retransform its recording at once. Refuses a stretch that overlaps a standing
    correction of the channel, a finding of another recording, and an estimate the method refuses (the
    refusal names ``no_reading``, the method that remains). Does not commit."""
    if request.end_s <= request.start_s:
        raise CorrectionError("the stretch is [start_s, end_s) with start_s < end_s")
    raw, result = _raw_for(db, request.activity)
    _lock(db, raw)
    for standing in _standing(db, raw.provider, raw.provider_activity_id):
        if request.start_s < standing.end_s and standing.start_s < request.end_s:
            raise CorrectionError(
                f"[{request.start_s}, {request.end_s}) would overlap the standing correction "
                f"[{standing.start_s}, {standing.end_s}) ({standing.id}): withdraw it first"
            )
    finding = None
    if request.finding_id is not None:
        finding = db.get(Finding, request.finding_id)
        theirs = None if finding is None else (finding.provider, finding.provider_activity_id)
        if theirs != (raw.provider, raw.provider_activity_id):
            raise CorrectionError(f"finding {request.finding_id} is not one of this recording's")
    params = None
    if request.method.is_estimate:
        if not raw.fit_data:
            raise CorrectionError("this recording has no FIT to estimate from: apply method no_reading instead")
        series = series_from_fit(parse_fit(raw.fit_data), result.sport_type)
        fitted = _FITS[request.method](
            series,
            start_s=request.start_s,
            end_s=request.end_s,
            structure=(result.session_intent or {}).get("structure"),
            low_reading=finding is not None and finding.shape == FindingShape.LOW_READING.value,
        )
        if isinstance(fitted, EstimateRefusal):
            raise CorrectionError(
                f"the estimate refuses this stretch ({fitted.reason.value}): apply method "
                f"{fitted.fallback_method.value} instead"
            )
        params = fitted.model_dump(mode="json")
    row = Correction(
        provider=raw.provider, provider_activity_id=raw.provider_activity_id, channel=_CHANNEL,
        start_s=request.start_s, end_s=request.end_s, method=request.method.value, params=params,
        made_by=request.made_by.value, finding_id=request.finding_id,
    )
    db.add(row)
    if finding is not None:
        finding.status, finding.status_at = "corrected", func.now()
    db.flush()
    activity = _retransform(db, raw)
    db.refresh(row)
    return _outcome(row, activity)


def withdraw_correction(db: Session, request: WithdrawRequest) -> CorrectionOutcome:
    """Undo: stamp the standing correction withdrawn with its reason (the row stays), reopen the finding it
    answered, and retransform its recording at once. Does not commit.

    Only this recording is retransformed, as with a flag. If the correction moved a provisional LTHR, another
    recording retransformed while it stood (a sync, a later apply) was scored against the moved value and keeps
    that period's scores until its own next retransform (``traen db retransform --since <its day>``)."""
    row = db.get(Correction, request.correction_id)
    if row is None:
        raise CorrectionError(f"no correction {request.correction_id} (`traen corrections list` lists them)")
    raw = db.execute(
        select(RawActivity).where(
            RawActivity.provider == row.provider, RawActivity.provider_activity_id == row.provider_activity_id,
        )
    ).scalar_one_or_none()
    if raw is not None:
        _lock(db, raw)
    row = db.execute(
        select(Correction)
        .where(Correction.id == request.correction_id, Correction.withdrawn_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is None:
        raise CorrectionError(f"correction {request.correction_id} is already withdrawn")
    row.withdrawn_at, row.withdraw_reason = func.now(), request.reason
    if row.finding_id is not None and (finding := db.get(Finding, row.finding_id)) is not None:
        answered = db.execute(select(func.count()).select_from(Correction).where(
            Correction.finding_id == finding.id, Correction.withdrawn_at.is_(None), Correction.id != row.id,
        )).scalar_one()
        if not answered:
            finding.status, finding.status_at = "open", func.now()
    db.flush()
    activity = _retransform(db, raw) if raw is not None else None
    db.refresh(row)
    return _outcome(row, activity)


def list_corrections(db: Session, *, include_withdrawn: bool = False) -> list[CorrectionView]:
    """The corrections, newest first: the standing ones, or with ``include_withdrawn`` every one ever made."""
    query = select(Correction).order_by(Correction.made_at.desc(), Correction.id.desc())
    if not include_withdrawn:
        query = query.where(Correction.withdrawn_at.is_(None))
    return [_view(row) for row in db.execute(query).scalars()]


# --- the operator's two measuring commands ---------------------------------------------------------------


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


def measure_estimate(db: Session, *, hidden_s: int = 900, since: dt.date | None = None) -> HoldoutReport:
    """Hide the first ``hidden_s`` of every usable recording, estimate it by each method the way a correction
    would, and compare with what was measured, in each of ``holdout``'s views. Every recording left out is
    counted by its reason (``holdout.consider`` decides the rest after the sport and the FIT). Read-only."""
    cases: list[HoldoutCase] = []
    excluded: Counter = Counter()
    for raw, result in _recordings(db, since):
        if result.sport_type not in (SportType.RUN, SportType.BIKE):
            excluded[EXCLUDED_NOT_RUN_OR_RIDE] += 1
            db.expunge(raw)
            continue
        try:
            series = series_from_fit(parse_fit(raw.fit_data), result.sport_type)
        except ValueError:
            excluded[EXCLUDED_UNREADABLE] += 1
            continue
        finally:
            db.expunge(raw)
        temp = (result.weather or {}).get("temp_c") if isinstance(result.weather, dict) else None
        case = consider(
            series, sport=result.sport_type.value, structure=(result.session_intent or {}).get("structure"),
            hidden_s=hidden_s, temp_c=float(temp) if isinstance(temp, (int, float)) else None,
        )
        if isinstance(case, HoldoutCase):
            cases.append(case)
        else:
            excluded[case.reason] += 1
    return summarize(cases, hidden_s=hidden_s, excluded=dict(excluded))
