"""The retransform dry run: what ``traen db retransform`` would change, computed in memory.

A change to how stored activities are scored reaches production only through
``traen db retransform``, which the operator runs after deploy on the owner's go. Before
that, the owner reviews what it would move. This module computes it: every raw activity
in scope is transformed exactly as the retransform transforms it (``SyncService.derive``,
against the anchors and zone sets in force on the activity's own day), and nothing is
written. The caller hands it a session already scoped to one athlete; the CLI
(``traen db retransform --dry-run``) opens that session on a read-only connection, so a
write through it would fail in Postgres rather than land. The plan reads inside
``plan_compare`` (``plan.loader.load_week_file``) use the runtime engine and only read;
against production the design session runs it with a read-only DSN, which covers them too.

Per athlete it reports (session stimulus W3b, the census the doc's HOW names):

- per sport, the summed load before (as stored) and after (as re-derived), with the
  basis mix on each side;
- the HR-based load: load scored on the ``hr`` basis before and after, and the runs'
  ``hr_load_score`` after (the internal load W3b keeps beside a pace-first run);
- CTL (all sports, and runs alone) as of the athlete's today, before and after;
- ``plan_compare``'s run load deltas over the last 8 ISO weeks, before and after, and
  ``plan_compare_skipped``, each week the report could not read with the exception's
  class (a failure is named, never read as "no planned runs");
- the runs' internal–external readings after (``load_basis.run_load_gap``).

W3f (the HR model, decision D6) adds, per athlete:

- the HR model mix after (``hr_load_models_after``: activities per ``HrLoadModel``);
- CTL from the ``hr``-basis sessions alone, before and after;
- ``hr_model_effect``: over the activities the published model scores (an observed
  HRmax exists), their HR load and the athlete's CTL under that model, beside what
  today's LTHR variant would give the same activities. The variant side re-derives those
  activities once more with the HR maxima left out, so W3f's own share of the move is
  visible apart from W3b's.

W4a (the one intensity table, decision D4, which switches the executed band reader)
adds, per athlete:

- ``label_changes``: per sport, the re-derived activities and how many of them change
  their executed label (``session_intent.primary``), counted per ``before->after`` pair
  (``none`` where a row has no label). "Before" is the label as stored, so a row last
  transformed by older code shows every change since, not W4a's alone; the band
  reader's own share is what moves between labels the table reads differently;
- with ``--detail``, ``label_change_detail``: one line per activity whose label changes.

The scope is the retransform's own (``--since``, ``--sport``): what it would mark, plus
what was already queued, which a retransform transforms whatever its scope
(``_raw_ids_in_scope``).

"Before" is the stored rows. "After" replaces each re-derived row's figures with the
in-memory transform; a raw whose transform fails keeps its stored row (a real
retransform leaves it too), and a superseded self-report drops out (a real retransform
deletes its result). A self-report that the retransform's own supersession pass would
retire anew is not predicted: it keeps its row here. The output carries ids, dates and
numbers only.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import Counter
from collections.abc import Iterable

import structlog
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, select
from sqlalchemy.orm import Session, undefer

from traen.analytics.activity_columns import defer_heavy_activity_columns
from traen.analytics.load import compute_load_curve
from traen.analytics.load_basis import run_load_gap
from traen.db.errors import loggable_traceback
from traen.db.models import ActivityResult, RawActivity
from traen.enums import LoadBasis, SportType, load_basis_key
from traen.hr_quality.reads import gap_hr_load
from traen.timezone import athlete_today, utc_bounds_for_local_days
from traen.transformers.base import TransformerResult
from traen.transformers.garmin import PUBLISHED_HR_MODELS, is_trail_run

logger = structlog.get_logger(__name__)

#: How many ISO weeks of ``plan_compare`` run deltas the report carries, ending with
#: the athlete's current week.
PLAN_COMPARE_WEEKS = 8

_CFG = ConfigDict(extra="forbid")


class SportLoadDiff(BaseModel):
    """One sport's summed load, as stored and as re-derived."""

    model_config = _CFG
    sport: str
    sessions_before: int
    sessions_after: int
    load_before: float
    load_after: float
    #: Summed load per ``load_basis`` value (``not_derived`` for a NULL basis).
    basis_before: dict[str, float]
    basis_after: dict[str, float]


class RunCompareDelta(BaseModel):
    """One planned run's ``plan_compare`` load delta, as stored and as re-derived."""

    model_config = _CFG
    iso_week: str
    session_id: str | None
    planned: float | None
    actual_before: float | None
    actual_after: float | None
    basis_before: str | None
    basis_after: str | None
    delta_before: float | None
    delta_after: float | None


class ActivityChange(BaseModel):
    """One activity whose load or basis the retransform would change."""

    model_config = _CFG
    raw_activity_id: str
    started_at: dt.datetime
    sport: str
    load_before: float | None
    load_after: float | None
    basis_before: str | None
    basis_after: str | None
    hr_load_after: float | None
    hr_load_model_after: str | None


class SportLabelChanges(BaseModel):
    """One sport's executed labels: how many re-derived activities change label, and how (W4a)."""

    model_config = _CFG
    sport: str
    derived: int = Field(description="re-derived activities of this sport")
    changed: int = Field(description="of them, those whose executed label changes")
    #: ``"<before>-><after>"`` -> activities, for the changed ones only.
    pairs: dict[str, int]


class LabelChange(BaseModel):
    """One activity whose executed label the retransform would change (W4a)."""

    model_config = _CFG
    raw_activity_id: str
    started_at: dt.datetime
    sport: str
    label_before: str
    label_after: str
    label_source_after: str | None


class HrModelEffect(BaseModel):
    """W3f's own share of the reload: the activities the published HR model scores, under
    that model and under today's LTHR variant (the same activities, HR maxima left out)."""

    model_config = _CFG
    activities: int = Field(description="re-derived activities scored on the published model")
    hr_load_published: float = Field(description="their HR figures summed, published model")
    hr_load_variant: float = Field(description="their HR figures summed, today's LTHR variant")
    ctl_published: float | None = Field(description="the athlete's CTL after, as re-derived")
    ctl_variant: float | None = Field(description="the athlete's CTL after, had those activities kept the variant")


class RetransformDryRun(BaseModel):
    """One athlete's reload diff: what the retransform would move, before it runs."""

    model_config = _CFG
    as_of: dt.date
    since: dt.date | None
    #: The one sport the scope was limited to (``--sport``); None: every sport.
    sport: str | None = None
    raws_in_scope: int
    derived: int = Field(
        description="raws re-derived in full: the transform, and for a row the published HR model scores, its variant"
    )
    failed: int = Field(
        description="raws whose reads, transform or variant raised: each is logged, keeps its stored row, and the"
        " census goes on"
    )
    superseded: int = Field(description="self-reports the transform drops as superseded, as a retransform deletes them")
    changed_activities: int
    per_sport: list[SportLoadDiff]
    hr_basis_load_before: float = Field(description="summed load scored on the hr basis, as stored")
    hr_basis_load_after: float = Field(description="summed load scored on the hr basis, re-derived")
    run_hr_load_after: float = Field(description="runs' hr_load_score summed, re-derived (the internal load)")
    hr_basis_ctl_before: float | None = Field(description="CTL from the hr-basis sessions alone, as stored")
    hr_basis_ctl_after: float | None = Field(description="CTL from the hr-basis sessions alone, re-derived")
    #: Re-derived activities with an HR figure, per ``HrLoadModel`` value.
    hr_load_models_after: dict[str, int]
    hr_model_effect: HrModelEffect
    ctl_before: float | None
    ctl_after: float | None
    run_ctl_before: float | None
    run_ctl_after: float | None
    #: Runs per ``run_load_gap`` reading, re-derived (``none`` = no reading).
    run_load_gap_readings: dict[str, int]
    plan_compare_run_deltas: list[RunCompareDelta]
    #: The weeks ``plan_compare`` could not read, each with the exception's class; empty
    #: when every week read. A week without a plan is not skipped: its report is empty.
    plan_compare_skipped: dict[str, str] = Field(default_factory=dict)
    #: Executed label changes per sport (W4a), sports in name order.
    label_changes: list[SportLabelChanges]
    #: Per-activity changes, only when the caller asks for the detail.
    changes: list[ActivityChange] | None = None
    #: Per-activity label changes (W4a), only when the caller asks for the detail.
    label_change_detail: list[LabelChange] | None = None


def _sum_by_basis(rows: Iterable[ActivityResult]) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in rows:
        if row.load_score is None:
            continue
        key = load_basis_key(row.load_basis)
        out[key] = round(out.get(key, 0.0) + float(row.load_score), 1)
    return dict(sorted(out.items()))


def _label(intent: dict | None) -> str:
    """An executed label as the census counts it: ``session_intent.primary``, or ``none``."""
    return str((intent or {}).get("primary") or "none")


def _label_changes(
    stored_by_raw: dict[uuid.UUID, ActivityResult],
    after_by_raw: dict[uuid.UUID, ActivityResult | None],
    intent_after_by_raw: dict[uuid.UUID, dict | None],
) -> tuple[list[SportLabelChanges], list[LabelChange]]:
    derived: Counter[str] = Counter()
    pairs: dict[str, Counter[str]] = {}
    detail: list[LabelChange] = []
    for raw_id, new in after_by_raw.items():
        if new is None:
            continue  # superseded: no label after
        sport = new.sport_type.value
        derived[sport] += 1
        old = stored_by_raw.get(raw_id)
        before = _label(old.session_intent if old is not None else None)
        intent = intent_after_by_raw.get(raw_id)
        after = _label(intent)
        if before == after:
            continue
        pairs.setdefault(sport, Counter())[f"{before}->{after}"] += 1
        detail.append(
            LabelChange(
                raw_activity_id=str(raw_id),
                started_at=new.started_at,
                sport=sport,
                label_before=before,
                label_after=after,
                label_source_after=(intent or {}).get("label_source"),
            )
        )
    detail.sort(key=lambda c: c.started_at)
    summary = [
        SportLabelChanges(
            sport=sport,
            derived=derived[sport],
            changed=sum(pairs.get(sport, Counter()).values()),
            pairs=dict(sorted(pairs.get(sport, Counter()).items())),
        )
        for sport in sorted(derived)
    ]
    return summary, detail


def _loads(rows: Iterable[ActivityResult]) -> float:
    return round(sum(float(r.load_score or 0.0) for r in rows), 1)


def _ctl(rows: list[ActivityResult], as_of: dt.date, sport: SportType | None = None) -> float | None:
    (point,) = compute_load_curve(rows, as_of, lookback_days=1, sport=sport)
    return point.ctl


#: The transform-input keys that carry an observed HRmax; without them the transformer
#: falls back to today's LTHR variant (``garmin.hr_load_model``).
_HR_MAX_KEYS = ("max_hr_bike", "max_hr_run")


def _hr_figure(row: ActivityResult) -> float | None:
    """The row's HR figure: a run's ``hr_load_score``, or the load of a row on the hr basis."""
    if row.hr_load_score is not None:
        return row.hr_load_score
    return row.load_score if row.load_basis == LoadBasis.HR else None


def _with_variant(row: ActivityResult, variant: TransformerResult) -> ActivityResult:
    """``row`` with the variant's load figures — transient, never added to the session."""
    return ActivityResult(
        id=row.id,
        raw_activity_id=row.raw_activity_id,
        sport_type=row.sport_type,
        started_at=row.started_at,
        duration_minutes=row.duration_minutes,
        load_score=variant.load_score,
        load_basis=variant.load_basis,
        hr_load_score=variant.hr_load_score,
        hr_load_model=variant.hr_load_model,
        data_tier=row.data_tier,
        generated_by="dry_run",
    )


def _after_row(stored: ActivityResult | None, raw: RawActivity, tr: TransformerResult) -> ActivityResult:
    """A TRANSIENT result carrying the re-derived figures — never added to the session."""
    return ActivityResult(
        id=stored.id if stored is not None else uuid.uuid4(),
        raw_activity_id=raw.id,
        sport_type=tr.sport_type,
        started_at=tr.started_at,
        duration_minutes=tr.duration_minutes,
        load_score=tr.load_score,
        load_basis=tr.load_basis,
        hr_load_score=tr.hr_load_score,
        hr_load_model=tr.hr_load_model,
        # the load gap reads the measured-only HR load under a correction (WP47; `hr_quality.reads`)
        anomalies=tr.anomalies,
        hr_layer=tr.hr_layer,
        data_tier=tr.data_tier,
        generated_by="dry_run",
    )


def scoped_raw_ids(since: dt.date | None, sport: SportType | None = None) -> Select | None:
    """The raws one scope selects, as a query of their ids; None for no scope (every raw).
    The real run marks them (``commands.db.mark_unprocessed``) and the dry run re-derives
    them, with the queue, so the two cannot select differently.

    ``since`` is a day on the ATHLETE'S calendar — `--since <declaration date>`
    must select exactly the activities the declaration covers, and the transform
    resolves each one's anchors as of its own athlete-local day (audit §2.1).
    The cutoff is therefore that day's local midnight in UTC, not UTC midnight:
    a 00:30 local session on the `--since` date is 22:30 UTC the day before and
    would otherwise be left with its old, pre-declaration anchors.

    ``sport`` selects by the STORED result's sport, so a raw with no result is in no
    sport's scope; one that failed to transform is still queued, and a run takes the queue.
    """
    if since is None and sport is None:
        return None
    ids = select(ActivityResult.raw_activity_id)
    if since is not None:
        cutoff, _ = utc_bounds_for_local_days(since, since)
        ids = ids.where(ActivityResult.started_at >= cutoff)
    if sport is not None:
        ids = ids.where(ActivityResult.sport_type == sport)
    return ids


def _raw_ids_in_scope(db: Session, since: dt.date | None, sport: SportType | None = None) -> list[uuid.UUID]:
    """The raws ``traen db retransform`` would re-derive: those it marks (every raw, or
    those :func:`scoped_raw_ids` selects for ``--since`` and ``--sport``) plus any
    raw already queued, whatever its sport or day: the run transforms the whole queue."""
    query = select(RawActivity.id)
    if (marked := scoped_raw_ids(since, sport)) is not None:
        query = query.where(RawActivity.id.in_(marked) | (RawActivity.processed == False))  # noqa: E712
    return list(db.execute(query.order_by(RawActivity.id)).scalars())


def _run_compare_deltas(
    db: Session, as_of: dt.date, after_by_result_id: dict[str, ActivityResult]
) -> tuple[list[RunCompareDelta], dict[str, str]]:
    """``plan_compare``'s run load deltas over the last ``PLAN_COMPARE_WEEKS`` weeks,
    read through the real report (as stored), with each matched run's re-derived load;
    and the weeks it could not read, each with the exception's class.

    A week without a plan does not raise (its report is simply empty), so a skipped
    week is always unexpected, and it is named rather than dropped. A database error
    leaves the transaction aborted, so every later week is skipped too, and the
    session's commit says nothing; without the names, the census would print an
    empty list that reads as "no planned runs" (the phase 2 review, P2-08)."""
    from traen.analytics.session_analysis.builtin_reads import plan_compare
    from traen.plan.dates import iso_week_of, iso_weeks_back

    out: list[RunCompareDelta] = []
    skipped: dict[str, str] = {}
    for week in iso_weeks_back(iso_week_of(as_of), PLAN_COMPARE_WEEKS):
        try:
            report = plan_compare(db, iso_week=week, as_of=as_of.isoformat())
        except Exception as exc:
            logger.warning("dry_run_plan_compare_skipped", iso_week=week, exc_info=True)
            skipped[week] = type(exc).__name__
            continue
        for session in report.get("sessions") or []:
            if session.get("sport") != SportType.RUN.value:
                continue
            load = next((d for d in session.get("deltas") or [] if d.get("metric") == "load"), None)
            if load is None or load.get("actual") is None:
                continue
            planned = load.get("planned")
            after = after_by_result_id.get(session.get("matched_activity_id") or "")
            actual_after = round(after.load_score, 1) if after is not None and after.load_score is not None else None
            out.append(
                RunCompareDelta(
                    iso_week=week,
                    session_id=session.get("session_id"),
                    planned=planned,
                    actual_before=load.get("actual"),
                    actual_after=actual_after,
                    basis_before=load.get("actual_basis"),
                    basis_after=after.load_basis.value if after is not None and after.load_basis else None,
                    delta_before=load.get("delta"),
                    delta_after=(
                        round(actual_after - planned, 1) if actual_after is not None and planned is not None else None
                    ),
                )
            )
    return out, skipped


def retransform_dry_run(
    db: Session, *, since: dt.date | None = None, sport: SportType | None = None, detail: bool = False
) -> RetransformDryRun:
    """One athlete's reload diff, computed in memory. Writes nothing; see the module."""
    from traen.sync.service import SyncService
    from traen.sync.transform import FitParseError

    as_of = athlete_today()
    stored = list(db.execute(select(ActivityResult).options(*defer_heavy_activity_columns())).scalars())
    stored_by_raw = {row.raw_activity_id: row for row in stored}
    after_by_raw: dict[uuid.UUID, ActivityResult | None] = {}
    trail_raws: set[uuid.UUID] = set()
    #: Rows the published HR model scored, re-derived on today's LTHR variant (W3f).
    variant_by_raw: dict[uuid.UUID, ActivityResult] = {}
    #: The re-derived ``session_intent`` per raw (W4a's label census).
    intent_after_by_raw: dict[uuid.UUID, dict | None] = {}

    service = SyncService(db)
    raw_ids = _raw_ids_in_scope(db, since, sport)
    derived = failed = superseded = 0
    for raw_id in raw_ids:
        # One raw, FIT bytes included, at a time: memory is bounded by one activity
        # (the retransform's own rule), and the row leaves the session after.
        raw = db.execute(
            select(RawActivity).where(RawActivity.id == raw_id).options(undefer(RawActivity.fit_data))
        ).scalar_one()
        try:
            # A savepoint per raw (allowed in a read-only transaction): a database error in one
            # raw's reads aborts only it, and is counted below like any other failure.
            with db.begin_nested():
                metrics, zone_sets = service.transform_inputs_for(raw)
                tr = service.derive(raw, metrics, zone_sets)
                variant = None
                if tr is not None and tr.hr_load_model in PUBLISHED_HR_MODELS:
                    without_hr_max = {k: v for k, v in metrics.items() if k not in _HR_MAX_KEYS}
                    variant = service.derive(raw, without_hr_max, zone_sets)
        except FitParseError:
            failed += 1
        except Exception as exc:
            logger.warning("dry_run_transform_failed", raw_activity_id=str(raw_id), exc_info=loggable_traceback(exc))
            failed += 1
        else:
            if tr is None:
                superseded += 1
                after_by_raw[raw_id] = None
            else:
                derived += 1
                after_by_raw[raw_id] = _after_row(stored_by_raw.get(raw_id), raw, tr)
                intent_after_by_raw[raw_id] = tr.session_intent
                if variant is not None:
                    variant_by_raw[raw_id] = _with_variant(after_by_raw[raw_id], variant)
                if raw.provider == "garmin" and is_trail_run(raw.raw_data):
                    trail_raws.add(raw_id)
        db.expunge(raw)

    after: list[ActivityResult] = []
    for raw_id in {*stored_by_raw, *after_by_raw}:
        if raw_id in after_by_raw:
            row = after_by_raw[raw_id]
            if row is not None:
                after.append(row)
        else:
            after.append(stored_by_raw[raw_id])

    changes = [
        ActivityChange(
            raw_activity_id=str(raw_id),
            started_at=new.started_at,
            sport=new.sport_type.value,
            load_before=old.load_score if old is not None else None,
            load_after=new.load_score,
            basis_before=old.load_basis.value if old is not None and old.load_basis else None,
            basis_after=new.load_basis.value if new.load_basis else None,
            hr_load_after=new.hr_load_score,
            hr_load_model_after=new.hr_load_model.value if new.hr_load_model else None,
        )
        for raw_id, new in after_by_raw.items()
        if new is not None
        and (
            (old := stored_by_raw.get(raw_id)) is None
            or old.load_score != new.load_score
            or old.load_basis != new.load_basis
        )
    ]
    changes.sort(key=lambda c: c.started_at)

    sports = sorted({r.sport_type.value for r in [*stored, *after]})
    per_sport = [
        SportLoadDiff(
            sport=sport,
            sessions_before=len(b := [r for r in stored if r.sport_type.value == sport]),
            sessions_after=len(a := [r for r in after if r.sport_type.value == sport]),
            load_before=_loads(b),
            load_after=_loads(a),
            basis_before=_sum_by_basis(b),
            basis_after=_sum_by_basis(a),
        )
        for sport in sports
    ]
    readings: Counter[str] = Counter()
    for row in after:
        if row.sport_type != SportType.RUN:
            continue
        gap = run_load_gap(
            sport_type=row.sport_type,
            load_basis=row.load_basis,
            load_score=row.load_score,
            hr_load_score=gap_hr_load(row),  # measured seconds only under a correction (WP47)
            trail=row.raw_activity_id in trail_raws,
        )
        readings[gap.reading if gap is not None else "none"] += 1

    hr_models = Counter(
        r.hr_load_model.value for r in after if r.hr_load_model is not None and r.raw_activity_id in after_by_raw
    )
    after_variant = [variant_by_raw.get(r.raw_activity_id, r) for r in after]
    published_rows = [r for r in after if r.raw_activity_id in variant_by_raw]
    ctl_after = _ctl(after, as_of)
    hr_model_effect = HrModelEffect(
        activities=len(published_rows),
        hr_load_published=round(sum(_hr_figure(r) or 0.0 for r in published_rows), 1),
        hr_load_variant=round(sum(_hr_figure(r) or 0.0 for r in variant_by_raw.values()), 1),
        ctl_published=ctl_after,
        ctl_variant=_ctl(after_variant, as_of) if variant_by_raw else ctl_after,
    )

    label_changes, label_change_detail = _label_changes(stored_by_raw, after_by_raw, intent_after_by_raw)

    report = RetransformDryRun(
        as_of=as_of,
        since=since,
        sport=sport.value if sport is not None else None,
        raws_in_scope=len(raw_ids),
        derived=derived,
        failed=failed,
        superseded=superseded,
        changed_activities=len(changes),
        per_sport=per_sport,
        hr_basis_load_before=_loads(r for r in stored if r.load_basis == LoadBasis.HR),
        hr_basis_load_after=_loads(r for r in after if r.load_basis == LoadBasis.HR),
        run_hr_load_after=round(
            sum(float(r.hr_load_score or 0.0) for r in after if r.sport_type == SportType.RUN), 1
        ),
        ctl_before=_ctl(stored, as_of),
        ctl_after=ctl_after,
        run_ctl_before=_ctl(stored, as_of, SportType.RUN),
        run_ctl_after=_ctl(after, as_of, SportType.RUN),
        hr_basis_ctl_before=_ctl([r for r in stored if r.load_basis == LoadBasis.HR], as_of),
        hr_basis_ctl_after=_ctl([r for r in after if r.load_basis == LoadBasis.HR], as_of),
        hr_load_models_after=dict(sorted(hr_models.items())),
        hr_model_effect=hr_model_effect,
        run_load_gap_readings=dict(sorted(readings.items())),
        plan_compare_run_deltas=[],
        label_changes=label_changes,
        changes=changes if detail else None,
        label_change_detail=label_change_detail if detail else None,
    )
    # Last: a database error in plan_compare aborts the transaction for any read after it.
    deltas, skipped = _run_compare_deltas(db, as_of, {str(r.id): r for r in after if r is not None})
    return report.model_copy(update={"plan_compare_run_deltas": deltas, "plan_compare_skipped": skipped})
