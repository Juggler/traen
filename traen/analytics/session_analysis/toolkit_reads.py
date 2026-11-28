"""The session toolkit's seven reads (#320, #321).

Each callable takes the session its caller holds (inside the athlete scope)
and returns exactly the dict the corresponding tool serves — the tools call
these same functions.

Determinism for given stored rows and arguments, per read:

- ``session_structure(activity_key)`` — a projection of the result row, its
  splits, its stream, the matched planned session and the anchors as of the
  session's day.
- ``session_series(activity_key, channels, window, step_s, smooth_s)`` — the
  stored bins over the window; the structure resolves the ids.
- ``session_stats(activity_key, segments, channels, stats)`` — the same bins,
  summarised; ``stats`` arrive as ``StatSpec`` models, their dicts or their text
  (the tools' form, ``StatSpec.parse``) and are validated each way.
- ``session_context(activity_key, as_of)`` — every section is pinned to the
  ``as_of`` day the tool read on; nothing in it reads a clock (its
  ``comparables`` window ends at the session's own day).

Toolkit II (#321), clock-free for their arguments in the same way:

- ``session_kinetics(activity_key, segment, channel, fit)`` — the shape of
  one channel over one segment's stored bins; ``fit`` is pinned as given. On
  a rest's hr it carries the rest's recovery block too (the neighbouring
  reps' end and start bins) — the former ``session_recovery`` read, which the
  MCP pivot folded in.
- ``session_compare(activity_key, a, b, channels, stats, b_activity_key)`` —
  two ``session_stats`` reads and their deltas; ``b_activity_key`` names the
  second session when there is one.
- ``session_history(activity_key | signature, months, as_of)`` — the window
  ends at the subject's day (``activity_key``) or at the pinned ``as_of``
  (``signature``); ``months`` is pinned as used.

The activity handle is resolved once and the DURABLE key is what the result
names, whatever the caller passed.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy.orm import Session

from traen.analytics.session_analysis.compare import build_compare
from traen.analytics.session_analysis.context import build_context
from traen.analytics.session_analysis.history import build_history
from traen.analytics.session_analysis.kinetics import build_kinetics
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.series import build_series
from traen.analytics.session_analysis.stats import build_stats
from traen.analytics.session_analysis.subject import load_subject
from traen.schemas.stat_vocabulary import StatSpec

__all__ = [
    "session_compare",
    "session_context",
    "session_history",
    "session_kinetics",
    "session_series",
    "session_stats",
    "session_structure",
]


def _dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json", exclude_none=True)


def session_structure(session: Session, *, activity_key: str) -> dict[str, Any]:
    subject = load_subject(session, activity_key)
    return _dump(build_structure(subject))


def session_series(
    session: Session,
    *,
    activity_key: str,
    channels: list[str],
    window: list[str],
    step_s: int | None = None,
    smooth_s: int | None = None,
) -> dict[str, Any]:
    subject = load_subject(session, activity_key)
    structure = build_structure(subject)
    series = build_series(
        subject, structure, channels=list(channels), window=list(window), step_s=step_s, smooth_s=smooth_s
    )
    return _dump(series)


def session_stats(
    session: Session,
    *,
    activity_key: str,
    segments: list[str],
    channels: list[str],
    stats: list[StatSpec | dict[str, Any] | str],
) -> dict[str, Any]:
    subject = load_subject(session, activity_key)
    structure = build_structure(subject)
    return _dump(build_stats(subject, structure, segments=list(segments), channels=list(channels), stats=_specs(stats)))


def session_context(session: Session, *, activity_key: str, as_of: str) -> dict[str, Any]:
    subject = load_subject(session, activity_key)
    return _dump(build_context(session, subject, as_of=dt.date.fromisoformat(as_of)))


def _specs(stats: list[StatSpec | dict[str, Any] | str]) -> list[StatSpec]:
    return [
        spec if isinstance(spec, StatSpec) else StatSpec.parse(spec) if isinstance(spec, str)
        else StatSpec.model_validate(spec)
        for spec in stats
    ]


def session_kinetics(
    session: Session, *, activity_key: str, segment: str, channel: str, fit: bool = False
) -> dict[str, Any]:
    subject = load_subject(session, activity_key)
    structure = build_structure(subject)
    return _dump(build_kinetics(subject, structure, segment=segment, channel=channel, fit=bool(fit)))


def session_compare(
    session: Session,
    *,
    activity_key: str,
    a: str,
    b: str,
    channels: list[str],
    stats: list[StatSpec | dict[str, Any] | str],
    b_activity_key: str | None = None,
) -> dict[str, Any]:
    subject_a = load_subject(session, activity_key)
    structure_a = build_structure(subject_a)
    if b_activity_key:
        subject_b = load_subject(session, b_activity_key)
        structure_b = build_structure(subject_b)
    else:
        subject_b, structure_b = subject_a, structure_a
    return _dump(build_compare(
        subject_a, structure_a, subject_b, structure_b, a=a, b=b, channels=list(channels), stats=_specs(stats),
    ))


def session_history(
    session: Session,
    *,
    activity_key: str | None = None,
    signature: str | None = None,
    months: int | None = None,
    as_of: str | None = None,
) -> dict[str, Any]:
    subject = load_subject(session, activity_key) if activity_key else None
    day = dt.date.fromisoformat(as_of) if as_of else None
    return _dump(build_history(session, subject=subject, signature=signature or None, months=months, as_of=day))
