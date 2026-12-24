"""Garmin sync service — synchronous pull → normalize → transform over Postgres.

One entry point (`sync`): an explicit `days` window when given, otherwise from the
last sync date (or a 180-day default on a first-ever run). FIT files are always
downloaded for the activities the window lists and the store lacks
(`fetch.sync_activities`).

``SyncService`` is the orchestrator: the sync's three windows and its ``SyncRun`` row, the
transform loop (its start order, its savepoints, and the supersession verdicts that wait for its
end), the raw row's lock, the per-day memo of the transformer's inputs, and the order of one raw's
steps (:meth:`SyncService._transform_raw`). Each step is a module of plain functions that take what
they need:

- :mod:`traen.sync.fetch` — list the activities, fetch their FIT, detail and weather, upsert the
  raw rows; the wellness range;
- :mod:`traen.sync.transform` — derive one raw's result and write it;
- :mod:`traen.sync.plan_match` — the planned session an activity executed, and its adherence, under
  the week lock a plan write takes (``plan_match.lock_plan_week``);
- :mod:`traen.sync.strength_capture` — the athlete's set log and words carried onto a recording;
- :mod:`traen.sync.supersede` — the self-reports a recording retires (the rule itself:
  :mod:`traen.sync.supersession`);
- :mod:`traen.sync.session_reports` — the post-session record and the kept set log that follow
  the row.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta, tzinfo

import structlog
from sqlalchemy import select, update
from sqlalchemy.orm import Session, undefer

from traen.analytics.ability_curve import AbilityCurve
from traen.analytics.ability_outings import read_outings, settled_ftp
from traen.analytics.commitment_match import attribute_activities
from traen.analytics.sync_health import last_sync
from traen.analytics.wellness_view import observed_resting_hr
from traen.analytics.zones_view import build_threshold_dict, get_current_training_zones, scoring_horizon
from traen.config import get_settings
from traen.db.context import current_athlete_id
from traen.db.errors import error_fields, failure_text, loggable_traceback, safe_text
from traen.db.identity import Athlete
from traen.db.models import ActivityResult, RawActivity, SyncRun
from traen.enums import SportType
from traen.sync.fetch import activity_date, sync_activities, sync_wellness_range
from traen.sync.plan_match import keep_preset_link, lock_plan_week, match_and_score_adherence, self_report_day
from traen.sync.session_reports import pick_up_detached_report
from traen.sync.strength_capture import restore_superseded_strength_capture
from traen.sync.supersede import supersede_overlapping_manual
from traen.sync.transform import FitParseError, delete_results_for_raw, derive_with_fit, write_result
from traen.sync.wellness import WELLNESS_MAX_PULL_DAYS, oldest_vendor_gap
from traen.timezone import athlete_day, athlete_today, athlete_zone
from traen.transformers.base import TransformerResult
from traen.transformers.garmin import GarminTransformer, parse_start_time_gmt, sport_of_type
from traen.transformers.manual import ManualTransformer

logger = structlog.get_logger(__name__)

DEFAULT_PULL_DAYS = 180  # first-ever sync window
TRANSFORM_BATCH_SIZE = 25  # raws loaded per query; each one's transform commits on its own

#: The columns :func:`in_start_order` reads: the first five of each row it is handed, in this order
#: (a caller may select more after them). The transform pass and the retransform dry run
#: (``traen.sync.retransform_dry_run``) both select them, so the two run their raws in one order.
START_ORDER_COLUMNS = (
    RawActivity.id,
    RawActivity.provider,
    RawActivity.raw_data["startTimeGMT"].as_string(),
    RawActivity.raw_data["date"].as_string(),
    RawActivity.raw_data["start_time"].as_string(),
)


def in_start_order(rows, zone: tzinfo) -> list:
    """The raw ids of ``rows`` (:data:`START_ORDER_COLUMNS` first in each) in the order the transform
    runs them: by start on the athlete's wall clock in ``zone``, then by id.

    Not by id alone: ``RawActivity.id`` is a uuid4, so that order was random, and a day's
    anchors are read once, at its first activity (``SyncService._transform_inputs_for``), from rows the
    same pass may already have rewritten. In start order every earlier day is written before a later
    day reads, so a run's result no longer depends on the ids its raws drew. The start is read
    as ``SyncService._activity_day`` reads the day: a Garmin row's ``startTimeGMT`` in the athlete's zone,
    a self-report's stated ``date`` and ``start_time`` (noon without one, as
    ``ManualActivityLog.started_at_utc`` places it). A start that does not parse sorts last; its
    transform reports it."""
    def key(row) -> tuple:
        raw_id, provider, start_gmt, day, start_time = row[:5]
        try:
            if provider == "manual":
                clock = time.fromisoformat(start_time) if start_time else time(12, 0)
                start = datetime.combine(date.fromisoformat(day), clock)
            else:
                start = parse_start_time_gmt(start_gmt).astimezone(zone).replace(tzinfo=None)
        except (TypeError, ValueError):
            return (1, datetime.min, raw_id)
        return (0, start, raw_id)

    return [row[0] for row in sorted(rows, key=key)]


class SyncService:
    def __init__(self, db: Session, *, match_plan: bool = False):
        """``match_plan`` enables plan adherence matching during transform.

        When False (the default), the transform skips matching entirely and
        leaves ``planned_session_id``/``interval_adherence`` unset — right for
        unit tests and for the manual write path (which links its session
        explicitly). The Garmin sync + retransform paths pass True.
        """
        self._db = db
        self._match_plan = match_plan
        self._transformer = GarminTransformer()
        self._manual_transformer = ManualTransformer()
        # Standing commitments with a match_rule, loaded lazily once per run —
        # the commitment-shaped filter in _match_and_score_adherence reads them
        # for every transformed activity.
        self._commitments: list | None = None
        # The transformer's inputs — the anchor dict and the zone sets — AS OF
        # each activity's day (audit §2.1), memoised per distinct day within a
        # run: one pipeline pass per day, never one per activity, and never one
        # for the whole run.
        self._inputs_by_day: dict[date, tuple[dict, list]] = {}
        self._power_curve: AbilityCurve | None = None
        # The Garmin raws a transform pass has yet to reach, by raw id: (athlete day, sport) as
        # their listing gives them. Empty outside ``_transform_unprocessed``. A time-less
        # self-report one of them may fit waits for the pass's end (``_judge_after_pass``),
        # and the recordings that waited on one are kept in ``_judged_after_pass``, each once
        # its transform's savepoint has committed.
        self._unreached: dict = {}
        self._judged_after_pass: list = []
        # The athlete's calendar zone, resolved once per service from the
        # tenancy scope (traen.timezone.athlete_zone) — every day key below
        # (plan matching, supersession, the as-of day) converts through it.
        self._zone: tzinfo | None = None

    # --- Public API ---

    def sync(self, garmin_client, days: int | None = None) -> dict:
        """Sync activities + wellness, then transform.

        **Three windows, not one.** They are separated because their costs differ
        by orders of magnitude, and conflating them silently lost data:

        - *listing* — how far back activities are re-listed. Garmin filters the
          listing on activity START DATE, but data arrives by UPLOAD time, so a
          session uploaded late falls behind an incremental window that has
          already moved past it and is then unreachable by every future sync.
          This is the CHEAP axis (`get_activities_by_date` paginates 20/page, so
          cost tracks activity count, not width), so it always reaches back
          ``sync_listing_lookback_days`` and late uploads self-heal.
        - *fetch* — which activities get a FIT/detail/weather download. Not a
          date window at all: `fetch.sync_activities` skips anything already stored,
          so widening the listing costs no downloads.
        - *wellness* — the EXPENSIVE axis (5 HTTP calls per day), so it stays on
          the narrow incremental window, and on an explicit deep repair it is
          bounded to ``WELLNESS_MAX_PULL_DAYS`` (400) while the listing is not:
          nothing served reads wellness further back, and the unbounded
          ``--days 3650`` backfills of 2026-07 are how 9 050 all-missing rows
          per athlete came to exist from 2016. The incremental wellness window
          OVERLAPS the last one by a day (it opens the day before the last
          ``window_end``, and never later than yesterday): a day the last run
          fetched before it settled is fetched again, while a final day costs
          one read and no Garmin call (``ingest_wellness_range``). Its own
          ``today - 1`` was the only re-fetch, so yesterday froze at the first
          run after local midnight (bug hunt BH-31). It also reaches back to the
          oldest recent vendor gap (``WELLNESS_GAP_RETRY_DAYS`` says how far, why
          and what it costs).

        If `days` is given it overrides all three — the deliberate deep-repair
        path, and for wellness a RE-PULL: every day of the window is fetched
        again, final or not (``refetch``). It fetched two days and said so
        (BH-30). That is five Garmin calls per day of `days`: 75 for
        ``sync_now``'s 14, about 2 000 for a 400-day ``traen sync --days``,
        which is an operator's command and never a scheduled one (the cron
        slots pass no `days`). Otherwise the incremental window runs from the
        end of the last sync that was not ``failed`` (or DEFAULT_PULL_DAYS on a
        first-ever run). A SyncRun row is now written on FAILURE too, because a
        table that only records successes makes "broken" and "fine"
        indistinguishable.
        """
        # Single clock: window math uses the ATHLETE'S today everywhere (Garmin
        # filters the listing on the activity's local start date, and the
        # wellness rows are the athlete's calendar days), and SyncRun.window_end
        # is written with the same `today` value below — never mix in UTC dates
        # here. An athlete with no stored zone reads the pinned process zone,
        # exactly what `date.today()` gave.
        today = athlete_today(self.zone)

        if days is not None:
            start = today - timedelta(days=days)
            listing_start = start
            wellness_from = start
        else:
            last_window_end = self._get_last_completed_window_end()
            start = last_window_end or (today - timedelta(days=DEFAULT_PULL_DAYS))
            lookback = get_settings().sync_listing_lookback_days
            # min(), so a first-ever 180-day pull is never NARROWED by the lookback.
            listing_start = min(start, today - timedelta(days=lookback))
            # The day before the last window's end, and never later than yesterday:
            # the overlap that lets a day fetched before it settled be fetched again;
            # and back to the oldest recent vendor gap (WELLNESS_GAP_RETRY_DAYS).
            wellness_from = start
            if last_window_end is not None:
                wellness_from = min(last_window_end, today) - timedelta(days=1)
                gap = oldest_vendor_gap(self._db, today)
                if gap is not None:
                    wellness_from = min(wellness_from, gap)
        # max(), so a deep repair never pulls wellness past the bound; the
        # incremental and first-ever windows (≤ 180 days) are already inside it.
        wellness_start = max(wellness_from, today - timedelta(days=WELLNESS_MAX_PULL_DAYS))

        try:
            listed, new_activities, fit_failures = sync_activities(
                self._db, garmin_client, listing_start, today, zone=self.zone
            )
            wellness_days, wellness_observed = sync_wellness_range(
                self._db, garmin_client, wellness_start, today, refetch=days is not None, zone=self.zone
            )
            transformed, attempted = self._transform_unprocessed()
        except Exception as exc:
            self._record_failed(start, exc)
            raise

        stats = {
            "listed_activities": listed,
            "new_activities": new_activities,
            "transformed": transformed,
            "transform_failed": attempted - transformed,
            "fit_failures": fit_failures,
            "wellness_days": wellness_days,
            "wellness_observed": wellness_observed,
        }
        # "degraded" still advances the window: these are PER-ACTIVITY problems that
        # the wide listing window and `fit_attempts` retry on their own. Freezing the
        # window on them would pin the expensive wellness range open indefinitely.
        degraded = bool(stats["transform_failed"] or fit_failures)
        self._db.add(
            SyncRun(
                window_start=start,
                window_end=today,
                status="degraded" if degraded else "ok",
                listed_activities=listed,
                new_activities=new_activities,
                transformed=transformed,
                transform_failed=stats["transform_failed"],
                fit_failures=fit_failures,
                wellness_days_fetched=wellness_days,
                wellness_observed=wellness_observed,
            )
        )
        self._db.commit()
        return stats

    def record_failure(self, exc: BaseException, *, days: int | None = None) -> None:
        """Record a failed run for a pull that failed before :meth:`sync` began: the Garmin
        sign-in (``traen.garmin.service._pull``). Without its row, an athlete whose every sign-in
        fails has no ``SyncRun`` at all, and ``check_sync_health`` reads no run as a brand-new
        athlete's truth, so ``traen doctor`` said OK; with it the feed reads SYNC_FAILING. The
        window is the one :meth:`sync` would have opened, and it does not move."""
        today = athlete_today(self.zone)
        if days is not None:
            start = today - timedelta(days=days)
        else:
            start = self._get_last_completed_window_end() or (today - timedelta(days=DEFAULT_PULL_DAYS))
        self._record_failed(start, exc)

    def _record_failed(self, start: date, exc: BaseException) -> None:
        """Write a ``failed`` run for ``exc``, before the caller re-raises it.

        The session may be poisoned by the error, so it is rolled back first: otherwise the row
        that explains the outage is itself lost to the failed transaction. Best-effort, and that
        is deliberate: a database outage is itself a plausible cause of ``exc``, and a bookkeeping
        write that raised would replace the real error with a misleading one. The caller must
        always see what actually broke.

        The row is read by ``traen doctor`` and ``sync_status`` (SYNC_FAILING), so it holds
        ``failure_text``: never a database error's text, which can quote the connection string
        with its password.
        """
        try:
            self._db.rollback()
            self._db.add(
                SyncRun(
                    window_start=start,
                    window_end=start,  # a failed run must never advance the window
                    status="failed",
                    error=failure_text(exc)[:1000],
                )
            )
            self._db.commit()
        except Exception as record_exc:
            error, sqlstate = error_fields(record_exc)
            logger.warning("could not record failed SyncRun", error_type=error, sqlstate=sqlstate)

    def retransform(self) -> dict:
        """Re-run the transform over all unprocessed raw activities (no Garmin
        client needed). Used by `traen db retransform`.

        Every activity is re-derived against the anchors and zone sets that
        were in force ON ITS OWN DAY (``_transform_inputs_for``), so a
        retransform after a declaration moves only the activities dated on or
        after it — never five years of TSS against today's FTP."""
        transformed, attempted = self._transform_unprocessed()
        return {"transformed": transformed, "transform_failed": attempted - transformed}

    # --- Private: transform ---

    def _transform_unprocessed(self) -> tuple[int, int]:
        """Transform all unprocessed RawActivities into ActivityResults.

        Returns ``(transformed, attempted)``. A failed transform is logged,
        left unprocessed so the next sync retries it, and shows up as
        ``attempted - transformed`` — callers must not treat a partial result
        as a clean run."""
        # Keep only lightweight UUIDs for the full run. FIT payloads can be
        # hundreds of MB across a mature activity history; loading every blob
        # in one ORM query exhausted the production Fly machine before the
        # first checkpoint during a full-history repair. The blob itself is
        # read once per raw, under that raw's row lock (`_lock_raw`), never in
        # the batch load — so memory is bounded by one activity, not a batch.
        rows = self._db.execute(
            select(*START_ORDER_COLUMNS, RawActivity.raw_data["activityType"])
            .where(RawActivity.processed == False)  # noqa: E712
        ).all()
        raw_ids = in_start_order(rows, self.zone)
        total = len(raw_ids)
        if total:
            print(f"     Transforming {total} activities ...", file=sys.stderr)

        # A fresh per-day memo per run: a declaration recorded since the last
        # run must reach this one.
        self._inputs_by_day, self._power_curve = {}, None
        # Each Garmin raw's day and sport from its listing, the transformer's own reading of both.
        self._unreached = {
            raw_id: (
                activity_date({"startTimeGMT": start_gmt}, self.zone),
                sport_of_type(activity_type if isinstance(activity_type, dict) else {})[0],
            )
            for raw_id, provider, start_gmt, _, _, activity_type in rows
            if provider == "garmin"
        }
        self._judged_after_pass = []
        count = 0

        batch_size = TRANSFORM_BATCH_SIZE
        for batch_start in range(0, total, batch_size):
            batch_ids = raw_ids[batch_start : batch_start + batch_size]
            loaded = {
                raw.id: raw
                for raw in self._db.execute(select(RawActivity).where(RawActivity.id.in_(batch_ids))).scalars()
            }
            raws = [loaded[raw_id] for raw_id in batch_ids if raw_id in loaded]
            for batch_offset, raw in enumerate(raws, 1):
                i = batch_start + batch_offset
                print(f"     Transforming {i}/{total} ...\r", end="", flush=True, file=sys.stderr)
                self._unreached.pop(raw.id, None)
                deferred: list = []
                try:
                    # SAVEPOINT per activity: a failure rolls back only this
                    # activity's writes (no half-written results, no poisoned
                    # session) and the loop continues with the next one.
                    with self._db.begin_nested():
                        athlete_metrics, zone_sets = self._transform_inputs_for(raw)
                        if self._match_plan and raw.provider == "manual":
                            # A self-report's week before its raw (the lock order, `traen.db.locks`).
                            lock_plan_week(self._db, self_report_day(raw, self.zone))
                        self._transform_raw(raw, athlete_metrics, zone_sets, judged_after_pass=deferred)
                        if deferred:
                            # Unprocessed until its verdict: a pass that dies before
                            # `_judge_after_pass` leaves it to the next pass to judge.
                            raw.processed = False
                    # Queued only once the savepoint has committed: one that rolled back
                    # restored the old result, which the verdict after the pass would
                    # judge and mark processed, and the failed transform would never be
                    # retried.
                    self._judged_after_pass += deferred
                    count += 1
                except FitParseError:
                    # The savepoint restored the old blob. Clear it only now, while
                    # leaving the raw queued, so the next sync re-downloads FIT and
                    # never materialises a misleading summary-only replacement.
                    # Counts as a FIT attempt: a permanently corrupt file would
                    # otherwise loop download → parse-fail → clear forever, and the
                    # wide listing window keeps it in view of every sync.
                    self._db.execute(
                        update(RawActivity)
                        .where(RawActivity.id == raw.id)
                        .values(
                            fit_data=None,
                            processed=False,
                            fit_attempts=(raw.fit_attempts or 0) + 1,
                        )
                    )
                    logger.warning(
                        "FIT parse failed for activity %s; queued for re-download",
                        raw.provider_activity_id,
                    )
                except Exception as exc:
                    logger.warning(
                        "Transform failed for activity %s", raw.provider_activity_id,
                        error=safe_text(exc), exc_info=loggable_traceback(exc),
                    )
                # Commit each activity: its plan week's lock is held until this commit, and a plan
                # write waits for one activity's match, never a batch (`plan_match.lock_plan_week`).
                # An interrupted transform keeps completed work, and failed rows are attempted only
                # once per run because ``raw_ids`` is a fixed initial snapshot.
                self._db.commit()
            del raws

        self._unreached = {}
        self._judge_after_pass()
        self._db.commit()
        if total:
            print(f"     Transformed {count}/{total} activities", file=sys.stderr)
        return count, total

    def _judge_after_pass(self) -> None:
        """Judge again, now that the pass has transformed every recording it holds, each recording
        whose time-less self-report waited on one the pass had not reached
        (:func:`traen.sync.supersede.supersede_overlapping_manual`), and only then mark it processed: the pass
        committed it unprocessed, so one that dies first leaves it to the next pass. Under the
        recording raw's lock, as its transform judged it, on the rows as they are now (the
        session keeps what it loaded across commits, ``_lock_raw``), then its week's, since the
        verdict may carry a self-report's link onto it (``plan_match.lock_plan_week``), and each
        verdict commits on its own; one that fails is logged and stays unprocessed, as a failed
        transform does."""
        deferred, self._judged_after_pass = self._judged_after_pass, []
        for raw_id in dict.fromkeys(deferred):
            try:
                with self._db.begin_nested():
                    raw = self._db.execute(
                        select(RawActivity).where(RawActivity.id == raw_id).with_for_update()
                        .execution_options(populate_existing=True)
                    ).scalar_one_or_none()
                    activity = self._db.execute(
                        select(ActivityResult).where(ActivityResult.raw_activity_id == raw_id)
                        .execution_options(populate_existing=True)
                    ).scalar_one_or_none()
                    if raw is not None and activity is not None:
                        lock_plan_week(self._db, athlete_day(activity.started_at, self.zone))
                        # The pass has reached every recording (`_unreached` is empty), so this verdict waits on none.
                        supersede_overlapping_manual(
                            self._db, activity, raw.provider_activity_id, zone=self.zone,
                            unreached=self._unreached, judged_after_pass=[],
                        )
                        raw.processed = True
            except Exception as exc:
                logger.warning(
                    "Supersession after the pass failed for raw %s", raw_id,
                    error=safe_text(exc), exc_info=loggable_traceback(exc),
                )
            self._db.commit()

    def transform_one(self, raw: RawActivity) -> ActivityResult | None:
        """Transform ONE raw row inside a savepoint — the manual-log write path
        (:mod:`traen.sync.manual`) calls this for the row it just inserted.

        Returns the persisted ``ActivityResult`` (``None`` for a superseded
        manual raw). Failures propagate — nothing half-written survives the
        savepoint, and the caller surfaces the error. Does not commit.

        The per-day anchor memo is a WITHIN-RUN cache, and a single transform is
        its own run: cleared here, exactly as ``_transform_unprocessed`` clears
        it, so a service instance reused across calls (a declaration landing
        between two of them) cannot hand the second call the first call's
        anchors. Today every caller builds a fresh service; that is not a
        property this method should depend on."""
        self._inputs_by_day, self._power_curve = {}, None
        self._unreached = {}
        with self._db.begin_nested():
            athlete_metrics, zone_sets = self._transform_inputs_for(raw)
            # No pass, so nothing unreached: its verdict never waits.
            return self._transform_raw(raw, athlete_metrics, zone_sets, judged_after_pass=[])

    def _lock_raw(self, raw: RawActivity) -> None:
        """Take the raw row's ``FOR UPDATE`` lock and re-read the row under it.

        THE #145 write mutex for one raw's derived rows. A transform is a
        replace-and-rebuild — delete the prior result and its children, insert
        a fresh one — and nothing serialized two of them: the cron sync, the
        dashboard sync-now and an operator ``db retransform`` each run on their
        own connection, so two transforms of the same raw could both read the
        same prior result, both delete it, and both insert, leaving two live
        results that both counted toward load. The lock is taken BEFORE the
        prior result is read, so the second writer waits for the first's
        transaction to commit and then sees, and replaces, the committed
        result; ``uq_activity_result_raw_activity`` holds for a writer that
        never took the lock. Different raws never contend, and RLS keeps
        athletes apart — the lock is one row.

        The row is loaded again, not merely locked: the identity map hands back
        the instance the caller already loaded, whose columns are the values
        from BEFORE the wait. A transform that then read them would derive from
        a stale ``raw_data``, a stale FIT blob, or — the case that matters — a
        ``superseded_by`` a device sync set while this writer waited, and would
        resurrect the double-counted self-report the flag exists to retire.
        ``populate_existing`` overwrites the loaded instance with the row as it
        is under the lock, FIT bytes included (undeferred here, so the blob is
        read exactly once per transform and only under the lock). Pending
        changes to the raw are flushed first — a capture upgrade and a mirrored
        report rewrite ``raw_data`` in memory and then transform — so the
        re-read returns what this transaction wrote, never the row it replaced.

        Held until the transaction that writes the replacement commits or rolls
        back: ``_transform_unprocessed`` commits per activity, ``transform_one``'s
        callers commit their request. A lock released before the insert lands
        would serialize nothing.
        """
        self._db.flush()
        self._db.execute(
            select(RawActivity)
            .where(RawActivity.id == raw.id)
            .options(undefer(RawActivity.fit_data))
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()

    def derive(self, raw: RawActivity, athlete_metrics: dict, zone_sets) -> TransformerResult | None:
        """The transform itself, in memory: one raw's ``TransformerResult``, or None
        for a superseded self-report (device data replaced it, so it emits nothing).

        Pure over the raw row and its inputs — it reads the FIT bytes already on the
        row, and writes nothing.
        ``_transform_raw`` persists what it returns; the
        retransform dry run (``traen.sync.retransform_dry_run``) reads it without
        persisting, so the two can never derive differently. Raises
        ``FitParseError`` for FIT bytes that do not parse.
        """
        return self._derive(raw, athlete_metrics, zone_sets)[0]

    def _derive(self, raw: RawActivity, athlete_metrics: dict, zone_sets) -> tuple[TransformerResult | None, object]:
        """:meth:`derive`, and the parsed FIT it read (None without one), which the detector reads after it:
        :func:`traen.sync.transform.derive_with_fit`, with this service's transformers."""
        return derive_with_fit(
            raw,
            athlete_metrics,
            zone_sets,
            transformer=self._transformer,
            manual_transformer=self._manual_transformer,
        )

    def transform_inputs_for(self, raw: RawActivity) -> tuple[dict, list]:
        """``(athlete_metrics, zone_sets)`` as of the raw's own day — the public face
        of the per-day memo, for the dry run. See ``_transform_inputs_for``."""
        return self._transform_inputs_for(raw)

    def resolved_metrics_by_day(self) -> dict[date, dict]:
        """The athlete metrics this service has resolved so far, per athlete-local day, in day order:
        what every transform dated that day read. The dry run reports their change points."""
        return {day: dict(metrics) for day, (metrics, _) in sorted(self._inputs_by_day.items())}

    def _transform_raw(
        self, raw: RawActivity, athlete_metrics: dict, zone_sets, *, judged_after_pass: list
    ) -> ActivityResult | None:
        """Replace-and-rebuild one raw's derived rows. Runs inside the caller's
        savepoint, under the raw row's lock (:meth:`_lock_raw`), and from the match on
        under the activity's plan week lock (``plan_match.lock_plan_week``); marks the raw
        processed on success. ``judged_after_pass`` is the caller's list for this raw alone:
        its id lands there when its supersession verdict waits for the pass's end, and the
        caller queues it only if the savepoint commits."""
        self._lock_raw(raw)
        # Reprocess (e.g. FIT arrived late): replace any prior result. Read
        # AFTER the lock, so a result a concurrent transform committed while
        # this one waited is the one replaced, not a second one beside it.
        reprocessed = delete_results_for_raw(self._db, raw.id)

        tr, fit_data = self._derive(raw, athlete_metrics, zone_sets)
        if tr is None:
            # A superseded self-report (device data replaced it) emits no
            # result — the delete above is the whole point, and a retransform
            # can never resurrect the double-counted load.
            raw.processed = True
            return None

        activity = write_result(self._db, raw, tr, fit_data)

        # Phase 3: match against plan files + score interval adherence.
        # Inside the per-activity savepoint so a malformed plan file rolls back
        # only this activity (and is logged), never the run. A manual log
        # materialised from a specific plan session (dashboard completed-click)
        # carries its link in the payload; log_activity rows go through the normal
        # date+sport matching.
        preset_link = keep_preset_link(activity, raw)
        self._match_and_score_adherence(activity, athlete_metrics, zone_sets, preset_link=preset_link)

        # Device data wins: a freshly-synced activity replaces any overlapping
        # self-report of the same sport (the athlete logged it, then the watch
        # synced the same session).
        if raw.provider == "garmin":
            restore_superseded_strength_capture(self._db, activity, raw.provider_activity_id)
            supersede_overlapping_manual(
                self._db, activity, raw.provider_activity_id, zone=self.zone,
                unreached=self._unreached, judged_after_pass=judged_after_pass,
            )
            if not reprocessed:
                pick_up_detached_report(self._db, activity, raw, zone=self.zone)

        raw.processed = True
        return activity

    # --- Private: plan-file adherence matching ---

    def _match_and_score_adherence(
        self, activity: ActivityResult, athlete_metrics: dict, zone_sets: list, preset_link: str | None = None
    ) -> None:
        """:func:`traen.sync.plan_match.match_and_score_adherence` on the activity's day, with this run's
        commitment filter, scored on the inputs the transform just ran on. No-ops entirely when the
        service was built without ``match_plan``."""
        if not self._match_plan:
            return

        # The plan is an athlete-local calendar, so the activity's day is its
        # day on THAT calendar — a 00:30 Monday ride must not look for a plan
        # session on Sunday (audit §2.14).
        activity_date = athlete_day(activity.started_at, self.zone)
        match_and_score_adherence(
            self._db,
            activity,
            athlete_metrics,
            zone_sets,
            activity_date,
            commitment_shaped=self._commitment_shaped,
            preset_link=preset_link,
        )

    def _commitment_shaped(self, activity: ActivityResult) -> bool:
        """Whether this activity is a standing commitment's occurrence (gap 22).

        Runs the same attribution the read side uses (`attribute_activities`),
        so write-time filtering and read-time labeling cannot disagree about
        what a commute looks like. `ambiguous` (two commitments matched) also
        counts as commitment-shaped: the activity is by definition
        commitment-like, and linking it to a planned session is strictly worse
        than leaving it for the athlete's override.

        Runs inside the caller's best-effort try block: a failure here skips
        matching for this activity rather than blocking its persistence, which
        errs in the safe direction (no link beats a wrong link — the read-time
        inference can still claim an unlinked activity for a same-day session).
        """
        if self._commitments is None:
            from traen.plan.commitment_read import list_commitments

            self._commitments = [
                c for c in list_commitments(self._db) if c.match_rule is not None
            ]
        if not self._commitments:
            return False
        attribution = attribute_activities(
            [activity], self._commitments, zone=self.zone
        ).get(activity.raw_activity_id)
        if attribution is None:
            return False
        return (
            attribution.commitment_id is not None
            or attribution.unattributed_reason == "ambiguous"
        )

    # --- Private: transformer inputs ---

    @property
    def zone(self) -> tzinfo:
        """The athlete's calendar zone for this run (resolved once, from the scope)."""
        if self._zone is None:
            self._zone = athlete_zone()
        return self._zone

    def _activity_day(self, raw: RawActivity) -> date:
        """The day an activity belongs to on the athlete's calendar, read from
        the RAW payload — before the transform, because it decides which
        anchors the transform is handed.

        A manual log carries its athlete-local ``date`` verbatim; a Garmin row
        carries ``startTimeGMT``, parsed by the same function the transformer
        uses (``parse_start_time_gmt``) and converted with the athlete's zone.
        A payload the parser cannot read gets today's inputs — the transform
        itself raises for it a moment later, inside the same savepoint, and
        that is the error worth reporting.
        """
        payload = raw.raw_data or {}
        try:
            if raw.provider == "manual":
                return date.fromisoformat(str(payload["date"]))
            return athlete_day(parse_start_time_gmt(str(payload["startTimeGMT"])), self.zone)
        except (KeyError, TypeError, ValueError):
            return athlete_today(self.zone)

    def _transform_inputs_for(self, raw: RawActivity) -> tuple[dict, list]:
        """``(athlete_metrics, zone_sets)`` AS OF the activity's day (audit §2.1).

        Thresholds used to enter the transform as TODAY'S values, once per run,
        and classification, zones and load were frozen with them: a retransform
        rewrote all history against the current anchors, and without one
        history kept whatever anchors existed when it was first transformed (392
        of one athlete's 415 swims sat `unclassified` with a CSS on file since
        2026-07-30). Resolving per day makes the stored rows agree with what
        `zone_distribution` computes on read for the same period, and makes a
        retransform after a declaration re-derive exactly the activities dated
        on or after it.

        Both are read at the day's ``scoring_horizon`` (the rule is said there,
        E-S185): the activity-derived anchors read only activities started before
        the day, which a pass in start order (:func:`in_start_order`) has already
        rewritten when the day's first activity reads them, and never a same-day
        row as it stood before the pass. So the inputs a day is scored on do not
        depend on the order within the day, on whether its activities were stored
        before, or on which pass reads them: a first sync and a retransform give a
        day the same inputs, and a second full retransform changes nothing.

        Memoised per distinct day for the run — one pipeline pass (three
        `get_threshold_state` calls: `build_threshold_dict`'s default and stale
        passes, plus the zone sets) per day, never per activity. The cost is
        therefore proportional to distinct DAYS, and a sync's days are few.
        Measured on a retransform of 24 rides spread over 6 days, local
        Postgres: 6 + 6 pipeline calls and 327 SQL statements in 0.19 s, against
        24 + 24 calls and 891 statements in 0.42 s with the memo removed (2.7x),
        and 1 + 1 calls and 293 statements in 0.12 s for the once-per-run read
        this replaced — i.e. per-day resolution costs about a tenth more SQL
        than the whole-run read, and the once-per-run read is cheaper only
        because it gives all 24 rows the same anchors (three distinct intensity
        ratios across that span collapse to one).

        Extrapolated, because the shape that matters is not a sync: a
        `db retransform --all-history` over five years of daily training is
        ~1 800 distinct days, so ~1 800 pipeline passes and ~97 k statements —
        about a minute of SQL at the measured rate, on a command that already
        re-parses every FIT file. A daily sync is one or two days, i.e. one or
        two passes. The number to watch is the COST OF ONE PASS: G9's
        provisional-LTHR scan adds a second derived-candidate read inside
        `get_threshold_state`, and that multiplies by distinct days here unless
        it is memoised per `(sport, as_of)` the way the workout scan is.
        """
        day = self._activity_day(raw)
        inputs = self._inputs_by_day.get(day)
        if inputs is None:
            inputs = (self._get_athlete_metrics(as_of=day), self._get_zone_sets(as_of=day))
            self._inputs_by_day[day] = inputs
        metrics, zone_sets = inputs
        curve_ftp = self._curve_ftp(raw, day)
        return (metrics if curve_ftp is None else metrics | {"curve_ftp": curve_ftp}), zone_sets

    def _curve_ftp(self, raw: RawActivity, day: date) -> float | None:
        """The FTP the power curve settles for a recorded ride's day once a later all-out effort is known
        (D311), None for anything else: the one input with hindsight, and only the ride's load reads it.

        The curve is read from the stored best efforts and labels once a pass; a load a later write
        leaves behind it is put right by :mod:`traen.sync.settled_loads`. One that cannot be read (a
        stream of an older schema) costs no ride its transform: the pass goes on without it."""
        if raw.provider != "garmin" or sport_of_type(raw.raw_data.get("activityType") or {})[0] != SportType.BIKE:
            return None
        if self._power_curve is None:
            try:
                with self._db.begin_nested():
                    self._power_curve = AbilityCurve(read_outings(self._db))
            except Exception as exc:  # noqa: BLE001 - an estimate never costs a ride its transform
                error, sqlstate = error_fields(exc)
                logger.error("power_curve.unread", error_type=error, sqlstate=sqlstate)
                self._power_curve = AbilityCurve([])
        return settled_ftp(self._power_curve, day)

    def _get_athlete_metrics(self, *, as_of: date) -> dict:
        """The athlete metrics (FTP, LTHR, CSS, HR maxima, resting HR) in force
        on ``as_of`` — the transformer's profile for an activity on that day.

        Threshold values come from the candidates table via
        `build_threshold_dict` so the transformer agrees with everything else
        on selection, at the day's ``scoring_horizon``: a declaration dated the
        activity's own day counts for it, a test recorded that day does not.
        Until candidates exist the dict carries only resting HR and the
        transformers fall back to defaults — a later sync or `db retransform`
        reprocesses activities with real thresholds once candidates land.

        `include_stale=True` here (but not for exporters): Load Score is
        computed only from these anchors, and an aged LTHR/FTP still yields a
        usable HR load/TSS — far better than the NULL load that dropping a stale
        anchor would produce for every run/bike once thresholds age past their
        fresh/aging window. Its two-pass shape (the stale pass only FILLS what
        the default pass left empty) lives in `build_threshold_dict` itself.

        Resting HR is ``wellness_view.observed_resting_hr`` on the day — the one
        reader the forecast of a planned session shares (``zones_view.resolver_inputs``,
        session stimulus W3c), so plan and execution score HR load on the same value.

        The athlete's stored sex (``athletes.sex``, the MCP pivot's D2; it lived on the
        season plan's profile until then) rides along under one key, for one purpose: the
        HR load's weighting (``garmin.hr_load_model``; session stimulus W3f, decision D6).
        Banister's TRIMP is published with a women's and a men's weighting. This is the
        executed side's one read of the field, gap 14's scope amendment of 2026-10-02 (the
        plan side's one read is ``zones_view.anchor_snapshot``), and the harness's
        ``life-stage-boundary`` guard keeps it to its declared files and the one
        comparison. It is a load formula's input, never a trigger for questions, domains or
        inferences. The athlete is read as an entity (identity-mapped after the first day),
        so a census at an older live schema reads the column as not there yet.
        """
        athlete = self._db.get(Athlete, current_athlete_id())
        inputs = {
            **build_threshold_dict(self._db, as_of=scoring_horizon(as_of), include_stale=True),
            "sex": athlete.sex if athlete is not None else None,
        }
        metrics: dict = {k: v for k, v in inputs.items() if v is not None}
        rhr = observed_resting_hr(self._db, as_of)
        if rhr is not None:
            metrics["resting_hr"] = int(rhr.value)
        return metrics

    def _get_zone_sets(self, *, as_of: date) -> list:
        """The training zones (one per (sport, metric)) in force on ``as_of``, at its
        ``scoring_horizon`` as the metrics are.

        Derived on read from threshold candidates via zones_view. Empty until
        candidates exist — a later sync or `db retransform` reprocesses
        activities with real zones once they do.
        """
        return list(get_current_training_zones(self._db, as_of=scoring_horizon(as_of)).values())

    def _get_last_completed_window_end(self) -> date | None:
        """Latest window_end across sync runs that finished (local dates, see sync()), as
        every surface states it (``sync_health.last_sync``).

        ``failed`` runs are excluded so a crashed sync never advances the window.
        ``degraded`` runs DO advance it: their problems are per-activity, retried by
        the wide listing window and ``fit_attempts``, and pinning the window open on
        them would re-fetch the expensive wellness range indefinitely."""
        return last_sync(self._db).window_end
