"""The post-session record — what the athlete says about a session (gap 9/12/15).

**This is not a second completion store.** That a session happened, how long it
lasted and what it loaded stays where it is: ``RawActivity`` ->
``ActivityResult``, through :mod:`traen.sync.manual` for a self-report and the
Garmin pipeline for a device recording. **Only a row attached to an activity says
anything about a session**, and what it says is the athlete's account of a session the
completion store already knows about, so no row here can assert that a session took place.

**A detached row says nothing to anyone (OD-8).** Un-ticking a session, or deleting a
self-report, deletes the activity; the athlete's words about it are never deleted
(:meth:`SessionReport.detach`). The row stays with ``raw_activity_id`` NULL, naming the
activity key it was on and, when it had one, the planned session it came from. Every
reader keys on the ``raw_activity_id`` of an activity it already holds, so no read reaches
such a row; ``session-report-detached`` keeps it that way, and the only reads of one are
``traen.db.scoped``'s two, which find a row to re-attach. A new tick of the session brings
it back (``traen.sync.manual.materialize_completion``), and a recording that is the session
picks it up (``session_reports.pick_up_detached_report``), neither ever over a report already
attached. What the activity's own payload held, its strength sets first of all, stays too, in a
table of its own (``traen.db.models.WithdrawnActivity``): a log with no words has no row here.

The table exists for one reason:

**``ActivityResult`` cannot hold athlete-provided data for a device-synced
session.** ``rpe``/``feel``/``athlete_notes``/``strength_sets`` on that row are
re-derived from ``RawActivity.raw_data`` by every transform. For a manual raw
that works, because the raw *is* the athlete's report. For a Garmin raw it
cannot: the raw is Garmin's payload, a re-sync overwrites it
(``sync/fetch.py``), and the Garmin transformer never sets ``rpe`` at all
(``transformers/base.py`` says so in a comment). So a device-synced session has
never had a durable place for the athlete's own RPE, at any surface — which is
the mechanism of gap 9 in this codebase, not merely sparse reporting.

**The key is ``raw_activity_id``, and that choice is load-bearing.**
``ActivityResult.id`` is destroyed and re-minted by every transform
(``_transform_raw`` deletes the row and inserts a fresh one), so a record keyed
on it is orphaned by ``traen db retransform``. ``RawActivity`` rows are updated
in place and never re-created, by both a re-sync and a retransform. This is not
theoretical: the 2026-07-31 backfill stranded gap 1's capability observations
for exactly this reason, their evidence key being ``peak:{ActivityResult.id}:…``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import get_args

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm.attributes import flag_modified

from traen.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin
from traen.db.identity import AthleteScopedMixin
from traen.enums import EffortLabel

#: Where a record came from. Not a trust tier — every source is the athlete
#: (``chat`` and ``routine`` are older rows from the deleted in-app agents, the
#: latter an agent transcribing what the athlete told it), and
#: nothing reads this to weight a value. It exists so a surface that stops
#: producing records is visible.
SESSION_REPORT_SOURCES = ("dashboard", "chat", "routine", "mcp")


class SessionReport(AthleteScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One athlete's account of one session. Every field is optional.

    **A partial record is first-class.** There is no "complete" state, no
    required field and no completion meter: a record holding only ``notes`` is a
    record, and a session with no record is not an error and produces no
    follow-up question. Sparse-but-real beats a fifteen-field form nobody fills,
    because gap 3's dose would then compute an RPE mean over a third of its
    sessions — which its own spec says *"would be worse than one carrying none"*.
    """

    __tablename__ = "session_reports"

    #: The activity this is the account of; NULL on a detached row (the module docstring).
    raw_activity_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("raw_activities.id"), nullable=True
    )

    # ── where a detached row came from; NULL on every attached row ───────────
    #: The ``provider_activity_id`` it was on, which names nothing any more.
    detached_from_key: Mapped[str | None] = mapped_column(Text)
    #: The planned session's durable ``s_`` id, what a re-tick and a recording find it by. NULL
    #: when it had none: a self-report of no planned session has nothing to come back to.
    detached_from_session: Mapped[str | None] = mapped_column(Text)
    #: When the activity was taken back. ``updated_at`` stays when the athlete last wrote.
    detached_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime)

    # ── the core: offered for every sport, on every surface ──────────────────
    #: Whole-session effort on this product's 1-10 scale. THE field of this gap.
    #:
    #: **Deliberately 1-10, and deliberately NOT called Borg CR10.** The true
    #: CR10 anchors 0 at "nothing at all", so a 0-10 field is the faithful one —
    #: but every existing effort input here is 1-10 (`ManualActivityLog.rpe`,
    #: `StrengthCompletionLog.rpe`, and `workout_rpe`'s 10-100 device encoding,
    #: which cannot represent 0 either). Introducing 0 on this one field would
    #: fork the product scale for the sake of a name. So the floor stays 1 and
    #: the name goes: this is an integer 1-10 session-effort rating. A genuinely
    #: zero-effort completion is a session that did not happen, and has no
    #: record rather than a record of 0.
    #:
    #: Deliberately NOT a new column on ActivityResult and NOT a third RPE
    #: number: ``ActivityResult.rpe`` is the manual load ladder's input (1-10)
    #: and ``ActivityResult.workout_rpe`` is Garmin's own copy (CR10 x 10).
    #: ``analytics/efficiency.py::reported_rpe`` is the one resolution chain and
    #: this becomes its first rung.
    session_rpe: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Session wellbeing, 1 (poor) to 5 (great) — the athlete-facing scale the
    #: strength capture form has always used. Distinct construct from RPE and in
    #: the opposite direction; never a fallback for it.
    feel: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── the hardest part: what a best effort in the recording is worth (D308) ─
    #
    # A recording shows what was held, never whether more was there: a 20-minute best is a
    # maximum, a floor under one or nothing at all, and only the athlete knows which. Three
    # answers about the session's hardest part, asked for a run or a ride. Nothing reads them
    # as a rating of the whole session (``session_rpe``) and no load or threshold moves on them.
    #: How hard the hardest part was: ``traen.enums.EffortLabel`` says what each word claims.
    effort_label: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Whether they were rested when that part began. A failed rep says nothing of fitness on tired legs.
    fresh: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: How many more minutes they could have held it, 0 for none: the estimated time limit
    #: (E-S280), judged in ratios, so the form offers 0, 1, 2, 5, 10, 20, 30 and 60. Never above 0
    #: beside ``all_out`` (``put_session_report`` keeps the two apart).
    minutes_in_reserve: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # ── the fuelling block: rendered only behind the duration trigger ────────
    #
    # An execution record of a training dose, NOT a diet record. Intake DURING
    # the session only: no pre-session meal, no daily intake, no body mass. The
    # served body-composition doctrine is explicit that food logging "helps some
    # and harms others" and must not be recommended to anyone with disordered-
    # eating risk, so the scope is bounded here rather than by convention.
    #
    # Nothing scores these. `schemas/fuelling.FUELLING_BANDS` is a consensus PLANNING band
    # placed there for gap 12 to replace with something athlete-specific, and a
    # handful of recorded intakes does not establish a tolerated rate. Per-hour
    # rates are derived from duration on read; the athlete counts gels.
    carbs_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    fluid_ml: Mapped[float | None] = mapped_column(Float, nullable=True)
    sodium_mg: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: GI symptom severity 0-10, where 0 is explicitly "none" rather than
    #: "not reported" — which is why the floor is 0 and NULL still means unasked.
    gi_severity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gi_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    fuelling_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Who ENTERED the record; never rewritten after (G2).
    source: Mapped[str] = mapped_column(Text, nullable=False)
    #: Who made the latest write (``dashboard`` or ``mcp``; older rows also hold
    #: ``chat`` and ``routine:<name>``). NULL on rows written before G2.
    updated_by: Mapped[str | None] = mapped_column(Text)
    #: When the athlete last wrote words in the app (a note, a stomach or a fuelling note), not a rating alone: what a
    #: look between two reviews goes by (``traen.coach.events``). NULL on rows written before it.
    words_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        # One record per activity, per athlete. The upsert target. NULLs are distinct, so it
        # holds for attached rows and admits any number of detached ones.
        UniqueConstraint("athlete_id", "raw_activity_id", name="uq_session_report_raw"),
        # Attached, or naming where it came from: nothing in between.
        CheckConstraint(
            "(raw_activity_id IS NOT NULL AND detached_from_key IS NULL AND detached_from_session IS NULL "
            "AND detached_at IS NULL) "
            "OR (raw_activity_id IS NULL AND detached_from_key IS NOT NULL AND detached_at IS NOT NULL)",
            name="ck_session_report_attached_or_detached",
        ),
        CheckConstraint(
            "session_rpe IS NULL OR (session_rpe BETWEEN 1 AND 10)",
            name="ck_session_report_rpe_range",
        ),
        CheckConstraint(
            "feel IS NULL OR (feel BETWEEN 1 AND 5)",
            name="ck_session_report_feel_range",
        ),
        CheckConstraint(
            "effort_label IS NULL OR effort_label IN ('" + "', '".join(get_args(EffortLabel)) + "')",
            name="ck_session_report_effort_label",
        ),
        CheckConstraint(
            "minutes_in_reserve IS NULL OR (minutes_in_reserve BETWEEN 0 AND 600)",
            name="ck_session_report_minutes_in_reserve_range",
        ),
        CheckConstraint(
            "gi_severity IS NULL OR (gi_severity BETWEEN 0 AND 10)",
            name="ck_session_report_gi_range",
        ),
        CheckConstraint(
            "carbs_g IS NULL OR carbs_g >= 0",
            name="ck_session_report_carbs_nonneg",
        ),
        CheckConstraint(
            "fluid_ml IS NULL OR fluid_ml >= 0",
            name="ck_session_report_fluid_nonneg",
        ),
        CheckConstraint(
            "sodium_mg IS NULL OR sodium_mg >= 0",
            name="ck_session_report_sodium_nonneg",
        ),
        CheckConstraint(
            "source IN ('" + "', '".join(SESSION_REPORT_SOURCES) + "')",
            name="ck_session_report_source",
        ),
    )

    def detach(self, *, activity_key: str, session_id: str | None) -> None:
        """Let go of the activity, which is about to be deleted. Flush before deleting its raw.

        Not the athlete writing, so the stamp and the writer stay (``list_interactions`` reads a
        record by when it was written), as they do when supersession moves a record."""
        stamp = self.updated_at
        self.raw_activity_id = None
        self.detached_from_key = activity_key
        self.detached_from_session = session_id
        self.detached_at = func.now()
        self.updated_at = stamp  # the UPDATE would otherwise take `onupdate=now()`
        flag_modified(self, "updated_at")

    def attach(self, raw_activity_id: uuid.UUID) -> None:
        """Become the account of an activity again. Not a write either (:meth:`detach`)."""
        stamp = self.updated_at
        self.raw_activity_id = raw_activity_id
        self.detached_from_key = None
        self.detached_from_session = None
        self.detached_at = None
        self.updated_at = stamp
        flag_modified(self, "updated_at")
