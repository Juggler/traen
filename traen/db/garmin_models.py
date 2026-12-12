"""The athlete's Garmin Personal API key at rest — encrypted, athlete-scoped.

One singleton row per athlete (PK = ``athlete_id``) holding the key of Garmin's official Personal
API (``traen.garmin.personal_api``, WORKLOG D219), which the athlete pastes on the Profile screen,
with the expiry they chose and when they stored it. The key is stored **Fernet-encrypted**: the
column holds ciphertext; the plaintext only ever exists inside ``traen.garmin.vault`` at the app
boundary. RLS-scoped like every athlete-owned table. The retired unofficial sign-in's columns left
the table with migration ``faa863afeb58`` (WORKLOG D272).
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Date, Text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base
from traen.db.identity import athlete_id_column


class GarminCredential(Base):
    """One athlete's encrypted Garmin Personal API key."""

    __tablename__ = "garmin_credentials"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)  # 1:1 singleton
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)  # ISO — last write to the row
    # The Personal API key (Fernet ciphertext), the expiry the athlete chose when creating it (Garmin
    # never says it again, so it is theirs to state), and when it was stored. All None until a key is.
    api_key_enc: Mapped[str | None] = mapped_column(Text)
    api_key_expires_on: Mapped[dt.date | None] = mapped_column(Date)
    api_key_saved_at: Mapped[str | None] = mapped_column(Text)  # ISO
