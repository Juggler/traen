"""Per-user Garmin credentials at rest (step 6) — encrypted, athlete-scoped.

One singleton row per athlete (PK = ``athlete_id``), holding either route or both: the
unofficial sign-in's Garmin email + password (for the ~yearly interactive re-mint) and its
current token blob (garminconnect's ``garmin_tokens.json``, refreshed every 8 h), and the key
of Garmin's official Personal API (``traen.garmin.personal_api``, WORKLOG D219), which the
athlete pastes on the Profile screen. Every secret is stored **Fernet-encrypted**: the columns
hold ciphertext; the plaintext only ever exists inside ``traen.garmin.vault`` at the app
boundary. RLS-scoped like every athlete-owned table.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import Date, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base
from traen.db.identity import athlete_id_column


class GarminCredential(Base):
    """One athlete's encrypted Garmin credentials + current token."""

    __tablename__ = "garmin_credentials"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)  # 1:1 singleton
    # The unofficial sign-in's login; None on a row that holds only a Personal API key.
    email_enc: Mapped[str | None] = mapped_column(Text)
    password_enc: Mapped[str | None] = mapped_column(Text)
    token_enc: Mapped[str | None] = mapped_column(Text)  # garmin_tokens.json, encrypted; None until minted
    token_updated_at: Mapped[str | None] = mapped_column(Text)  # ISO — last mint/refresh (display only)
    # Monotonic counter bumped on every token write — the compare-and-swap token for
    # stale-lineage detection. A wall-clock timestamp cannot serve this role: two writes
    # inside one clock tick share a value (15.6 ms on Windows/py3.12), and NTP can step it
    # backwards, either of which lets a stale blob pass the guard and clobber a live rotation.
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)  # ISO — last credential write
    # The Personal API key (Fernet ciphertext), the expiry the athlete chose when creating it (Garmin
    # never says it again, so it is theirs to state), and when it was stored. All None until a key is.
    api_key_enc: Mapped[str | None] = mapped_column(Text)
    api_key_expires_on: Mapped[dt.date | None] = mapped_column(Date)
    api_key_saved_at: Mapped[str | None] = mapped_column(Text)  # ISO
