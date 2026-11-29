"""The athlete's CSS, in the unit a swim report speaks.

A swim report is parsed and checked against Critical Swim Speed: the prompt needs
it to infer a warm-up pace, the gate needs it to bound and weigh one, and the fill
needs it to time a part. Its load needs none (``traen/swim_load.py``). The report then
FREEZES the value it used, so the transformer stays pure and ``traen db retransform`` replays a parsed swim offline
and identically. That freeze is only honest if the number came from the real
selection pipeline at log time, which is what this module is for.

Two conversions live here so no caller has to remember them:

- ``AnchorId.CSS`` is stored in **metres per second**; a swim report — and every
  swimmer — talks in **seconds per 100 m**. They are reciprocal, not scaled.
- The CSS is the one every swim path reads for the day (WP12, WORKLOG D33): a
  stale or very stale anchor is returned as the sync transforms read it, and a
  missing one resolves to ``None`` rather than a guess. A parse without CSS still
  works: the prompt says so explicitly and the gate's measure returns None rather
  than inventing a number.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session


def resolve_css_seconds_per_100m(db: Session, *, as_of: dt.date) -> float | None:
    """The swim CSS in force on the athlete's day ``as_of``, as seconds per 100 m, or None.

    Exactly the CSS the sync transforms read for an activity that day
    (``zones_view.build_threshold_dict(..., include_stale=True)`` at the day's
    ``scoring_horizon``, through ``SyncService._get_athlete_metrics``; E-S185), so a
    parsed report freezes the CSS a Garmin swim of the same day is classified on, and
    every swim path reads one CSS (WP12, WORKLOG D33). It reads through
    ``get_threshold_state`` — the only sanctioned way to a threshold value — and
    never touches ``ThresholdAnchorCandidate`` directly.

    **Give it a session of its own, opened and closed around this call and
    nothing else.** The pipeline reaches well past the anchor tables — its
    staleness enrichment walks week summaries, which load plan weeks on a
    *second* connection — so a caller that shares a long-lived transaction with
    this call has two connections live with a read in between. That is fine
    until anything wants an exclusive lock on those tables, at which point the
    exclusive request queues between them and both wait forever. Written that
    way it deadlocked the suite outright, with Postgres showing the chain
    plainly: the plan_weeks SELECT blocked by a TRUNCATE, blocked by the
    caller's own idle-in-transaction session. The memo below is what keeps the
    window short; the caller keeping the scope tight is what keeps it safe.

    A stale anchor is still returned, a very stale one too (the transforms'
    stale-inclusive pass admits both bands). Staleness means "retest soon", not
    "this number is wrong", and refusing it would drop the parse to its no-CSS
    branch where every inferred pace gets worse. The gate's plausibility bands
    are relative to whatever CSS it is handed, so a slightly old anchor degrades
    the inference gently; no anchor at all degrades it sharply.
    """
    from traen.analytics.zones_view import build_threshold_dict, scoring_horizon
    from traen.memo import analytics_memo

    # The pipeline's expensive reads (the 90-day workout scan, week summaries)
    # are chokepointed through `traen.memo`; entering one here collapses the
    # repeats the two passes of this read would otherwise pay for in full.
    with analytics_memo():
        css = build_threshold_dict(db, as_of=scoring_horizon(as_of), include_stale=True).get("css")
    return 100.0 / css if css else None  # m/s → s per 100 m
