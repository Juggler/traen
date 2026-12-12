"""The athlete's Garmin Personal API key at rest — encrypted, athlete-scoped.

One singleton row per athlete (PK = ``athlete_id``) holding the key of Garmin's official Personal
API (``traen.garmin.personal_api``, WORKLOG D219), which the athlete pastes on the Profile screen,
with the expiry they chose and when they stored it. The key is stored **Fernet-encrypted**: the
column holds ciphertext; the plaintext only ever exists inside ``traen.garmin.vault`` at the app
boundary. RLS-scoped like every athlete-owned table.

The retired unofficial sign-in's columns (``RETIRED_SIGN_IN_COLUMNS``: its Garmin email and
password, its token and the token's stamp and counter) stay in the table but are not mapped, so no
query names them and a later migration can drop them while this image runs (WORKLOG D272, D105).
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Column, Date, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base
from traen.db.identity import athlete_id_column

#: The unofficial sign-in's columns, retired with it (WORKLOG D272): in the table, never mapped.
RETIRED_SIGN_IN_COLUMNS = ("email_enc", "password_enc", "token_enc", "token_updated_at", "token_version")


class GarminCredential(Base):
    """One athlete's encrypted Garmin Personal API key."""

    __tablename__ = "garmin_credentials"
    __mapper_args__ = {"exclude_properties": list(RETIRED_SIGN_IN_COLUMNS)}

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)  # 1:1 singleton
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)  # ISO — last write to the row
    # The Personal API key (Fernet ciphertext), the expiry the athlete chose when creating it (Garmin
    # never says it again, so it is theirs to state), and when it was stored. All None until a key is.
    api_key_enc: Mapped[str | None] = mapped_column(Text)
    api_key_expires_on: Mapped[dt.date | None] = mapped_column(Date)
    api_key_saved_at: Mapped[str | None] = mapped_column(Text)  # ISO

    # The retired sign-in's columns, in the table for the migrations' sake and unmapped.
    email_enc = Column(Text)
    password_enc = Column(Text)
    token_enc = Column(Text)
    token_updated_at = Column(Text)
    token_version = Column(Integer, nullable=False, default=0, server_default="0")
