"""Flatten a planned ``session_structure`` tree into an ordered list of
``PlannedBout`` items.

Rules:
- ``repeat`` blocks are expanded: ``count`` × children. Each ``repeat`` node
  receives a unique ``set_id`` shared by all bouts produced from its
  iterations.
- ``block`` containers are walked transparently — their children are
  appended inline and inherit the surrounding ``set_id``.
- ``segment`` steps each become one ``PlannedBout``.
- A swim ``repeat`` with ``repeat.send_off_seconds`` times each iteration at
  exactly its send-off (:func:`send_off_shares`): an untimed distance child
  carries its share as ``PlannedBout.send_off_share_seconds``.
- A work segment's recovery duration/style is captured as
  ``recovery_seconds_after`` from the *immediately following sibling*, when
  that sibling has ``intent == "recovery"``. Every step also carries its own
  ``activity`` and, on a recovery step, its own ``recovery.style``
  (``own_recovery_style``).
- Field names in the input dict are **snake_case** — matching the dump of the
  traen plan-file prescriptions (``BikeSession``/``RunSession`` etc. via
  ``model_dump()``):
    ``time_minutes``, ``distance_meters``, ``cadence_spm`` (run) /
    ``cadence_rpm`` (bike),
  so it flattens ``prescription.model_dump()`` directly. See traen.plan.match_source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from traen.enums import SportType
from traen.schemas.interval_adherence import PlannedBout


@dataclass
class _State:
    bouts: list[PlannedBout] = field(default_factory=list)
    next_set_id: int = 1
    next_order: int = 0
    #: ``id(segment dict)`` -> the orders of its flattened bouts, one per repetition.
    segment_orders: dict[int, list[int]] = field(default_factory=dict)


def flatten_plan(sport: SportType, session_structure: list[dict[str, Any]]) -> list[PlannedBout]:
    state = _State()
    _walk(sport, session_structure, state, current_set_id=None, in_progression=False)
    return state.bouts


def segment_orders(sport: SportType, session_structure: list[dict[str, Any]]) -> dict[int, list[int]]:
    """``id(segment)`` -> the flattened orders of that segment's bouts, one per repetition, for every
    segment dict in ``session_structure`` (these very objects): where a reader that walks
    the authored structure, showing a repeat's children once, finds what was recorded per
    flattened bout (the session view's expected line reads a prediction record keyed on
    these orders). The walk is :func:`flatten_plan`'s own, so the two cannot disagree."""
    state = _State()
    _walk(sport, session_structure, state, current_set_id=None, in_progression=False)
    return state.segment_orders


def send_off_shares(step: dict[str, Any]) -> dict[int, float]:
    """``id(child)`` -> the seconds of one iteration's send-off that child is timed at, for a
    ``repeat`` step carrying ``repeat.send_off_seconds`` (swim: "8 x 200 on 3:25").

    A send-off is the clock interval of one iteration: the swim and the rest at the wall that
    the clock leaves. So one iteration lasts exactly the send-off, and the set count x send-off,
    with no pace anchor needed. Children with their own clock time (a written rest) keep it;
    what the send-off leaves is shared among the untimed distance children in proportion to
    their distance. A send-off is read only over direct segment children. Empty when there is
    no send-off, a child is a nested repeat or block, a child is an open step, no child is an
    untimed distance, or the send-off is not longer than the timed children (an authoring
    slip; the children are then timed as they would be without it).
    """
    send_off = (step.get("repeat") or {}).get("send_off_seconds")
    children = step.get("children") or []
    if step.get("type") != "repeat" or not send_off or send_off <= 0 or not children:
        return {}
    timed = 0.0
    untimed: list[tuple[dict[str, Any], float]] = []
    for child in children:
        if child.get("type") != "segment" or child.get("children"):
            return {}
        pre = child.get("prescription") or {}
        seconds = _prescription_seconds(pre)
        if seconds is not None:
            timed += seconds
        elif pre.get("distance_meters"):
            untimed.append((child, float(pre["distance_meters"])))
        else:
            return {}
    left = float(send_off) - timed
    metres = sum(m for _, m in untimed)
    if not untimed or left <= 0 or metres <= 0:
        return {}
    return {id(child): left * m / metres for child, m in untimed}


def _walk(
    sport: SportType,
    steps: list[dict[str, Any]],
    state: _State,
    current_set_id: int | None,
    in_progression: bool,
    shares: dict[int, float] | None = None,
) -> None:
    for i, step in enumerate(steps):
        type_ = step.get("type")

        if type_ == "repeat":
            count = ((step.get("repeat") or {}).get("count")) or 1
            new_set_id = state.next_set_id
            state.next_set_id += 1
            children = step.get("children") or []
            child_progression = in_progression or bool(step.get("progression"))
            child_shares = send_off_shares(step)
            for _ in range(count):
                _walk(sport, children, state, current_set_id=new_set_id, in_progression=child_progression,
                      shares=child_shares)

        elif type_ == "block":
            children = step.get("children") or []
            _walk(sport, children, state, current_set_id, in_progression)

        elif type_ == "segment":
            state.segment_orders.setdefault(id(step), []).append(state.next_order)
            recovery_seconds, recovery_style = _peek_recovery(steps, i)
            bout = _build_bout(
                sport=sport,
                step=step,
                set_id=current_set_id,
                order=state.next_order,
                recovery_seconds_after=recovery_seconds,
                recovery_style=recovery_style,
                is_progression=in_progression,
                send_off_share_seconds=(shares or {}).get(id(step)),
            )
            state.bouts.append(bout)
            state.next_order += 1


def _prescription_seconds(prescription: dict[str, Any] | None) -> float | None:
    """Duration of one step in seconds from its prescription.

    Sub-minute rests (swim wall rest) are authored as ``time_seconds`` — the
    swim-native unit; run/bike prescriptions have no ``time_seconds`` field and
    use ``time_minutes``. Prefer ``time_seconds`` when present, else convert
    ``time_minutes``. Returns None when neither is set (distance/open steps).
    """
    pre = prescription or {}
    if pre.get("time_seconds") is not None:
        return float(pre["time_seconds"])
    if pre.get("time_minutes") is not None:
        return float(pre["time_minutes"]) * 60.0
    return None


def _peek_recovery(steps: list[dict[str, Any]], i: int) -> tuple[float | None, str | None]:
    """Look at the *immediately following sibling* and, if it is a
    recovery step, return its duration in seconds and recovery style.
    """
    if i + 1 >= len(steps):
        return (None, None)
    next_step = steps[i + 1]
    if next_step.get("intent") != "recovery":
        return (None, None)
    seconds = _prescription_seconds(next_step.get("prescription"))
    rec = next_step.get("recovery") or {}
    style = rec.get("style")
    return (seconds, style)


def _build_bout(
    *,
    sport: SportType,
    step: dict[str, Any],
    set_id: int | None,
    order: int,
    recovery_seconds_after: float | None,
    recovery_style: str | None,
    is_progression: bool,
    send_off_share_seconds: float | None = None,
) -> PlannedBout:
    pre = step.get("prescription") or {}
    duration_seconds = _prescription_seconds(pre)
    distance_meters = pre.get("distance_meters")

    targets = step.get("targets") or {}
    intensity = targets.get("intensity") or {}
    rpe = targets.get("rpe") or {}
    cadence_key = "cadence_spm" if sport == SportType.RUN else "cadence_rpm"
    cadence = targets.get(cadence_key) or {}

    return PlannedBout(
        order=order,
        set_id=set_id,
        intent=step.get("intent") or "work",
        name=step.get("name") or "",
        duration_seconds=duration_seconds,
        distance_meters=distance_meters,
        intensity_zone=intensity.get("zone"),
        intensity_percent=intensity.get("percent"),
        intensity_of=intensity.get("of"),
        intensity_offset=intensity.get("offset"),
        rpe_min=rpe.get("min"),
        rpe_max=rpe.get("max"),
        cadence_min=cadence.get("min"),
        cadence_max=cadence.get("max"),
        recovery_seconds_after=recovery_seconds_after,
        recovery_style=recovery_style,
        is_progression=is_progression,
        send_off_share_seconds=send_off_share_seconds,
        activity=step.get("activity"),
        own_recovery_style=(step.get("recovery") or {}).get("style"),
    )
