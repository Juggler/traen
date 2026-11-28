"""Session matching — maps completed activities to prescribed sessions.

Returns the matched session's id (a ``SessionMatch``). A candidate is:
- EXACT: same date and same sport, ranked first (confidence 1.0)
- DATE_SHIFTED: ±1 day, same sport (confidence 0.7, a reschedule)
and an activity with neither is unplanned (a different sport is never a candidate).

Week-local: the candidates are the sessions of the activity's own ISO week, the
only week the callers hand in (``traen.plan.match_source.prescribed_sessions_for_date``),
so ±1 day never crosses a week boundary. A Sunday session done on the Monday after,
or a Monday session done the Sunday before, is no candidate, and the week reader,
which claims only its own week's activities (``traen.analytics.week``), agrees.

Sport-strict: an activity can only match a plan session of the same sport.
A run never matches a swim plan session; if a swim was planned and a run was
executed instead, the swim is MISSED and the run is UNPLANNED.

Same-day matches are trusted on the calendar alone: a bailed or badly executed
session on its planned day must still link, because the adherence record of a
poor execution is the point of linking. A DATE_SHIFTED match is different — it
is an *inference* that the athlete moved the session, and a wrong inference
costs another session its record (the 2026-08-19 incident: a short commute ride
claimed the next day's hour-long FTP test, and the real test then read
unplanned). So a shifted claim needs the activity to look like the session:

- The activity's duration must be plausible against the planned duration
  (within ``SHIFTED_DURATION_RATIO`` in either direction, when both are known).
- A ``workout_type: test`` session is never claimed from the day BEFORE its
  planned day — a test is anchored to its protocol day, and claiming it early
  reports the test as executed before it was ridden.
- A test claimed the day AFTER additionally needs a lap near the protocol's
  anchor duration when the protocol has one (``protocol_targets``) and the
  activity has lap data. Deliberately laps, not work-classified laps: split
  classification degrades to ``unclassified`` whenever zones are missing, and
  a day-late real test must not be unmatchable for want of the very anchor it
  exists to produce.

When several sessions survive the gates, duration fit ranks them (closest
planned duration wins within a match type), so a double day resolves by
evidence rather than plan-file order. Two activities can still both claim one
session across sync runs — sync matches each activity independently and cannot
see the future — so the read side owns claim resolution
(``traen.analytics.week._build_planned_summary``), picking one claimant by the
same fit ordering.
"""

from __future__ import annotations

from datetime import date, timedelta

from traen.schemas.signal import SessionMatch

# A DATE_SHIFTED claim requires the executed duration within this factor of the
# planned duration, in either direction (0.6× – 1.67×). Wide enough for a moved
# session cut short or extended; narrow enough that a commute cannot claim a
# session twice its length (28 min vs 57 min = 0.49×, the incident's ratio).
SHIFTED_DURATION_RATIO = 0.6

# A lap counts as a protocol's anchor effort when within this fraction of the
# protocol's target duration. Looser than the extractor's ±30 s on purpose:
# this gates the LINK (was this ride plausibly the test?), not the value.
_TEST_LAP_TOLERANCE = 0.25


def match_session(
    activity_type: str,
    activity_date: date,
    prescribed_sessions: list[dict],
    *,
    duration_minutes: float | None,
    lap_seconds: list[int] | None = None,
    protocol_targets: dict[str, int] | None = None,
) -> SessionMatch:
    """Match one activity to the week's prescribed sessions (see module doc).

    ``duration_minutes``/``lap_seconds`` describe the ACTIVITY; ``None``/empty
    means unknown (a summary-only or manual row) and relaxes the gates that
    would need it. ``protocol_targets`` maps ``test_protocol_id`` → anchor
    duration in seconds (the caller supplies it from
    ``PROTOCOL_EXTRACTION_RULES`` so this module stays a leaf).
    """
    # (confidence, duration_gap, session) — sorted by confidence desc then gap
    # asc; the sort is stable, so wholly unranked ties keep plan-file order.
    candidates: list[tuple[float, float, dict]] = []

    for session in prescribed_sessions:
        if session["session_type"] != activity_type:
            continue  # cross-sport: never a candidate

        session_date = _session_date(session["week_start"], session["day_of_week"])
        date_delta = (activity_date - session_date).days
        if abs(date_delta) > 1:
            continue

        planned_minutes = session.get("duration_minutes")
        gap = _duration_gap(duration_minutes, planned_minutes)

        if date_delta == 0:
            candidates.append((1.0, gap, session))
            continue

        # DATE_SHIFTED: an inference, so it needs the evidence gates.
        is_test = _extract_workout_type(session) == "test"
        if is_test and date_delta < 0:
            continue  # never claim a test before its planned day
        if not _duration_plausible(duration_minutes, planned_minutes):
            continue
        if is_test and not _test_shaped(session, lap_seconds, protocol_targets):
            continue
        candidates.append((0.7, gap, session))

    if not candidates:
        return SessionMatch(session_id=None)
    candidates.sort(key=lambda c: (-c[0], c[1]))
    return SessionMatch(session_id=candidates[0][2]["id"])


def _duration_gap(actual: float | None, planned: float | None) -> float:
    """Relative duration mismatch for ranking; unknown ranks last."""
    if actual is None or planned is None or planned <= 0:
        return float("inf")
    return abs(actual - planned) / planned


def _duration_plausible(actual: float | None, planned: float | None) -> bool:
    if actual is None or planned is None or planned <= 0:
        return True  # nothing to judge against — keep the date+sport behavior
    ratio = actual / planned
    return SHIFTED_DURATION_RATIO <= ratio <= 1.0 / SHIFTED_DURATION_RATIO


def _test_shaped(
    session: dict,
    lap_seconds: list[int] | None,
    protocol_targets: dict[str, int] | None,
) -> bool:
    """Does the activity carry a lap near the session's protocol anchor?

    True when unjudgeable — no protocol id, no anchor duration for it, or no
    lap data on the activity (the duration gate has already passed by then).
    """
    protocol_id = _extract_test_protocol_id(session)
    target = (protocol_targets or {}).get(protocol_id or "")
    if target is None or not lap_seconds:
        return True
    tolerance = target * _TEST_LAP_TOLERANCE
    return any(abs(lap - target) <= tolerance for lap in lap_seconds)


def _extract_workout_type(session: dict) -> str | None:
    # `generated_data` is the snake_case dump of a plan-file prescription
    # (see traen.plan.match_source). general_info carries workout_type; some
    # sports (OtherSession) have no general_info — return None then.
    gen = session.get("generated_data") or {}
    info = gen.get("general_info") or {}
    return info.get("workout_type")


def _extract_test_protocol_id(session: dict) -> str | None:
    gen = session.get("generated_data") or {}
    info = gen.get("general_info") or {}
    protocol_id = info.get("test_protocol_id")
    return protocol_id if isinstance(protocol_id, str) else None


def _session_date(week_start: date, day_of_week: int) -> date:
    return week_start + timedelta(days=day_of_week)
