"""SQLAlchemy ORM models for the traen activity + wellness store.

Every athlete-owned table mixes in ``AthleteScopedMixin`` (step 2b): an
``athlete_id`` FK whose value defaults from the connection's ``app.athlete_id``
session variable and is enforced by Postgres RLS, so read/write paths never
carry per-query ``WHERE athlete_id = …`` filters. Schema changes ship as Alembic
migrations (`alembic/`), not a fresh file.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from traen.db.base import Base, NullableJSON, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin
from traen.enums import HrLoadModel, HrSource, LoadBasis, SportType

#: The rows ``uq_raw_activity_completion_claim`` covers — a completion claim that
#: is still live. Shared with the write path (``traen.sync.manual``), which has to
#: name the SAME predicate for Postgres to infer this partial index as the arbiter
#: of its ``ON CONFLICT``; two copies that drifted would stop inferring and the
#: claim would raise instead of resolving.
LIVE_COMPLETION_CLAIM = "completion_claim IS NOT NULL AND superseded_by IS NULL"


# ---------------------------------------------------------------------------
# Activity models
# ---------------------------------------------------------------------------


class RawActivity(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    __tablename__ = "raw_activities"

    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_activity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    # The insert's own moment: both writers pass `clock_timestamp()`. The default is the transaction's start, and a
    # sync downloads an activity's files inside that transaction, so by it a new activity reads as older than what
    # happened meanwhile (the coach chat counts what came in since a message: traen.chat.clock).
    ingested_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    processed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    generated_by: Mapped[str] = mapped_column(String(50), nullable=False)
    fit_data: Mapped[bytes | None] = deferred(mapped_column(LargeBinary, nullable=True))
    # rich-sync: per-activity detail + weather API responses, stored verbatim
    detail_data: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    weather_data: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    # Manual raws only: set to the Garmin provider_activity_id that replaced this
    # self-report (device data wins). The manual transformer emits no result for a
    # superseded raw, so a retransform cannot resurrect the double-counted load.
    superseded_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # How many times a FIT download has been tried and come back empty. The sync
    # listing window reaches back weeks (traen.sync.service.SyncService.sync), so an
    # activity Garmin holds no FIT for stays permanently in view; without a ceiling
    # it would be re-requested on every run forever. See MAX_FIT_ATTEMPTS.
    fit_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # The planned session this self-report was written to COMPLETE — set only by
    # the dashboard completed-click (`traen.sync.manual.materialize_completion`),
    # as the session's `s_` id, the link's form (`traen.plan.match_source`). NULL on every other
    # manual row and on every Garmin row. It is a claim, not a link: the link the
    # readers use is `raw_data["planned_session_id"]` and, derived from it,
    # `ActivityResult.planned_session_id`. This column exists so the claim can be
    # taken by an INSERT rather than by a check the next request cannot see —
    # see the index below and issue #262.
    completion_claim: Mapped[str | None] = mapped_column(String(200), nullable=True)

    __table_args__ = (
        # Per-athlete uniqueness: the sync dedupe SELECT is RLS-scoped, so a
        # global constraint would make two athletes sharing a provider activity
        # id (family account, copied legacy data) permanently fail the second
        # athlete's sync — same failure class the wellness_metrics constraint
        # documents below.
        UniqueConstraint(
            "athlete_id", "provider", "provider_activity_id",
            name="uq_raw_activity_provider_id_athlete",
        ),
        # THE #262 invariant: at most one LIVE dashboard completion per planned
        # session, per athlete. `materialize_completion` used to SELECT for an
        # existing completion and then insert one when it found none, with
        # nothing in between — so a double-click or a retry (each its own
        # request, each its own transaction) had both callers find nothing and
        # both write, and the session then counted twice in load and stats.
        #
        # Partial on two predicates, each doing a job:
        # - `completion_claim IS NOT NULL` — a Garmin row and a log_activity row claim
        #   nothing, and NULLs are distinct in a unique index anyway; the
        #   predicate makes that intent explicit and keeps the index small.
        # - `superseded_by IS NULL` — a self-report a device sync replaced emits
        #   no ActivityResult, so it is no longer a completion and must not go on
        #   holding the claim. Releasing it in schema rather than in the
        #   supersession code means nobody can forget to.
        Index(
            "uq_raw_activity_completion_claim",
            "athlete_id",
            "completion_claim",
            unique=True,
            postgresql_where=text(LIVE_COMPLETION_CLAIM),
        ),
    )


class WithdrawnActivity(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """What a self-report held when the athlete took it back: its raw payload, verbatim (WORKLOG D23).

    Un-ticking a session, or deleting a self-report by key, deletes the raw and every row derived from
    it (the owner's "untoggle = delete"), so load and stats follow. What the athlete typed lives in that
    payload, and it is theirs: never deleted (``traen.sync.manual._delete_rows_for_raw``). **So a row here
    says nothing about a session.** That a session happened stays with ``RawActivity`` ->
    ``ActivityResult``, and no read reaches this table: ``withdrawn-activity-kept`` keeps it that way, and
    the only reads of a row are ``traen.db.scoped``'s finders, which find one to bring back.

    **Only the set log comes back**, when every set still fits the plan: with its duration on a tick of the
    session (``materialize_completion``), and alone on a recording that is the session
    (``session_reports._attach_waiting_report``). The payload's words have the post-session record for their
    home, and the swim report in it stays here. A row that came back stays as history; one that does not
    fit stays waiting. Nothing deletes a row, and a downgrade refuses while one exists.

    Not on ``session_reports``: a log with no words has no report row, and that table refuses a blank one.
    """

    __tablename__ = "withdrawn_activities"

    #: The ``provider_activity_id`` it had (``man_…``), which names nothing any more. No foreign key: the raw is gone.
    activity_key: Mapped[str] = mapped_column(Text, nullable=False)
    #: The planned session's durable ``s_`` id. NULL when it had none, and then nothing brings it back.
    session_id: Mapped[str | None] = mapped_column(Text, index=True)
    #: How many sets the payload's log holds, so a finder need not open the payload. 0 has nothing to bring back.
    set_count: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The raw's payload as it stood, and in its column type: ``json`` keeps the text, where ``jsonb`` would not.
    raw_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    withdrawn_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    #: The provider key of the raw that took the log back: a tick's ``man_…``, or a recording's Garmin key, which
    #: is what a retransform of that recording finds it by (``restore_superseded_strength_capture``).
    restored_to: Mapped[str | None] = mapped_column(Text, index=True)
    restored_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("(restored_to IS NULL) = (restored_at IS NULL)", name="ck_withdrawn_activity_restored"),
    )


#: The anomaly every transform of a flagged recording carries (``ActivityFlag``).
ATHLETE_FLAGGED = "athlete_flagged"


class ActivityFlag(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """The athlete's word that a recording is a glitch, so its efforts are no evidence (WP11, WORKLOG D31).

    A run recorded without GPS, say, whose wrist-estimated speed sets records it never ran. Keyed to the
    provider's activity (``provider`` + ``provider_activity_id``, the raw's own natural key), never to a row
    id, and with no foreign key: a raw that a resync drops and brings back is the same activity, and the
    flag finds it again.

    **Every transform of a flagged activity carries** :data:`ATHLETE_FLAGGED` in its ``anomalies``: the
    lookup sits in ``sync.transform.write_result``, which every sync, retransform and manual write goes
    through, under the raw's lock. The code is one of ``BLOCKING_ANOMALIES``, so the readers that refuse a
    suspect file leave its efforts out: the duration curve (and with it Personal bests and Best efforts),
    threshold evidence and the overview's credible runs; every other reader of a recording's efforts calls
    ``athlete_flagged`` (``traen.sync.activity_flags`` lists them; the harness's ``flag-readers`` holds
    them). Its time, distance and load still count, scored against thresholds that no longer rest on it,
    except one declared from it, which stays as declared (``traen flag`` warns).
    ``traen flag`` and ``traen unflag`` apply at once (``traen.sync.activity_flags``).

    **Never deleted** (``activity-flag-kept``): unflagging stamps ``unflagged_at``, and a flag set again is
    a new row, so the history stays. At most one live flag per activity (``uq_activity_flag_live``), and a
    downgrade refuses while a row exists.
    """

    __tablename__ = "activity_flags"

    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    provider_activity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Why the recording is a glitch, as the athlete or the operator put it. Never blank.
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    flagged_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    #: When the flag was taken back. NULL while it stands.
    unflagged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("reason ~ '[^[:space:]]'", name="ck_activity_flag_reason"),
        Index(
            "uq_activity_flag_live",
            "athlete_id",
            "provider",
            "provider_activity_id",
            unique=True,
            postgresql_where=text("unflagged_at IS NULL"),
        ),
    )


class ActivityResult(AthleteScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "activity_results"

    # No FK to a sessions table: an activity links to its planned session by the
    # session's `s_` id (traen.plan.match_source); a removed session's link dangles.
    planned_session_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    raw_activity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("raw_activities.id"), nullable=False)
    sport_type: Mapped[SportType] = mapped_column(Enum(SportType), nullable=False)
    # Display label ("Paddle match", "Morning Run") — the athlete-facing name for
    # manual entries, Garmin's activityName for synced ones.
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Where the HR stream came from: a device_info announcing an external HR
    # sensor, the Garmin-creator wrist fallback, or — on an app-authored FIT
    # (zwift and kin), whose creator has no onboard HR sensor — any HR stream
    # at all (owner ruling 2026-08-20; classify_hr_source has the reasoning).
    # NULL on rows transformed before this landed and on manual self-reports
    # (no device at all) — distinct from HrSource.UNKNOWN, which means the FIT
    # was read and did not say. Never treat either as "not a paired sensor".
    hr_source: Mapped[HrSource | None] = mapped_column(Enum(HrSource, name="hr_source"), nullable=True)
    # How much of a run's heart rate its chest strap measured, and what it read there (``schemas.strap_hr.StrapHr``;
    # WORKLOG D309). NULL where the recording says nothing of a strap: the row's heart rate is then whatever the watch
    # recorded. Read it through ``strap_hr_of``.
    strap_hr: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    avg_power: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weighted_power: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_pace: Mapped[str | None] = mapped_column(String(20), nullable=True)
    load_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    intensity_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    zone_distribution: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    power_zone_distribution: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    # Aerobic decoupling over the continuous work portion, per sport (audit
    # 2.10): (EF1 - EF2) / EF1 of raw speed per heartbeat on a run (grade-blind)
    # and of power per heartbeat on a ride (needs a power stream); positive =
    # output per beat fell. Swims and everything else store NULL, as do
    # structured sessions of any sport. The column keeps its pre-audit name;
    # readers take it through `analytics.efficiency.decoupling_pct` (a run written
    # before item 29b holds the cost ratio and is converted) and its basis from
    # `decoupling_basis`. Rows transformed before 2026-09-03 hold the old
    # whole-session HR:speed figure for every sport until a `db retransform`.
    hr_pace_decoupling: Mapped[float | None] = mapped_column(Float, nullable=True)
    rpe: Mapped[int | None] = mapped_column(Integer, nullable=True)
    athlete_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Athlete-captured strength execution (validated in ManualActivityLog).
    # JSON stays on the activity row until cross-activity querying justifies a
    # child table and its additional RLS/delete complexity.
    strength_sets: Mapped[list | None] = mapped_column(NullableJSON, nullable=True)
    conditions: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    anomalies: Mapped[list | None] = mapped_column(NullableJSON, nullable=True)
    peak_power_5s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peak_power_1min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peak_power_5min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peak_power_20min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_intent: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    intensity_histogram: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    interval_summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    interval_analysis: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    interval_adherence: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    generated_by: Mapped[str] = mapped_column(String(50), nullable=False)
    data_tier: Mapped[str] = mapped_column(String(20), nullable=False, server_default="full")
    # Which model produced `load_score` (see LoadBasis). NULL = not derived yet:
    # rows transformed before the column replaced the `estimated_load` boolean
    # (audit §2.4). Filled only by `traen db retransform`, never backfilled from
    # the old flag, which could not tell hr from pace from duration.
    load_basis: Mapped[LoadBasis | None] = mapped_column(Enum(LoadBasis, name="load_basis"), nullable=True)
    # A run's HR-based load, kept beside its pace-first `load_score` as the
    # session's internal load (session stimulus W3b, decision D3). Equal to
    # `load_score` when HR is the basis (no threshold pace); NULL for every other
    # sport, for a run without HR and an LTHR, and for rows transformed before the
    # column existed (`traen db retransform` fills it). `load_basis.run_load_gap`
    # reads it against the pace load; it never enters CTL.
    hr_load_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Which HR formula produced the row's HR figure (session stimulus W3f, D6):
    # Banister's TRIMP on the observed HRmax, or today's LTHR variant where none
    # exists (see HrLoadModel). NULL when the row has no HR figure, and on rows
    # transformed before the column existed (`traen db retransform` fills it).
    hr_load_model: Mapped[HrLoadModel | None] = mapped_column(Enum(HrLoadModel, name="hr_load_model"), nullable=True)
    # ── Garmin-native rich stats (rich-sync, 2026-07) — all nullable ──
    garmin_load: Mapped[float | None] = mapped_column(Float, nullable=True)
    aerobic_te: Mapped[float | None] = mapped_column(Float, nullable=True)
    anaerobic_te: Mapped[float | None] = mapped_column(Float, nullable=True)
    te_label: Mapped[str | None] = mapped_column(String(50), nullable=True)
    aerobic_te_message: Mapped[str | None] = mapped_column(String(80), nullable=True)
    anaerobic_te_message: Mapped[str | None] = mapped_column(String(80), nullable=True)
    vo2max: Mapped[float | None] = mapped_column(Float, nullable=True)
    calories: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bmr_calories: Mapped[int | None] = mapped_column(Integer, nullable=True)
    water_estimated_ml: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_respiration: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_respiration: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_respiration: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_loss_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    min_elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_gct_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    gct_balance_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_vertical_oscillation_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_vertical_ratio_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_stride_length_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_grade_adjusted_speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_cadence: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_cadence: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_power_activity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_speed_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    moving_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    steps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moderate_intensity_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vigorous_intensity_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    garmin_hr_zones: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    garmin_power_zones: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    split_summaries: Mapped[list | None] = mapped_column(NullableJSON, nullable=True)
    feel: Mapped[int | None] = mapped_column(Integer, nullable=True)
    workout_rpe: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weather: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)

    splits: Mapped[list["ActivitySplit"]] = relationship(
        back_populates="activity_result", order_by="ActivitySplit.split_order"
    )
    peak_efforts: Mapped[list["PeakEffort"]] = relationship(back_populates="activity_result")

    __table_args__ = (
        # THE #145 invariant: one derived result per raw activity. Every transform
        # is a replace-and-rebuild (`SyncService._transform_raw` deletes the prior
        # result and inserts a fresh one), and before the raw row was locked, two
        # transforms of one raw — the cron sync, the dashboard sync-now and an
        # operator retransform run on separate connections — could interleave
        # delete/insert and leave two live results, both counting toward load
        # (the 2026-08-12 retransform collapsed three such pairs). The transform
        # now takes the raw row `FOR UPDATE` first, so the second writer waits and
        # then replaces the first's committed result; this constraint is what
        # holds for a writer that never took the lock. Global, not per athlete: a
        # raw id is a uuid, so no two athletes can share one. It also replaces the
        # plain `raw_activity_id` index — a unique index serves the same lookups.
        UniqueConstraint("raw_activity_id", name="uq_activity_result_raw_activity"),
        # Compute-on-read scans this athlete's activities by date on every dashboard
        # load (RLS scopes athlete_id; the query filters + orders by started_at), so
        # key that access pattern directly instead of the athlete_id-only index.
        Index("ix_activity_results_athlete_started", "athlete_id", "started_at"),
    )


class ActivitySplit(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    __tablename__ = "activity_splits"

    activity_result_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activity_results.id"), nullable=False)
    split_order: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_hr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_power: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_cadence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    avg_pace: Mapped[str | None] = mapped_column(String(20), nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    split_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    lap_trigger: Mapped[str | None] = mapped_column(String(20), nullable=True)
    max_power: Mapped[int | None] = mapped_column(Integer, nullable=True)
    zone_hr: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    zone_power: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    dominant_zone: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Wall-clock offset of this lap in the gap-filled activity stream. Timer
    # duration excludes pauses and cannot safely index that stream.
    stream_offset_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ── rich-sync per-lap additions (all nullable) ──
    elevation_loss_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_gct_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_vertical_oscillation_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_stride_length_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_cadence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normalized_power: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ── pool-length rows (#319; `split_type` in transformers.base.LENGTH_SPLIT_TYPES) ──
    # FIT `length.total_strokes` and the stroke enum name; NULL on laps and on
    # idle lengths (a rest at the wall has no stroke — 0 would read as a kick set).
    stroke_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    swim_stroke: Mapped[str | None] = mapped_column(String(20), nullable=True)

    activity_result: Mapped["ActivityResult"] = relationship(back_populates="splits")

    __table_args__ = (Index("ix_activity_splits_activity_result_id", "activity_result_id"),)


# ---------------------------------------------------------------------------
# Peak effort
# ---------------------------------------------------------------------------


class PeakEffort(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    __tablename__ = "peak_efforts"

    activity_result_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activity_results.id"), nullable=False)
    sport_type: Mapped[SportType] = mapped_column(Enum(SportType), nullable=False)
    effort_type: Mapped[str] = mapped_column(String(10), nullable=False)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    # Seconds from activity start to the beginning of this peak, captured at
    # transform time while the FIT is in hand. Without it a rolling peak's
    # position is unrecoverable (splits locate laps, not arbitrary peaks), so the
    # work preceding the effort (its durability context) cannot be derived. Nothing
    # reads it outside the transform since the capability ledger went (WP30).
    # NULL means unknown, which is NOT "fresh".
    start_offset_s: Mapped[int | None] = mapped_column(Integer, nullable=True)

    activity_result: Mapped["ActivityResult"] = relationship(back_populates="peak_efforts")

    __table_args__ = (
        UniqueConstraint(
            "activity_result_id",
            "effort_type",
            "duration_seconds",
            "distance_meters",
            name="uq_peak_effort_activity_type_duration_distance",
        ),
        Index("ix_peak_efforts_activity_result_id", "activity_result_id"),
    )


class ActivityStream(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """Downsampled per-activity time series, captured at transform time while
    the FIT is in hand (the cloud round-trip strips FIT bytes afterwards).
    ``payload`` is zlib-compressed StreamPayload JSON — read via
    traen.schemas.streams.decode_stream, never directly."""

    __tablename__ = "activity_streams"

    activity_result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("activity_results.id"), nullable=False, unique=True
    )
    step_s: Mapped[int] = mapped_column(Integer, nullable=False, server_default="5")
    start_ts: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    payload: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))


# ---------------------------------------------------------------------------
# Sync run tracking
# ---------------------------------------------------------------------------


class SyncRun(AthleteScopedMixin, UUIDPrimaryKeyMixin, Base):
    """One sync attempt and what it actually did.

    Written at the END of SyncService.sync() — on FAILURE as well as success.
    That matters: while this table recorded only successes, a sync that died and
    a sync that never ran left the same evidence (none), so "broken" and "fine"
    were indistinguishable and a dead feed could run unnoticed for weeks.

    The next default sync starts from max(window_end) over runs that are not
    ``failed``, so a crashed run never advances the window — the remainder is
    re-fetched on the next attempt.

    The outcome counters exist so a run that SUCCEEDS while pulling nothing is
    visible. ``wellness_observed == 0`` across consecutive days is the signature
    of a watch that stopped reporting, which `traen.analytics.sync_health` reads.
    They are nullable because rows written before this column set existed carry
    no counts — absent means "not recorded", never zero.
    """

    __tablename__ = "sync_runs"

    window_start: Mapped[date] = mapped_column(Date, nullable=False)
    window_end: Mapped[date] = mapped_column(Date, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
    # ok | degraded | failed. "degraded" = finished, but some activity failed to
    # download or transform; it still advances the window (see the service).
    status: Mapped[str] = mapped_column(String(16), server_default="ok", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    listed_activities: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_activities: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transformed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transform_failed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fit_failures: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wellness_days_fetched: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wellness_observed: Mapped[int | None] = mapped_column(Integer, nullable=True)


# ---------------------------------------------------------------------------
# Wellness
# Enums stay in this module per spec.
# ---------------------------------------------------------------------------


class WellnessMetric(StrEnum):
    OVERNIGHT_HRV = "overnight_hrv"
    HRV_7DAY_AVG = "hrv_7day_avg"
    RESTING_HR = "resting_hr"
    SLEEP_DURATION = "sleep_duration"
    SLEEP_EFFICIENCY = "sleep_efficiency"
    SLEEP_SCORE = "sleep_score"
    STRESS_SCORE = "stress_score"
    BODY_BATTERY_HIGH = "body_battery_high"
    BODY_BATTERY_LOW = "body_battery_low"
    WEIGHT = "weight"
    ENDURANCE_SCORE = "endurance_score"


class WellnessStatus(StrEnum):
    OBSERVED = "observed"
    MISSING_DEVICE_NOT_WORN = "missing_device_not_worn"
    MISSING_WORN_NO_SIGNAL = "missing_worn_no_signal"
    MISSING_VENDOR_GAP = "missing_vendor_gap"
    NOT_AVAILABLE_IN_SOURCE = "not_available_in_source"
    UNKNOWN_MISSING_REASON = "unknown_missing_reason"


class WellnessSourceKind(StrEnum):
    DIRECT_SENSOR_ESTIMATE = "direct_sensor_estimate"
    VENDOR_DERIVED = "vendor_derived"
    VENDOR_COMPOSITE = "vendor_composite"
    DIRECT_MEASUREMENT = "direct_measurement"
    SYNTHETIC = "synthetic"


class WellnessEvidenceTier(StrEnum):
    PRIMARY_OBSERVED = "primary_observed"
    SECONDARY_OBSERVED = "secondary_observed"
    VENDOR_COMPOSITE_CONTEXT = "vendor_composite_context"
    GROUND_TRUTH = "ground_truth"


# Frozen per-metric attributes; not DB columns.
METRIC_ATTRIBUTES: dict[WellnessMetric, tuple[str, WellnessSourceKind, WellnessEvidenceTier]] = {
    WellnessMetric.OVERNIGHT_HRV: (
        "ms",
        WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
        WellnessEvidenceTier.PRIMARY_OBSERVED,
    ),
    WellnessMetric.HRV_7DAY_AVG: (
        "ms",
        WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
        WellnessEvidenceTier.PRIMARY_OBSERVED,
    ),
    WellnessMetric.RESTING_HR: ("bpm", WellnessSourceKind.VENDOR_DERIVED, WellnessEvidenceTier.PRIMARY_OBSERVED),
    WellnessMetric.SLEEP_DURATION: ("min", WellnessSourceKind.VENDOR_DERIVED, WellnessEvidenceTier.PRIMARY_OBSERVED),
    WellnessMetric.SLEEP_EFFICIENCY: (
        "ratio",
        WellnessSourceKind.VENDOR_DERIVED,
        WellnessEvidenceTier.PRIMARY_OBSERVED,
    ),
    WellnessMetric.SLEEP_SCORE: (
        "score_0_100",
        WellnessSourceKind.VENDOR_COMPOSITE,
        WellnessEvidenceTier.VENDOR_COMPOSITE_CONTEXT,
    ),
    WellnessMetric.STRESS_SCORE: (
        "score_0_100",
        WellnessSourceKind.VENDOR_COMPOSITE,
        WellnessEvidenceTier.VENDOR_COMPOSITE_CONTEXT,
    ),
    WellnessMetric.BODY_BATTERY_HIGH: (
        "score_5_100",
        WellnessSourceKind.VENDOR_COMPOSITE,
        WellnessEvidenceTier.VENDOR_COMPOSITE_CONTEXT,
    ),
    WellnessMetric.BODY_BATTERY_LOW: (
        "score_5_100",
        WellnessSourceKind.VENDOR_COMPOSITE,
        WellnessEvidenceTier.VENDOR_COMPOSITE_CONTEXT,
    ),
    WellnessMetric.WEIGHT: ("kg", WellnessSourceKind.DIRECT_MEASUREMENT, WellnessEvidenceTier.PRIMARY_OBSERVED),
    WellnessMetric.ENDURANCE_SCORE: (
        "score",
        WellnessSourceKind.VENDOR_COMPOSITE,
        WellnessEvidenceTier.VENDOR_COMPOSITE_CONTEXT,
    ),
}


class WellnessObservation(AthleteScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "wellness_observations"

    date: Mapped[date] = mapped_column(Date, nullable=False)
    metric: Mapped[WellnessMetric] = mapped_column(
        Enum(WellnessMetric, name="wellness_metric", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[WellnessStatus] = mapped_column(
        Enum(WellnessStatus, name="wellness_status", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    source_kind: Mapped[WellnessSourceKind] = mapped_column(
        Enum(WellnessSourceKind, name="wellness_source_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    evidence_tier: Mapped[WellnessEvidenceTier] = mapped_column(
        Enum(WellnessEvidenceTier, name="wellness_evidence_tier", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    quality: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source_endpoint: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    __table_args__ = (
        # Scoped by athlete: every athlete has a (date, metric) row, so a global
        # unique key would make the second athlete's sync collide on the first's
        # row (RLS hides it from the upsert SELECT but not from the unique index).
        UniqueConstraint("athlete_id", "date", "metric", name="uq_wellness_obs_date_metric"),
        Index("ix_wellness_obs_metric_date", "metric", "date"),
    )


# ---------------------------------------------------------------------------
# Training zone enums.
# NOTE: Training zones are a *derived view* computed on-the-fly from
# ThresholdAnchorCandidate rows (see traen/analytics/zones_view.py).
# They are never stored in a table — no TrainingZones ORM class exists here.
# ---------------------------------------------------------------------------


class ZoneSport(str, enum.Enum):
    BIKE = "bike"
    RUN = "run"
    SWIM = "swim"


class ZoneMetricType(str, enum.Enum):
    POWER = "power"
    HEART_RATE = "heart_rate"
    PACE = "pace"


# ---------------------------------------------------------------------------
# Threshold anchor candidates
# ---------------------------------------------------------------------------


class AnchorSport(str, enum.Enum):
    CYCLING = "cycling"
    RUNNING = "running"
    SWIMMING = "swimming"


class AnchorId(str, enum.Enum):
    FTP = "ftp"
    CRITICAL_POWER = "critical_power"
    W_PRIME = "w_prime"
    LT1_POWER = "lt1_power"
    LTHR_CYCLING = "lthr_cycling"
    HR_MAX_CYCLING = "hr_max_cycling"
    THRESHOLD_PACE = "threshold_pace"
    CRITICAL_SPEED = "critical_speed"
    D_PRIME = "d_prime"
    LT1_PACE = "lt1_pace"
    LTHR_RUNNING = "lthr_running"
    HR_MAX_RUNNING = "hr_max_running"
    CSS = "css"
    LT1_PACE_SWIM = "lt1_pace_swim"


class CandidateSourceType(str, enum.Enum):
    PROTOCOL_TEST = "protocol_test"
    LAB_TEST = "lab_test"
    RACE_DERIVED = "race_derived"
    WORKOUT_DERIVED = "workout_derived"
    SUBMAX_MODEL = "submax_model"
    VENDOR_ESTIMATE = "vendor_estimate"
    MANUAL_ENTRY = "manual_entry"


class ProtocolQuality(str, enum.Enum):
    HIGH = "high"
    ACCEPTABLE = "acceptable"
    POOR = "poor"
    UNKNOWN = "unknown"


class OutlierStatus(str, enum.Enum):
    NONE = "none"
    POSSIBLE_HIGH_OUTLIER = "possible_high_outlier"
    POSSIBLE_LOW_OUTLIER = "possible_low_outlier"
    SENSOR_ARTIFACT_SUSPECTED = "sensor_artifact_suspected"


class ThresholdAnchorCandidate(AthleteScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "threshold_anchor_candidates"

    sport: Mapped[AnchorSport] = mapped_column(Enum(AnchorSport, name="anchor_sport"), nullable=False)
    anchor_id: Mapped[AnchorId] = mapped_column(Enum(AnchorId, name="anchor_id_enum"), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(20), nullable=False)
    source_type: Mapped[CandidateSourceType] = mapped_column(
        Enum(CandidateSourceType, name="candidate_source_type"), nullable=False
    )
    source_date: Mapped[date] = mapped_column(Date, nullable=False)
    derivation_method: Mapped[str | None] = mapped_column(String(120), nullable=True)
    evidence_ref: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)
    evidence_summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    supporting_efforts_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    protocol_quality: Mapped[ProtocolQuality] = mapped_column(
        Enum(ProtocolQuality, name="protocol_quality"),
        nullable=False,
        default=ProtocolQuality.UNKNOWN,
    )
    outlier_status: Mapped[OutlierStatus] = mapped_column(
        Enum(OutlierStatus, name="outlier_status"),
        nullable=False,
        default=OutlierStatus.NONE,
    )
    sport_specificity_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        Index("ix_tac_sport_anchor_date", "sport", "anchor_id", "source_date"),
        Index("ix_tac_source_date", "source_date"),
    )
