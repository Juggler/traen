"""`thresholds()` asks the pipeline for the day-granular `as_of` every other
consumer uses — never `datetime.now()`.

`get_threshold_state` is memoized per request on its full argument set, and
its stored-candidate read and 90-day workout scan are memoized per
(sport, as_of). A bare `datetime.now()` is a microsecond-unique key, so the
tool could never share those reads with anything else in a request
(pipeline audit §2.15). `zones_view.normalise_as_of(None)` is what the dashboard
builders, the CLI and the zones read all pass.

Since #282 that value is the instant which ENDS the athlete's today, not
`time.max` stamped onto a day-number, so this file pins a zone and a clock and
asserts the literal. Doing it any other way asserts nothing: on a UTC runner the
old expression and the new one coincide exactly, so a host-dated expectation here
was green in CI and red on a +02:00 developer box — the drift this repo has paid
for twice. The zone is deliberately not CET.

Since the MCP pivot (WP4) one call reads the pipeline three times: the targeting
read, the stale-inclusive pass that finds the retest an aged-out anchor is due, and
the served zones' projection (``zones_view.get_current_training_zones``). The spy
sits on BOTH bindings of the pipeline function — ``zones_view`` binds its own at
import, so a spy on the service module alone sees that pass only when ``zones_view``
happens to be imported after it — and the count is exact, so a fourth pass cannot
land unnoticed.
"""

from __future__ import annotations

import datetime as dt

import time_machine

from traen.analytics import zones_view
from traen.analytics.threshold_state import service as threshold_service
from traen.app.tools.reads import thresholds
from traen.db.tenancy import provision_user, use_subject
from traen.timezone import use_athlete_zone

KIRITIMATI = "Pacific/Kiritimati"  # UTC+14 — at midday UTC the athlete is on the NEXT day


def test_thresholds_as_of_is_the_end_of_the_athletes_day_not_now(monkeypatch):
    provision_user("github|asof", email="asof@example.com", name="As Of")
    seen: list[tuple[str, dt.datetime]] = []
    real = threshold_service.get_threshold_state

    def spy(binding: str):
        def _spy(**kwargs):
            seen.append((binding, kwargs["as_of"]))
            return real(**kwargs)

        return _spy

    monkeypatch.setattr(threshold_service, "get_threshold_state", spy("service"))
    monkeypatch.setattr(zones_view, "get_threshold_state", spy("zones_view"))
    clock = dt.datetime(2026, 9, 6, 12, 0, tzinfo=dt.UTC)
    with time_machine.travel(clock, tick=False), use_athlete_zone(KIRITIMATI):
        with use_subject("github|asof"):
            thresholds()
            thresholds(sport="bike")

    # Local 2026-09-07 in +14 ends at 2026-09-07T09:59:59.999999Z — on every pass of
    # both calls: the targeting read and the stale pass through the service, the served
    # zones through zones_view.
    end_of_athlete_day = dt.datetime(2026, 9, 7, 9, 59, 59, 999999)
    per_call = [("service", end_of_athlete_day), ("service", end_of_athlete_day), ("zones_view", end_of_athlete_day)]
    assert seen == per_call * 2
    assert seen[0][1].tzinfo is None  # naive, like every DB datetime it is compared with
    # The value it replaced, which would have bounded the read on the UTC calendar.
    assert seen[0][1] != dt.datetime.combine(dt.date(2026, 9, 6), dt.time.max)
