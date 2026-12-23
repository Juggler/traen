"""Boundary models for the post-session record (gap 9/12/15).

Two shapes, and the split is the whole point of the write path:

- :class:`SessionReportPatch` — what a surface SENDS. Every field is optional
  *and* tri-state: absent means "leave alone", an explicit value means "set",
  and an explicit ``null`` means "clear". Upsert, never create-or-fail.
- :class:`SessionReportView` — what every read surface SHOWS, including the
  per-hour fuelling rates derived from duration (the athlete counts gels, not
  rates) and the fuelling band the session's duration falls in.

**A partial record is first-class and there is no "complete" state.** No
required field, no completion meter, no follow-up ask when a record is skipped.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.enums import EffortLabel


class SessionReportPatch(BaseModel):
    """A partial write. Absent fields are untouched; explicit nulls clear.

    Bounds mirror the database CHECKs exactly, so a bad value is refused at the
    boundary AND at the database — the second is what makes the first a
    convenience rather than the only guard.
    """

    model_config = ConfigDict(extra="forbid")

    session_rpe: int | None = Field(
        default=None,
        ge=1,
        le=10,
        description=(
            "Whole-session effort, 1 (very easy) to 10 (maximal). This is the product's "
            "integer 1-10 scale, NOT Borg CR10 — CR10 anchors 0 at 'nothing at all' and "
            "every other effort input here is 1-10. Only when the athlete stated it — "
            "never inferred from the data."
        ),
    )
    feel: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Overall session wellbeing, 1 (poor) to 5 (great). Not an effort rating.",
    )
    notes: str | None = Field(default=None, max_length=2000)

    # ── the session's hardest part (D308): what a best effort in it is worth ──
    effort_label: EffortLabel | None = Field(
        default=None,
        description="How hard the hardest part was: all_out (nothing left), race or hard (not all out), or normal.",
    )
    fresh: bool | None = Field(default=None, description="Whether they were rested when that part began.")
    minutes_in_reserve: int | None = Field(
        default=None, ge=0, le=600,
        description="How many more minutes they could have held the hardest part; 0 is none.",
    )

    # ── fuelling: an execution record of a training dose, not a diet record ──
    carbs_g: float | None = Field(
        default=None, ge=0, le=2000,
        description="Total carbohydrate consumed DURING the session, in grams.",
    )
    fluid_ml: float | None = Field(
        default=None, ge=0, le=20000,
        description="Total fluid consumed DURING the session, in millilitres.",
    )
    sodium_mg: float | None = Field(
        default=None, ge=0, le=20000,
        description="Total sodium consumed DURING the session, in milligrams.",
    )
    gi_severity: int | None = Field(
        default=None, ge=0, le=10,
        description="Gastrointestinal symptom severity 0 (none) to 10 (severe). 0 is a real answer.",
    )
    gi_note: str | None = Field(default=None, max_length=500)
    fuelling_note: str | None = Field(default=None, max_length=500)

    def is_empty(self) -> bool:
        """True when the caller mentioned no field at all — a no-op, not an error."""
        return not self.model_fields_set

    def is_blank(self) -> bool:
        """True when nothing the caller mentioned carries a value.

        The dashboard card never sends an EMPTY patch: it serialises every field it
        owns on every save, as the strength form did until it learned to leave out a
        blank it never held, so an untouched form arrives as explicit nulls —
        ``{"session_rpe": null, "feel": null, "notes": null}`` — which
        :meth:`is_empty` cannot see. Against
        an existing record those nulls are clears and are honoured; against no
        record they are a blank form, and writing them mints exactly the phantom
        row the empty-patch guard exists to prevent (four of production's first
        six records were this). ``0`` is a value — a zero intake is a real answer —
        so the test is identity with ``None``, never truthiness.
        """
        return all(value is None for value in self.assignments().values())

    def assignments(self) -> dict:
        """Only the fields the caller actually mentioned, for the upsert."""
        return {name: getattr(self, name) for name in self.model_fields_set}


class SessionFuelling(BaseModel):
    """The fuelling half of a record, with the rates derived on read.

    **Nothing here is scored.** ``band`` is gap 2's consensus PLANNING band for
    the session's duration, reported so the recorded rate has context — it is
    explicitly not a target, not a requirement, and not a judgement about
    whether the athlete fuelled adequately. Gap 2 placed that band for gap 12 to
    replace with something athlete-specific, and a handful of recorded intakes
    does not establish a tolerated rate.
    """

    model_config = ConfigDict(extra="forbid")

    carbs_g: float | None = None
    fluid_ml: float | None = None
    sodium_mg: float | None = None
    #: Derived from duration, never stored — the athlete records totals.
    #: All THREE quantities get a rate. Sodium had only a total, which is not
    #: comparable between sessions of different length, so the one intake the
    #: record could not read longitudinally was the one most sensitive to
    #: duration. No target and no verdict comes with any of them.
    carbs_g_per_h: float | None = None
    fluid_ml_per_h: float | None = None
    sodium_mg_per_h: float | None = None
    gi_severity: int | None = None
    gi_note: str | None = None
    fuelling_note: str | None = None
    #: The duration band this session falls in, from `schemas/fuelling.FUELLING_BANDS`.
    band: str | None = None
    band_reference: str | None = Field(
        default=None,
        description=(
            "The consensus reference range guidance associates with this duration. "
            "A reference, never a prescription and never a statement that the "
            "recorded intake was or was not enough."
        ),
    )

    def any_recorded(self) -> bool:
        return any(
            v is not None
            for v in (self.carbs_g, self.fluid_ml, self.sodium_mg, self.gi_severity,
                      self.gi_note, self.fuelling_note)
        )


class SessionReportView(BaseModel):
    """One record as every read surface shows it."""

    model_config = ConfigDict(extra="forbid")

    activity_key: str
    session_rpe: int | None = None
    feel: int | None = None
    notes: str | None = None
    effort_label: EffortLabel | None = None
    fresh: bool | None = None
    minutes_in_reserve: int | None = None
    fuelling: SessionFuelling | None = None
    #: Who entered the record; never rewritten by a later write (G2).
    source: Literal["dashboard", "chat", "routine", "mcp"]
    #: Who made the latest write; None on rows written before G2.
    updated_by: str | None = None
    recorded_at: str
    updated_at: str

    def agent_view(self) -> dict:
        """Token-efficient MCP shape — populated fields only."""
        view = self.model_dump(exclude_none=True)
        fuelling = view.get("fuelling")
        if fuelling is not None and not SessionFuelling(**fuelling).any_recorded():
            view.pop("fuelling", None)
        return view


class WatchEffort(BaseModel):
    """The watch's effort and feel for one activity on the record's scales, as the dashboard's
    record shows them (``traen.analytics.efficiency.watch_effort``). Never stored."""

    model_config = ConfigDict(extra="forbid")

    session_rpe: int | None = None
    feel: int | None = None


class InternalLoad(BaseModel):
    """Session-RPE load: the athlete's effort rating times the session's minutes.

    **What this number is:** the session-RPE load construct (Foster), in
    arbitrary units — computed here from this product's 1-10 rating rather than
    a true CR10, so it is Foster's *form* and not his exact scale.

    **What it is not**, and every rendering says so:

    - it is NOT comparable with ``ActivityResult.load_score`` — different scale,
      different construct. Nothing sums or ratios the two;
    - it is NOT an intensity. A long easy session and a short hard one can
      produce the same number. That is a known property of the measure, which is
      why it is never reported without both of its inputs;
    - it is NOT Foster's monotony or strain. The retired ``load-management`` skill
      defines those on session-RPE and ``analytics/load.py`` computes them from
      ``load_score``; this spec does not repoint them, and naming this number
      after them would be exactly that presentation-layer overclaim;
    - it is NOT a fitness state, a projection, or a readiness signal.
    """

    model_config = ConfigDict(extra="forbid")

    session_rpe: float
    rpe_source: str
    duration_minutes: int
    session_rpe_load: float

    @model_validator(mode="after")
    def _consistent(self) -> "InternalLoad":
        expected = round(self.session_rpe * self.duration_minutes, 1)
        if abs(self.session_rpe_load - expected) > 0.05:
            raise ValueError("session_rpe_load must be session_rpe * duration_minutes")
        return self

    @property
    def statement(self) -> str:
        """The one-line rendering. Says what it is and what it is not, because a
        bare number beside ``load_score`` reads as comparable with it."""
        return (
            f"session-RPE load {self.session_rpe_load:g} "
            f"(RPE {self.session_rpe:g} x {self.duration_minutes} min, "
            f"source {self.rpe_source}) — arbitrary units, not comparable with load_score"
        )
