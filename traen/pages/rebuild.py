"""Pages rebuilt when their data arrives, so the next view is a hit (WP22).

**Which pages.** ``REBUILT``, in that order: Today, the current Week (the Calendar's landing, no
weeks asked), the default Grid (the Calendar's landing on a wide screen, no focus asked),
Stats/Profile and Today's question about a hard session, each only if the athlete opened that page in the last
``OPENED_WITHIN_DAYS`` days (``traen.pages.views``): a page nobody opens is never built ahead.
Session and Activity are not rebuilt: there is one per session and per activity, and which one is
opened next is not known.

**Where the write lands.** Three triggers, one function (``rebuild_pages``):

- ``sync``: the mirror-sync Job, at the end of each athlete's sync (``traen sync``), on its own vCPU;
- ``write``: the web process, from its listener on ``cache.DATA_VERSION_CHANNEL``, debounced per
  athlete, one background build at a time (``traen.app.page_rebuilder``);
- ``midnight``: the web process at each athlete's local midnight, since every stored page is keyed
  by the athlete's day; and ``boot`` / ``reconnect``, after the web's listener starts or regains its
  connection (a notification may have been missed).

Each page goes through ``cache.rebuild_page``, which builds only a page the store does not already
hold current for this build, and one build per key at a time (``traen.pages.flight``).

**The batch lock.** A writer landing a batch for one athlete holds the athlete's batch key
(``traen.db.locks.athlete_batch``): every Garmin pull, and in the Job the pull and this rebuild
after it. The web's listener leaves an athlete alone while the key is held, so it neither rebuilds
mid-pull nor repeats the Job's rebuild: when the key frees, it finds the Job's pages current.

**A lagging Job.** The deploy re-images the Job and the container from one image, so both name the
same build (``BUILD_COMMIT``). They differ while a Job run that started before a deploy is still
running (it keeps its old image), and after a deploy that re-imaged the Job but failed to roll the
container. The Job then stores its pages under its own build, which the app never serves; the web's
listener, once the athlete's batch key is free, finds its own build's pages missing and rebuilds
them. A lagging Job wastes its builds; it never makes a page stale or wrong.

**Logged.** Each page rebuilt logs ``page_rebuild`` with ``page``, ``trigger``, ``outcome``
(``cache.RebuildOutcome``) and ``duration_ms``; a rebuild that raised logs ``page_rebuild.failed``
with the error's type and SQLSTATE. The athlete is not named.
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from typing import Literal

import structlog

from traen.db.context import use_athlete
from traen.db.errors import error_fields
from traen.pages.cache import PageName, PageRequest, RebuildOutcome, cache_build, rebuild_page
from traen.pages.views import opened_pages

logger = structlog.get_logger(__name__)

#: The pages rebuilt ahead, in the order they are rebuilt (the module docstring).
REBUILT = (
    PageRequest(page=PageName.TODAY), PageRequest(page=PageName.WEEK), PageRequest(page=PageName.GRID),
    PageRequest(page=PageName.STATS), PageRequest(page=PageName.EFFORT_ASK),
)

#: A page served to the athlete within this many days is rebuilt ahead; one opened longer ago is not.
OPENED_WITHIN_DAYS = 14

#: What set a rebuild off (the module docstring).
Trigger = Literal["sync", "write", "midnight", "boot", "reconnect"]


def pages_to_rebuild() -> list[PageRequest]:
    """The ``REBUILT`` pages the athlete in scope opened recently, in order; none when the record
    cannot be read. Call inside ``use_athlete``."""
    opened = opened_pages(OPENED_WITHIN_DAYS)
    if not opened:
        return []
    return [request for request in REBUILT if request.page.value in opened]


def rebuild_one(request: PageRequest, trigger: Trigger) -> RebuildOutcome | None:
    """Rebuild one page for the athlete in scope and log it; None if the build raised. Never raises."""
    started = time.perf_counter()
    try:
        outcome = rebuild_page(request, generated_at=dt.datetime.now(dt.timezone.utc))
    except Exception as exc:  # noqa: BLE001 - a rebuild never costs the writer or the app
        # SEC: the type and SQLSTATE only; a driver's message can quote a connection string.
        error_type, sqlstate = error_fields(exc)
        logger.error("page_rebuild.failed", page=request.page.value, trigger=trigger,
                     error_type=error_type, sqlstate=sqlstate)
        return None
    if outcome != "off":
        logger.info("page_rebuild", page=request.page.value, trigger=trigger, outcome=outcome,
                    duration_ms=round((time.perf_counter() - started) * 1000, 1))
    return outcome


def rebuild_pages(athlete_id: uuid.UUID, trigger: Trigger) -> dict[str, RebuildOutcome | None]:
    """Rebuild the athlete's opened pages, in order (``pages_to_rebuild``): each page's outcome.
    Nothing while the cache is off. Never raises."""
    if cache_build() is None:
        return {}
    try:
        with use_athlete(athlete_id):
            return {request.page.value: rebuild_one(request, trigger) for request in pages_to_rebuild()}
    except Exception as exc:  # noqa: BLE001 - entering the scope can fail on a lost database
        error_type, sqlstate = error_fields(exc)
        logger.error("page_rebuild.failed", trigger=trigger, error_type=error_type, sqlstate=sqlstate)
        return {}
