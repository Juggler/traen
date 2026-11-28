"""Was a declared test actually performed near-maximally?

Extracted from ``candidates.py`` (gap 4's review) for the reason the other two
extractions in this package exist: ONE definition, more than one caller. The
threshold pipeline has always gated automatic candidate promotion on this;
gap 4's capability derivation promoted a peak to ``field_test`` on the PLANNED
protocol id alone, so an aborted, easy or badly paced test became a maximal
input to a critical-power fit.

A planned protocol is a statement of intent. It is not evidence of execution.

**Gap 9 made this report-aware, and it had to be done HERE.** The post-session
record is the only durable place an athlete's effort rating can live for a
DEVICE-SYNCED session — ``ActivityResult.rpe`` is re-derived from the raw payload
on every transform and a Garmin raw has no field for it. Every gate that asks
(the automatic extractor and each reviewed path) asks here and passes the record,
so one effort is maximal everywhere or nowhere: a report of 7 beside a stale
device 9 is refused by all of them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from traen.analytics.threshold_state.config import MIN_PROTOCOL_RPE

if TYPE_CHECKING:  # pragma: no cover - typing only
    from traen.db.models import ActivityResult
    from traen.db.session_report_models import SessionReport

__all__ = ["MIN_PROTOCOL_RPE", "credible_maximality", "resolve_maximality_rpe"]


def resolve_maximality_rpe(
    activity: "ActivityResult", report: "SessionReport | None"
) -> tuple[float | None, str | None]:
    """The ONE authoritative effort rating for this activity, and its source.

    Resolved through ``efficiency.reported_rpe`` — post-session record → the row's own
    ``rpe`` where it is the athlete's log (a self-reported row, or a recording whose raw
    holds no record) → the watch's ``workout_rpe``/10 (``efficiency.resolve_effort``,
    which also says why every caller passes the record) — and deliberately NOT the
    maximum across sources. A max lets a stale device value
    override a corrected report: an athlete who rates a session 9 on the watch and then
    records 7 afterwards has said 7, and admitting the 9 promotes a submaximal effort to
    a threshold anchor. The chain exists so a later, more direct statement supersedes an
    earlier one.

    The source is returned as well as the value so a caller that publishes a
    verdict can also publish what the verdict rested on.
    """
    from traen.analytics.efficiency import reported_rpe

    return reported_rpe(activity, report)


def credible_maximality(
    activity: "ActivityResult", report: "SessionReport | None"
) -> bool:
    """Require athlete-reported near-maximal effort for a maximal test.

    Absent any reported effort this is False, not True: silence is not a report,
    and treating it as one is how an unperformed test becomes physiology.

    ``report`` is the activity's post-session record, None when it holds none: on a
    device-synced session the record is the only place the rating exists, so it is
    never left out.
    """
    value, _source = resolve_maximality_rpe(activity, report)
    return value is not None and value >= MIN_PROTOCOL_RPE
