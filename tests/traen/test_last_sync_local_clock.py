"""The last sync is printed on the athlete's clock (BH-38): ``athlete_overview``'s coverage
line.

``SyncRun.completed_at`` is a ``UTCDateTime`` column, so it reads back as NAIVE UTC. A
naive ``.astimezone(zone)`` takes it for process-local time, and the deployment pins
the process to ``Europe/Copenhagen``: the conversion was an identity, and a sync at
05:00Z (07:00 in Copenhagen) printed "05:00 local" on every call in production.

**The trap these tests are written around.** ``time_machine`` sets the process ``TZ``
from its destination: a ``ZoneInfo`` destination installs that zone, and a UTC-aware one
installs ``UTC``. Under ``TZ=UTC`` a naive UTC value IS process-local, so the broken
conversion answers 07:00 and the same assertion passes on the bug. So every clock here
is a ``ZoneInfo("Europe/Copenhagen")`` instant — the process zone production runs in.
Monkeypatching ``traen.timezone.local_zone`` would not help: a naive ``.astimezone()``
reads the C library's zone, not that function.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import time_machine

from traen.db.context import use_athlete
from traen.db.models import SyncRun
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject

CPH = ZoneInfo("Europe/Copenhagen")
#: Wednesday 2026-10-14, midday in Copenhagen (CEST, +02:00).
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
#: 05:00Z, read back naive as the column returns it: 07:00 on the athlete's clock.
SYNCED = dt.datetime(2026, 10, 14, 5, 0)
EXPECTED = "last sync 2026-10-14 07:00 local"


def _synced(athlete) -> None:
    with use_athlete(athlete), open_session() as s:
        s.add(SyncRun(window_start=dt.date(2026, 10, 13), window_end=dt.date(2026, 10, 14),
                      completed_at=SYNCED, status="ok"))


def test_the_overview_coverage_line_prints_the_last_sync_on_the_athletes_clock():
    from tests.traen.analytics.overview.test_overview_brief import SUBJECT, _seed
    from traen.app import tools

    with time_machine.travel(CLOCK, tick=False):
        athlete = provision_user(SUBJECT)
        _seed(athlete, days=10)
        _synced(athlete)
        with use_subject(SUBJECT):
            result = tools.athlete_overview(sections=["coverage"])
    assert EXPECTED in result["text"], next(
        (line for line in result["text"].splitlines() if "last sync" in line), result["text"][:400])

