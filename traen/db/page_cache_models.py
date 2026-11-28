"""The page cache's tables: the athlete's data version and the stored pages (WP21), and when each
page was last served (WP22).

All are derived. Nothing here is athlete data: deleting a row only makes the next view of a page
build it again, or a page wait for its next view to be rebuilt ahead (``traen.pages.cache`` and
``traen.pages.rebuild``, which own how they are read and written, and say why).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, Date, ForeignKey, LargeBinary, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from traen.db.base import Base, UTCDateTime
from traen.db.identity import athlete_id_column


class AthleteDataVersion(Base):
    """How many committed writes to the data a page reads this athlete has had.

    Written only by the database trigger ``bump_athlete_data_version`` (migration ``e3b7c5a9d2f4``),
    once per transaction that changed one of the athlete's rows a page reads. Unscoped, like
    ``athletes``: the trigger writes it for whichever athlete a row belongs to. No row reads as 0.
    """

    __tablename__ = "athlete_data_versions"

    athlete_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("athletes.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PageCacheEntry(Base):
    """One stored page: its JSON (UTF-8), as the page's builder returned it.

    Keyed per athlete by the page and its parameters; served only while ``as_of``, ``zone``,
    ``build`` and ``data_version`` all still name the request's (``traen.pages.cache``).

    The read-only role reads this table only by the columns listed in
    ``traen.db.readonly_grants.COLUMN_FENCED_TABLES``: ``payload`` is closed to it, and so is a new
    column until it is listed there (``test_readonly_grants`` holds the lists to these columns).
    ``params`` is readable, so it holds ids and weeks only, never an item's kind or any text: a page
    over the fenced item store keys on an item id, never on what the item says.
    """

    __tablename__ = "page_cache"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    page: Mapped[str] = mapped_column(Text, primary_key=True)
    params: Mapped[str] = mapped_column(Text, primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    zone: Mapped[str] = mapped_column(Text, nullable=False)
    build: Mapped[str] = mapped_column(Text, nullable=False)
    data_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    built_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)


class PageView(Base):
    """When a page was last served to the athlete: what tells a rebuild the page is opened (WP22).

    Written by ``traen.pages.cache.serve_page`` at most once an hour per page and process, read by
    ``traen.pages.rebuild`` (migration ``b9d4e1f7a3c2``). No page reads it, so writing it moves no
    data version.
    """

    __tablename__ = "page_views"

    athlete_id: Mapped[uuid.UUID] = athlete_id_column(primary_key=True)
    page: Mapped[str] = mapped_column(Text, primary_key=True)
    last_served_at: Mapped[datetime] = mapped_column(UTCDateTime, server_default=func.now(), nullable=False)
