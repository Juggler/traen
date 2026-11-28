"""Standing commitments — the athlete-owned store (gap 22).

ITS OWN TABLE, NOT A MACRO FIELD, and the reasons run in increasing order of
force:

1. The macro was written by `set_macro`, which was THE COACH'S TOOL (gone since WP29
   step 6c; no code writes the macro now). Storing an
   athlete-owned artifact inside a coach-written document and defending it with a
   field-diff check is the shape gap 9's injury-key finding warns about — "a
   validator that permits what the key cannot represent is not a validator". A
   separate table makes coach authorship structurally impossible instead of
   guarded.
2. A commitment needs ITS OWN HISTORY. A job change ends one commute and begins
   another, and the ended one must survive: it is the only thing that explains
   last spring's bike volume to gap 3's dose module reading a window from March. A
   macro field is overwritten in place and "what was standing then" is lost.
3. `feedback_never_delete_athlete_data` governs directly — this is data the
   athlete provided. It is ENDED (`active_to`), never deleted.

NO NATURAL KEY, deliberately, and this is where gap 20 is NOT copied. Gap 20 keys
an `AvailabilityWindow` on `(span, casefolded reason)` because a whole-document
macro resubmission arrives id-less and has to recover ids by matching; its own
note adds "do not copy this key to an entity that is cited". A commitment id IS
cited — `activity_commitment_overrides.commitment_id` — and a commitment is
written one at a time through its own path, so the pressure never arises. The
row is addressed by its primary key.

`recurrence`, `expected` and `match_rule` are JSON dumps of the Pydantic models in
`traen.plan.commitments`, which is where their semantics live. `db/` sits at the
bottom of the dependency stack and imports neither.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, Index, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, NullableJSON, UTCDateTime
from traen.db.identity import athlete_id_column


class StandingCommitmentRow(Base):
    """One declared standing commitment. Ended, never deleted."""

    __tablename__ = "standing_commitments"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)

    label: Mapped[str] = mapped_column(Text, nullable=False)
    sport: Mapped[str] = mapped_column(Text, nullable=False)
    active_from: Mapped[Date] = mapped_column(Date, nullable=False)
    #: NULL = still standing. Setting it RETIRES the commitment; there is no
    #: delete path, and a test asserts that.
    active_to: Mapped[Date | None] = mapped_column(Date, nullable=True)

    recurrence: Mapped[dict] = mapped_column(JSON, nullable=False)
    expected: Mapped[dict] = mapped_column(JSON, nullable=False)
    match_rule: Mapped[dict | None] = mapped_column(NullableJSON, nullable=True)

    load_basis: Mapped[str] = mapped_column(Text, nullable=False)
    #: No server default, matching the Pydantic model: two athletes answer
    #: differently for the same-looking commitment, and a default is a silent
    #: wrong answer in a check nobody watches.
    consumes_availability: Mapped[bool] = mapped_column(Boolean, nullable=False)

    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Minted with the id and NEVER refreshed — reads compute on demand, so a
    #: commitment declared today changes what past weeks look like, and this is
    #: the field that marks a retrofitted declaration (gap 20's finding).
    declared_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(r"id LIKE 'c\_%'", name="ck_commitment_id_prefix"),
        CheckConstraint(
            "sport IN ('run', 'bike', 'swim', 'strength', 'other')",
            name="ck_commitment_sport",
        ),
        CheckConstraint("load_basis IN ('device', 'none')", name="ck_commitment_load_basis"),
        CheckConstraint(
            "active_to IS NULL OR active_to >= active_from",
            name="ck_commitment_active_span",
        ),
        # The two halves of the load_basis contract, at the storage layer as well
        # as the model. `device` without a rule can attribute nothing, so the
        # realisation rate and the dose split silently read zero; `none` with a
        # rule would match against activities that by definition do not exist.
        CheckConstraint(
            "(load_basis = 'device') = (match_rule IS NOT NULL)",
            name="ck_commitment_match_rule_matches_basis",
        ),
        Index("ix_standing_commitments_active", "athlete_id", "active_from", "active_to"),
    )
