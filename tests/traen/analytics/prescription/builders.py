"""Build planned sessions for the prescription-analysis tests from a compact spec.

``seg`` is one segment, ``rep`` a repeat, ``session`` a validated ``PlannedSession``
(through ``parse_week_text``, the path every draft week takes). Durations are minutes
(``min_``), seconds (``sec``, stored as fractional minutes, or ``time_seconds`` on a
swim) or metres (``m``); intensity is a percent of the sport's anchor (``pct``), a zone
(``zone``), a swim offset (``offset``), or an RPE (``rpe``, one rating or a ``(min, max)`` range).
"""

from __future__ import annotations

import json
from typing import Any

from tests.traen.plan_rows import parse_week_text
from traen.plan.schema import PlannedSession

ISO = "2026-W28"
OF = {"run": "threshold_pace", "bike": "ftp", "swim": "css"}


def seg(
    *,
    min_: float | None = None,
    sec: float | None = None,
    m: float | None = None,
    pct: float | None = None,
    zone: str | None = None,
    offset: str | None = None,
    of: str | None = None,
    rpe: int | tuple[int, int] | None = None,
    intent: str = "work",
    name: str = "step",
) -> dict[str, Any]:
    step: dict[str, Any] = {"type": "segment", "name": name, "intent": intent}
    if min_ is not None:
        step["prescription"] = {"mode": "time", "time_minutes": min_}
    elif sec is not None:
        step["prescription"] = {"mode": "time", "time_minutes": round(sec / 60.0, 4)}
    elif m is not None:
        step["prescription"] = {"mode": "distance", "distance_meters": m}
    else:
        step["prescription"] = {"mode": "open"}
    targets: dict[str, Any] = {}
    if pct is not None or zone is not None or offset is not None:
        intensity: dict[str, Any] = {"of": of or "__sport__"}
        if pct is not None:
            intensity["percent"] = pct
        if zone is not None:
            intensity["zone"] = zone
        if offset is not None:
            intensity["offset"] = offset
        targets["intensity"] = intensity
    if rpe is not None:
        low, high = rpe if isinstance(rpe, tuple) else (rpe, rpe)
        targets["rpe"] = {"min": low, "max": high}
    if targets:
        step["targets"] = targets
    return step


def rest(*, min_: float | None = None, sec: float | None = None) -> dict[str, Any]:
    return seg(min_=min_, sec=sec, intent="recovery", name="rest")


def rep(count: int, *children: dict[str, Any], name: str = "set") -> dict[str, Any]:
    return {"type": "repeat", "name": name, "repeat": {"count": count}, "children": list(children)}


def warmup(minutes: float = 15, pct: float | None = None) -> dict[str, Any]:
    return seg(min_=minutes, pct=pct, intent="warmup", name="warm-up")


def cooldown(minutes: float = 10, pct: float | None = None) -> dict[str, Any]:
    return seg(min_=minutes, pct=pct, intent="cooldown", name="cool-down")


def _fill_of(steps: list[dict[str, Any]], sport: str) -> None:
    for step in steps:
        intensity = (step.get("targets") or {}).get("intensity")
        if intensity and intensity["of"] == "__sport__":
            intensity["of"] = OF[sport]
        if sport == "swim" and step.get("type") == "segment":
            pre = step["prescription"]
            if pre.get("mode") == "time" and pre.get("time_minutes") is not None and pre["time_minutes"] < 1:
                pre["time_seconds"] = round(pre.pop("time_minutes") * 60.0, 1)
        _fill_of(step.get("children") or [], sport)


def session_dict(
    sport: str,
    workout_type: str,
    *steps: dict[str, Any],
    sid: str = "s_presc00001",
    day: str = "tue",
    title: str | None = None,
    difficulty: int = 5,
    minutes: float | None = None,
) -> dict[str, Any]:
    structure = json.loads(json.dumps(list(steps)))
    _fill_of(structure, sport)
    title = title or f"{sport} {workout_type}"[:24]
    info: dict[str, Any] = {
        "title": title,
        "purpose": "test",
        "workout_type": workout_type,
        "difficulty": difficulty,
    }
    if minutes is not None:
        info["estimated_duration_minutes"] = minutes
    return {
        "id": sid,
        "day": day,
        "sport": sport,
        "title": title,
        "purpose": "test",
        "prescription": {"description": title, "general_info": info, "session_structure": structure},
    }


def session(sport: str, workout_type: str, *steps: dict[str, Any], **kwargs: Any) -> PlannedSession:
    week = parse_week_text(
        json.dumps({"iso_week": ISO, "sessions": [session_dict(sport, workout_type, *steps, **kwargs)]})
    )
    return week.sessions[0]


def week_text(*sessions: dict[str, Any], iso_week: str = ISO, structure: str | None = None) -> str:
    body: dict[str, Any] = {"iso_week": iso_week, "sessions": list(sessions)}
    if structure is not None:
        body["structure"] = structure
    return json.dumps(body)
