"""Build one row per steady run or ride: its heart-rate cost anomaly (the outcome) and what the coach knew that
morning (the training log and the Overnight readings, scored as traen scores them).

Reads the private folder's `data/` (never the repository): `daily_*.csv` (i, r resting HR, s sleep minutes,
h overnight HRV ms, l the day's load, e the day's last finish in minutes after midnight) and `sess_*.csv` (one
row per run or ride with an efficiency figure). Day index i = days since 2021-01-01.

What the coach is shown, mirrored from traen/analytics/wellness_view.py (read 2026-12-11):

- a 7-day reading: the mean of the nights D-6..D (at least 5), scored against the median of the 28 nights
  D-34..D-7 (at least 14; HRV at least 21), z = (mean - median) / max(1.4826 MAD, floor); HRV in ln space;
- one night: the night D against the 28 nights D-28..D-1, the same z;
- floors: resting HR 1.4826 bpm, sleep 20 min, HRV 0.05 ln;
- the lines: a 7-day z at or beyond 1 (MILD), the HRV trend below -0.5 (watch_low; three days running is a
  concern), one night of resting HR at or above 1.5 or of sleep at or below -1.5.

What the coach knows from the training log on the morning of D: the load curve to D-1 (CTL and ATL with
alpha = 1/42 and 1/7, as traen/analytics/load.py), the loads of D-1 and D-2, the previous evening's last finish,
days since the last session.

The outcome (heart-rate cost anomaly): for a session in stratum c (R raw-speed runs, G grade-adjusted runs,
P power rides), log(avg HR) minus its prediction from an OLS fitted on the same stratum's sessions in the 365
days before the session's day (at least 25): log(output), log(duration), temperature with an indoor dummy,
elevation gain per km (R only), and a before-10:00 start. Positive: the heart worked harder for the output than
recently under similar conditions. Past-only by construction.
"""
from __future__ import annotations

import csv
import math
import os
import statistics
from pathlib import Path

PRIVATE = Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(Path.home() / "traen-research-private"))) / (
    "2026-12-11-decision-information"
)
DATA = PRIVATE / "data"
HOLDOUT_FROM = 1826  # 2026-01-01

MAD = 1.4826
FLOOR = {"r": MAD * 1.0, "s": 20.0, "h": 0.05}


def _num(x: str) -> float | None:
    return float(x) if x not in ("", None) else None


def load_daily(names: list[str]) -> dict[int, dict]:
    days: dict[int, dict] = {}
    for name in names:
        with open(DATA / name) as f:
            for row in csv.DictReader(f):
                i = int(row["i"])
                days[i] = {k: _num(row[k]) for k in ("r", "s", "h", "l", "e")}
    lo, hi = min(days), max(days)
    for i in range(0, hi + 1):  # before the first loaded day: no readings, no load
        days.setdefault(i, {"r": None, "s": None, "h": None, "l": 0.0, "e": None})
    assert all(i in days for i in range(lo, hi + 1))
    return days


def load_sessions(names: list[str]) -> list[dict]:
    out = []
    for name in names:
        with open(DATA / name) as f:
            for row in csv.DictReader(f):
                out.append(
                    {
                        "i": int(row["i"]),
                        "c": row["c"],
                        "st": _num(row["st"]),
                        "du": _num(row["du"]),
                        "hr": _num(row["hr"]),
                        "ef": _num(row["ef"]),
                        "ifr": _num(row["ifr"]),
                        "t": _num(row["t"]),
                        "eg": _num(row["eg"]),
                        "ind": _num(row["ind"]),
                        "ld": _num(row["ld"]),
                        "rpe": _num(row["rpe"]),
                        "feel": _num(row["feel"]),
                        "tier": row["tier"],
                        "fl": int(row["fl"]),
                    }
                )
    out.sort(key=lambda s: (s["i"], s["st"] or 0))
    return out


def _vals(days, key, lo, hi, ln=False):
    v = [days[d][key] for d in range(lo, hi + 1) if d in days and days[d][key] is not None and days[d][key] > 0]
    return [math.log(x) for x in v] if ln else v


def _scale(ref, floor):
    med = statistics.median(ref)
    mad = statistics.median([abs(x - med) for x in ref])
    return med, max(MAD * mad, floor)


def z7(days, key, d, ln=False, ref_min=14):
    """traen's 7-day reading on the morning of d: nights d-6..d (>= 5) against d-34..d-7 (>= ref_min)."""
    week = _vals(days, key, d - 6, d, ln)
    ref = _vals(days, key, d - 34, d - 7, ln)
    if len(week) < 5 or len(ref) < ref_min:
        return None
    med, sc = _scale(ref, FLOOR[key])
    return (statistics.fmean(week) - med) / sc


def znight(days, key, d, ln=False, ref_min=14):
    """One night d against d-28..d-1."""
    v = days.get(d, {}).get(key)
    if v is None or v <= 0:
        return None
    ref = _vals(days, key, d - 28, d - 1, ln)
    if len(ref) < ref_min:
        return None
    med, sc = _scale(ref, FLOOR[key])
    return ((math.log(v) if ln else v) - med) / sc


def load_curve(days):
    """CTL and ATL after each day, alpha = 1/42 and 1/7 (traen's PMC)."""
    ctl = atl = 0.0
    out = {}
    for i in range(0, max(days) + 1):
        ld = days[i]["l"] or 0.0
        ctl += (ld - ctl) / 42.0
        atl += (ld - atl) / 7.0
        out[i] = (ctl, atl)
    return out


def morning_features(days, curve, d):
    """What the coach knows on the morning of day d."""
    ctl, atl = curve.get(d - 1, (0.0, 0.0))
    last = next((k for k in range(1, 60) if (days.get(d - k, {}).get("l") or 0) > 0), 60)
    e_prev = days.get(d - 1, {}).get("e")
    f = {
        "tsb": ctl - atl,
        "ctl": ctl,
        "atl": atl,
        "l1": days.get(d - 1, {}).get("l") or 0.0,
        "l2": days.get(d - 2, {}).get("l") or 0.0,
        "late": 1.0 if (e_prev is not None and e_prev >= 22 * 60) else 0.0,
        "rest_days": float(last - 1),
        "rhr7": z7(days, "r", d),
        "rhrn": znight(days, "r", d),
        "slp7": z7(days, "s", d),
        "slpn": znight(days, "s", d),
        "hrv7": z7(days, "h", d, ln=True, ref_min=21),
        "hrvn": znight(days, "h", d, ln=True, ref_min=21),
    }
    # The Overnight panel's lines (adverse direction for the single nights; either side for 7-day means).
    f["line_rhr7"] = None if f["rhr7"] is None else float(f["rhr7"] >= 1.0)
    f["line_slp7"] = None if f["slp7"] is None else float(f["slp7"] <= -1.0)
    f["line_hrv"] = None if f["hrv7"] is None else float(f["hrv7"] < -0.5)
    f["line_night"] = None if (f["rhrn"] is None and f["slpn"] is None) else float(
        (f["rhrn"] is not None and f["rhrn"] >= 1.5) or (f["slpn"] is not None and f["slpn"] <= -1.5)
    )
    return f


def _ols(X, y):
    import numpy as np

    X = np.asarray(X, float)
    y = np.asarray(y, float)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return beta


def _cond_row(s):
    out = math.log(s["ef"] / 1e5 * s["hr"])
    ind = 1.0 if s["ind"] == 1 else 0.0
    t = s["t"] if (s["t"] is not None and not ind) else 15.0
    eg = (s["eg"] or 0.0) / 10.0 if s["c"] == "R" else 0.0
    am = 1.0 if (s["st"] is not None and s["st"] < 600) else 0.0
    return [1.0, out, math.log(s["du"]), t, ind, eg, am]


def steady(s):
    return (
        s["fl"] == 0
        and s["tier"] == "f"
        and s["hr"] is not None
        and s["hr"] >= 90
        and s["du"] is not None
        and s["du"] >= 20
        and s["ifr"] is not None
        and 65 <= s["ifr"] <= 100
        and s["ef"] is not None
    )


def build(days_files, sess_files, window=365, min_n=25):
    days = load_daily(days_files)
    sessions = [s for s in load_sessions(sess_files) if steady(s)]
    curve = load_curve(days)
    rows = []
    for k, s in enumerate(sessions):
        past = [p for p in sessions[:k] if p["c"] == s["c"] and s["i"] - window <= p["i"] < s["i"]]
        if len(past) < min_n:
            continue
        beta = _ols([_cond_row(p) for p in past], [math.log(p["hr"]) for p in past])
        x = _cond_row(s)
        pred = sum(b * v for b, v in zip(beta, x))
        row = {"i": s["i"], "c": s["c"], "y": math.log(s["hr"]) - pred, "rpe": s["rpe"], "feel": s["feel"],
               "ifr": s["ifr"], "du": s["du"], "ld": s["ld"]}
        row.update(morning_features(days, curve, s["i"]))
        rows.append(row)
    return rows, days, curve
