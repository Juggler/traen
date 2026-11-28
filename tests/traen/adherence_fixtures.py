"""A session of reps, its recording and the comparator's verdict on it, built by the real comparator.

The comparator (``adherence.classify``) states every target delta as a FRACTION under a ``_pct``
name (0.05 is +5 %; ``execution._round_pct`` says so). A hand-written dict is free to store a
percent instead, a shape the comparator never writes, which is how the execution-flag tests
passed while the flags compared the fraction with a percent gate and never fired on real data
(bug hunt BH-21). So a test that needs a comparison builds it here: :func:`stored_adherence` as a
dict, or its two halves for a database test whose reads recompute it, :func:`rep_structure_yaml`
for the planned session (:func:`seed_rep_sessions` plans them) and :func:`rep_analysis` for the
activity's ``interval_analysis``.

Not a test module: it defines no ``test_*`` function (the ``test-discovery`` check).
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Sequence

from traen.analytics.adherence import adherence_to_dict, classify
from traen.enums import SportType

#: The anchors the prescriptions are resolved against (``build_threshold_dict``'s keys).
METRICS: dict[str, float] = {"ftp": 250.0, "lthr_bike": 160.0, "lthr_run": 165.0, "threshold_speed": 4.0}

#: Per named anchor: the profile key it is read from, and the bout field the comparator
#: compares against it.
_MEASURED: dict[str, tuple[str, str]] = {
    "ftp": ("ftp", "avg_power"),
    "lthr_bike": ("lthr_bike", "avg_hr"),
    "lthr_run": ("lthr_run", "avg_hr"),
    "threshold_pace": ("threshold_speed", "avg_speed"),
}

REP_S = 300
REST_S = 180


def rep_structure(*sets: Sequence[float], of: str = "ftp", percent: float = 100.0) -> list[dict]:
    """The prescription's ``session_structure``: one ``repeat`` of 5-min reps at ``percent`` % of ``of``,
    3 min easy between, per entry of ``sets`` (each rep's delta, of which only the count is read here)."""
    return [
        {
            "type": "repeat",
            "repeat": {"count": len(deltas)},
            "children": [
                {
                    "type": "segment", "intent": "work", "name": "rep",
                    "prescription": {"mode": "time", "time_minutes": REP_S / 60},
                    "targets": {"intensity": {"percent": percent, "of": of}},
                },
                {
                    "type": "segment", "intent": "recovery", "name": "easy",
                    "prescription": {"mode": "time", "time_minutes": REST_S / 60},
                },
            ],
        }
        for deltas in sets
    ]


def rep_structure_yaml(*sets: Sequence[float], of: str = "ftp", percent: float = 100.0) -> str:
    """:func:`rep_structure` as the ``structure_yaml`` of ``audit_yaml.endurance_session``."""
    lines: list[str] = []
    for deltas in sets:
        lines += [
            "        - type: repeat",
            "          name: reps",
            "          intent: work",
            f"          repeat: {{count: {len(deltas)}}}",
            "          children:",
            "            - type: segment",
            "              intent: work",
            "              name: rep",
            f"              prescription: {{mode: time, time_minutes: {REP_S / 60:g}}}",
            f"              targets: {{intensity: {{percent: {percent:g}, of: {of}}}}}",
            "            - type: segment",
            "              intent: recovery",
            "              name: easy",
            f"              prescription: {{mode: time, time_minutes: {REST_S / 60:g}}}",
        ]
    return "\n".join(lines) + "\n"


def rep_analysis(
    *sets: Sequence[float], of: str = "ftp", percent: float = 100.0, metrics: dict[str, float] | None = None,
) -> dict:
    """The recording's ``interval_analysis``: every rep of ``sets`` detected as a bout, each its
    ``delta`` (a fraction: 0.08 is 8 % over, -0.08 8 % under) off its target on ``metrics``."""
    profile = dict(METRICS if metrics is None else metrics)
    key, field = _MEASURED[of]
    target = profile[key] * percent / 100.0
    bouts: list[dict] = []
    clock = 0
    for deltas in sets:
        for delta in deltas:
            bouts.append({
                "order": len(bouts) + 1, "start_sec": clock, "end_sec": clock + REP_S, "duration_sec": REP_S,
                field: target * (1.0 + delta),
            })
            clock += REP_S + REST_S
    recoveries = [{"order": i + 1, "duration_sec": REST_S} for i in range(len(bouts) - 1)]
    return {"sets": [{"set_order": 1, "bouts": bouts, "recoveries": recoveries}]}


def stored_adherence(
    *sets: Sequence[float],
    of: str = "ftp",
    percent: float = 100.0,
    sport: SportType = SportType.BIKE,
    metrics: dict[str, float] | None = None,
) -> dict:
    """The comparator's verdict on one session of 5-min reps at ``percent`` % of ``of``
    (:func:`rep_structure`) recorded as :func:`rep_analysis`, as the JSON column and every
    session report hold it (enums as strings)."""
    profile = dict(METRICS if metrics is None else metrics)
    result = classify(
        sport=sport, session_structure=rep_structure(*sets, of=of, percent=percent),
        interval_analysis=rep_analysis(*sets, of=of, percent=percent, metrics=profile), athlete_metrics=profile,
    )
    return json.loads(json.dumps(adherence_to_dict(result)))


def seed_rep_sessions(
    days: Sequence[dt.date], *deltas: Sequence[float], sport: str = "bike", of: str = "ftp", percent: float = 100.0,
) -> dict[dt.date, str]:
    """A planned session of :func:`rep_structure` (``deltas`` sets its reps) on each of ``days``,
    seeded through the plan's write path, one week at a time: ``{day -> its session id}``, the link a
    test's activity on that day carries. Runs in the caller's athlete scope."""
    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_seed import seed_week
    from traen.plan.dates import WEEKDAY_CODES, iso_week_of

    ids = {day: f"s_r{day:%Y%m%d}0" for day in days}
    by_week: dict[str, list[str]] = {}
    for day in days:
        by_week.setdefault(iso_week_of(day), []).append(endurance_session(
            sport=sport, day=WEEKDAY_CODES[day.weekday()], minutes=REP_S / 60 * sum(map(len, deltas)) + 10,
            workout_type="endurance" if sport == "bike" else "easy", sid=ids[day], title="Reps",
            structure_yaml=rep_structure_yaml(*deltas, of=of, percent=percent),
        ))
    for week, sessions in by_week.items():
        seed_week(week_yaml(week, sessions))
    return ids


def seed_done_reps(
    days: Sequence[dt.date], *deltas: Sequence[float], at: dt.time = dt.time(7, 0), ftp: float | None = METRICS["ftp"],
    **fields,
) -> None:
    """On each of ``days``, a planned ride of :func:`rep_structure` at 100 % of FTP
    (:func:`seed_rep_sessions`) and a ride at ``at`` UTC that did it as ``deltas`` say
    (:func:`rep_analysis`), linked to it; with ``ftp``, that FTP on file from ten days before the
    first (``session_analysis_fixtures.anchor_candidate``). The setup of a test whose reads compare a
    ride with its session: the execution flags, the week review, ``activity_detail``. Runs in the
    caller's athlete scope; ``fields`` are every ride's other columns (``add_activity``'s)."""
    from tests.traen.activity_fixtures import add_activity
    from tests.traen.session_analysis_fixtures import anchor_candidate
    from traen.db.models import AnchorId, AnchorSport
    from traen.db.session import open_session

    ids = seed_rep_sessions(days, *deltas)
    with open_session() as s:
        if ftp is not None:
            anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=ftp, unit="W", day=min(days))
        for day in days:
            add_activity(s, dt.datetime.combine(day, at), sport=SportType.BIKE, planned_session_id=ids[day],
                         interval_analysis=rep_analysis(*deltas, metrics={"ftp": ftp or METRICS["ftp"]}), **fields)
        s.commit()
