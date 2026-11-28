"""The seed Weekly volume's parity with Weekly load and Weekly hours is pinned on (WP24).

Runs every other day for 200 days, rides every third day and a swim a week, two drafted weeks and a
bike commute, on the Stats tests' Copenhagen Tuesday (``stats_seed``). Every value is invented. Not a
test module: it defines no ``test_*``.
"""
from __future__ import annotations

import datetime as dt

from tests.traen.pages.dashboard.stats_seed import COMMUTE, TODAY, add_activity, ride_session, run_session, week
from traen.coach.commitments import put_commitment
from traen.db.session import open_session
from traen.enums import SportType
from traen.plan.commitments import StandingCommitment

PARITY_WEEKS = {
    "2026-W40": week("2026-W40", run_session("s_pari000001", "mon", "Easy run", 45.0),
                     run_session("s_pari000002", "sun", "Long run", 80.0, "long")),
    "2026-W41": week("2026-W41", run_session("s_pari000003", "tue", "Easy run", 45.0),
                     ride_session("s_pari000004", "sat", "Long ride", 120.0)),
}


def seed_parity(seed_coach_db) -> None:
    seed_coach_db(weeks=PARITY_WEEKS)
    with open_session() as s:
        put_commitment(s, StandingCommitment.model_validate(COMMUTE))
        for back in range(1, 200):
            day = TODAY - dt.timedelta(days=back)
            if back % 2:
                add_activity(s, day, minutes=50 + back % 20, km=9.5, load=60.0 + back % 7)
            if back % 3 == 0:
                add_activity(s, day, sport=SportType.BIKE, minutes=90, km=31.0, load=80.0, hour=17)
            if back % 7 == 2:
                add_activity(s, day, sport=SportType.SWIM, minutes=45, km=2.1, load=35.0, hour=7)
