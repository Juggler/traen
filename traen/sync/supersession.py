"""When a device recording IS the session a self-report describes — the supersession rule.

Device data wins on the measurements: when the watch records the session the athlete
reported by hand, the recording replaces the self-report (``traen.sync.supersede.
supersede_overlapping_manual``), so the session counts once. The rule used to stop at
"the same sport on the same athlete day" for a report with no start time, which is every
dashboard tick and every ``log_activity`` without ``start_time``. Any recording of that sport
that day retired the report: a 90-minute trainer ride vanished behind a 20-minute watch
commute, and the commute then wore the ride's RPE, notes, fuelling and plan link (the
pipeline bug hunt's BH-04).

A recording now supersedes a self-report only when something corroborates that they are
one session:

- **A session the athlete named** — a dashboard tick's ``completion_claim``, a preset
  ``planned_session_id`` in the payload — is superseded only by a recording the matcher
  linked to that same planned session. A plan link the matcher gave the report itself is
  weaker: it only vetoes a recording the matcher linked to a different session.
- **A report with no start time** needs the durations to agree as well, because the
  matcher links a same-day recording on the calendar alone — a commute on a ticked ride's
  day IS linked to the ride's session. How closely depends on whose minutes they are. A
  named session's minutes are the plan's estimate (a tick stores the planned duration), so
  the recording is judged as the matcher judges an execution against its planned session:
  within :data:`NAMED_DURATION_RATIO` either way (0.6×–1.67×, :func:`plausibly_the_session`).
  Any other report's minutes are the athlete's own statement of what they did: the
  recording within :data:`DURATION_TOLERANCE` of them (±35 %, :func:`durations_agree`). A
  stated start time is corroboration of its own — the wall-clock overlap with the timer
  decides, as it always did.
- **An** ``other`` **report** is a catch-all on both sides (``log_activity``'s "paddle, yoga,
  hike…", every Garmin type the map does not know), so "the same sport" says nothing: it
  must name the recording's kind (:func:`titles_comparable`).
- **A swim has two clocks.** Its timer stops at every pause and its load counts them
  (D146), so for a swim alone the caller also hands the recording's clock
  (``transformers/garmin.py::recorded_swim_minutes``): either agreeing is agreement, and
  the recording lasts to the later. Every other sport is judged on its timer. A timed
  report that meets the clock alone (it starts once the timer's time is up) may as well
  be a second swim inside a long pause, so there the overlap is not enough: the report's
  minutes must agree with the clock's (:func:`durations_agree`).
- **A report two recordings could both be** (no start time, both corroborating) is
  ambiguous, and neither retires it.

When nothing corroborates, both rows stand and the recording carries
:data:`MANUAL_OVERLAP_KEPT` in its anomalies, so the possible double count is visible
rather than silent. A self-report is never deleted either way — superseded raws are kept,
and un-superseding history is an owner-approved repair (the hunt's R3).

Pure: no database, so the rule is testable on its own and :mod:`traen.sync.supersede` holds only
the queries.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Collection
from typing import Literal

from traen.enums import SportType
from traen.timezone import athlete_day
from traen.transformers.matching import SHIFTED_DURATION_RATIO

#: Why a recording does not corroborate a self-report as its session:
#: ``named_session`` — the athlete named a planned session and the matcher linked the
#: recording to another one, or to none; ``other_session`` — the matcher linked the two
#: to different sessions; ``other_kind`` — an ``other`` report that does not name the
#: recording's kind; ``duration`` — a time-less report whose minutes disagree;
#: ``ambiguous`` — a second recording fits the report as well.
Uncorroborated = Literal["named_session", "other_session", "other_kind", "duration", "ambiguous"]

#: How far a recording's duration may stray from a time-less self-report's STATED minutes
#: and still be the same session: ±35 % (the bug hunt's fix plan, WP8). Wide enough for a
#: session cut short or run long, narrow enough that a 20-minute commute is not a
#: 90-minute ride (0.22×) — the case that lost the ride.
DURATION_TOLERANCE = 0.35

#: How far a recording's duration may stray from a NAMED session's minutes — the plan's
#: estimate, which a tick stores — and still be that session: the matcher's own band for
#: "this execution plausibly is that planned session" (``traen.transformers.matching``'s
#: ``SHIFTED_DURATION_RATIO``, 0.6×–1.67×; read from there, never restated, so the two
#: cannot drift). The matcher already linked the recording to the very session the athlete
#: named; the band only has to keep out what its calendar-only same-day link lets in — a
#: 15–25-minute commute against a planned ride of 45 minutes or more. A session cut to 60 %
#: or run two-thirds long is still that session, where ±35 % kept the two and counted the
#: session twice (the WP8 review's decision; ``wiki/data-pipeline.md``,
#: "The manual path").
NAMED_DURATION_RATIO = SHIFTED_DURATION_RATIO

#: The anomaly a recording carries when a self-report of its sport on its day was kept
#: beside it, uncorroborated: both count in load until someone says which they were.
MANUAL_OVERLAP_KEPT = "manual_overlap_kept"

_WORD_RE = re.compile(r"[^\W\d_]+")

#: Words of a Garmin type key that name a setting, not the activity ("indoor_rowing" is
#: rowing; "indoor" would match an "Indoor climbing" report).
_GENERIC_TYPE_WORDS = frozenset({"other", "indoor", "outdoor", "virtual", "generic", "training", "fitness"})


def overlaps(
    *,
    timed: bool,
    report_start: dt.datetime,
    report_minutes: int,
    recording_start: dt.datetime,
    recording_minutes: float,
    zone: dt.tzinfo,
) -> bool:
    """Whether a self-report meets a recording of its sport at all — what makes it a candidate
    the rule then judges: by wall clock when the report stated a start time (``timed``), by
    the ATHLETE-LOCAL day without one (the 12:00 placeholder carries no time, and a 00:30
    local session still meets its same-day report across the UTC boundary).

    Both instants as the database reads them back, naive UTC (or aware); a swim's
    ``recording_minutes`` are the longer of its timer and its clock. One definition for
    the sync that supersedes (``supersede.supersede_overlapping_manual``) and the read that
    finds the pairs it kept (``analytics.sync_health.kept_overlaps``), so the two cannot
    disagree about which rows are a pair."""
    if timed:
        report_end = report_start + dt.timedelta(minutes=report_minutes)
        recording_end = recording_start + dt.timedelta(minutes=recording_minutes)
        return report_start < recording_end and recording_start < report_end
    return athlete_day(report_start, zone) == athlete_day(recording_start, zone)


def durations_agree(stated_minutes: float | None, recorded_minutes: float | None) -> bool:
    """Whether a recording's duration is within :data:`DURATION_TOLERANCE` of a stated one.

    Unknown on either side is not agreement: corroboration has to be positive evidence.
    """
    if not stated_minutes or recorded_minutes is None or stated_minutes <= 0:
        return False
    return abs(recorded_minutes - stated_minutes) <= DURATION_TOLERANCE * stated_minutes


def plausibly_the_session(planned_minutes: float | None, recorded_minutes: float | None) -> bool:
    """Whether a recording's duration is within :data:`NAMED_DURATION_RATIO` of a named
    session's planned minutes, in either direction (0.6×–1.67×).

    Unknown on either side is not agreement, as in :func:`durations_agree` — where the
    matcher's own gate reads unknown as "nothing to judge against" and lets the link stand.
    """
    if not planned_minutes or recorded_minutes is None or planned_minutes <= 0:
        return False
    ratio = recorded_minutes / planned_minutes
    return NAMED_DURATION_RATIO <= ratio <= 1.0 / NAMED_DURATION_RATIO


def _stem(word: str) -> str:
    """A crude stem, enough to meet "walk" and "walking", "hike" and "hiking"."""
    for suffix in ("ing", "es", "s", "e"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _stems(text: str | None, *, drop: frozenset[str] = frozenset()) -> set[str]:
    return {_stem(w) for w in _WORD_RE.findall((text or "").lower()) if w not in drop}


def titles_comparable(report_title: str | None, recording_title: str | None, type_key: str | None) -> bool:
    """Whether an ``other`` self-report names the recording's kind.

    ``log_activity`` asks for an unlisted sport to be named in the title ("Paddle match",
    "Yoga class"); the recording names its kind in its Garmin type key (``walking``,
    ``yoga``) and its title (``activityName``, often "<place> <kind>"). The report matches
    when a word of its title is the type key's activity, or when the two titles are the same
    words. Deliberately strict — a miss keeps both rows with an anomaly, a false match loses
    a session.
    """
    words = _stems(report_title)
    if not words:
        return False
    kinds = _stems((type_key or "").replace("_", " "), drop=_GENERIC_TYPE_WORDS)
    return bool(words & kinds) or words == _stems(recording_title)


def uncorroborated(
    *,
    sport: SportType,
    timed: bool,
    named_links: Collection[str],
    matched_link: str | None,
    recording_link: str | None,
    report_minutes: float | None,
    recording_minutes: float | None,
    recording_clock_minutes: float | None = None,
    clock_overlap_only: bool = False,
    report_title: str | None,
    recording_title: str | None,
    type_key: str | None,
) -> Uncorroborated | None:
    """Why a recording does not corroborate an overlapping self-report as its session, or
    None when it does — the rule in the module docstring, in its order:

    1. **The plan.** ``named_links`` are the sessions the athlete named (a tick's claim, a
       preset link in the payload): the recording must be linked to one of them. A link is
       the session's own id (``traen.plan.match_source``), so the same session is the same
       string. ``matched_link`` is a link the matcher gave the report itself; it only vetoes
       a recording linked elsewhere.
    2. **The kind**, for ``other`` (:func:`titles_comparable`).
    3. **The time.** A stated start time (``timed``) already overlapped the recording;
       without one, the durations must agree: a named session's planned minutes by the
       matcher's band (:func:`plausibly_the_session`), a stated duration within ±35 %
       (:func:`durations_agree`). ``recording_clock_minutes`` is a swim's second clock,
       and either agreeing is agreement. A timed report that overlaps that clock alone
       (``clock_overlap_only``) also needs :func:`durations_agree` with it, named or not.

    "Ambiguous" is not decided here: it needs the day's other recordings, which the caller
    reads, and judges each with this same function.
    """
    if named_links:
        if recording_link not in named_links:
            return "named_session"
    elif matched_link and recording_link and matched_link != recording_link:
        return "other_session"
    if sport == SportType.OTHER and not titles_comparable(report_title, recording_title, type_key):
        return "other_kind"
    if clock_overlap_only and not durations_agree(report_minutes, recording_clock_minutes):
        return "duration"
    agree = plausibly_the_session if named_links else durations_agree
    if not timed and not any(agree(report_minutes, m) for m in (recording_minutes, recording_clock_minutes)):
        return "duration"
    return None


def is_the_planned_session(
    *,
    sport: SportType,
    planned_minutes: float | None,
    planned_title: str | None,
    minutes: float | None,
    title: str | None,
    type_key: str | None,
    clock_minutes: float | None = None,
) -> bool:
    """Whether an activity the matcher linked to a planned session would be taken for it: the rule
    above as it judges a tick, whose minutes and title are the plan's. The matcher's link alone says
    that the sport and the day fit, and a commute on a ride's day has that. ``clock_minutes``
    is a recorded swim's clock."""
    link = "the planned session"
    return uncorroborated(
        sport=sport,
        timed=False,
        named_links=(link,),
        matched_link=None,
        recording_link=link,
        report_minutes=planned_minutes,
        recording_minutes=minutes,
        recording_clock_minutes=clock_minutes,
        report_title=planned_title,
        recording_title=title,
        type_key=type_key,
    ) is None
