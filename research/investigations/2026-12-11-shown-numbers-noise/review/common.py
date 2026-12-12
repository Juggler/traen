"""Reviewer's helpers (review.md): the held-out slice as the frozen analysis builds it, a null simulator that takes any
noise generator, the frozen rate and NOR, and an interleaved split-half version of the 7-day word.

Reads the researcher's code (../code: load, rules_np) and never changes it. Everything that carries the athlete's
values is written under the private folder's review/ subfolder."""

from __future__ import annotations

import datetime as dt
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "code"))
sys.path.insert(0, str(HERE.parents[3]))  # the repository root, for research.lab.stats
from load import load, private_dir  # noqa: E402
from rules_np import CUT, FLOOR, REF_MIN, shown  # noqa: E402

METRICS = ("overnight_hrv", "resting_hr", "sleep_duration")
PATTERN, FIRST, LAST, ILL = "well_202[46]*.txt", "2026-01-01", "2026-12-11", "ill_2026.txt"


def out_dir() -> Path:
    d = private_dir() / "review"
    d.mkdir(parents=True, exist_ok=True)
    return d


def heldout() -> dict:
    """The frozen confirmatory slice: 34 history nights plus the window, per metric (HRV in ln), the window mask with
    illness-touched days left out, and weekdays (as analysis.run builds them)."""
    rows = load(PATTERN)
    day_list = [d for d, _ in rows]
    ill = frozenset(dt.date.fromisoformat(x.strip()) for x in open(private_dir() / "data" / ILL) if x.strip())
    first, last = dt.date.fromisoformat(FIRST), dt.date.fromisoformat(LAST)
    i0, i1 = day_list.index(first) - 34, day_list.index(last) + 1
    touched = {d + dt.timedelta(days=k) for d in ill for k in range(35)}
    days = day_list[i0:i1]
    in_win = np.array([(first <= d <= last) and d not in touched for d in days])
    wd = pd.to_datetime(days).weekday.to_numpy()
    xs = {}
    for m in METRICS:
        x = np.array([v[m] if v[m] is not None else np.nan for _, v in rows])[i0:i1]
        xs[m] = np.log(x) if m == "overnight_hrv" else x
    return {"days": days, "in_win": in_win, "wd": wd, "x": xs}


def device_round(y: np.ndarray, metric: str) -> np.ndarray:
    if metric == "overnight_hrv":
        return np.log(np.maximum(np.round(np.exp(y)), 1))
    return np.round(y)


def word_rate(x: np.ndarray, metric: str, mask: np.ndarray | None = None) -> tuple[float, np.ndarray]:
    """The non-typical rate over scored days (inside `mask` when given) and the 0/1 indicator series."""
    s = shown(x, metric)
    k = ~np.isnan(s["sign"])
    if mask is not None:
        k &= mask
    ind = (s["sign"][k] != 0).astype(float)
    return float(ind.mean()), ind


def null_rate(x: np.ndarray, metric: str, noise: Callable[[np.random.Generator], np.ndarray], draws: int,
              seed: int) -> float:
    """The non-typical rate of a constant level (the slice's median) plus `noise`, the real missing nights kept and
    device rounding applied, over every scored day (as nulls.simulate scores them)."""
    rng = np.random.default_rng(seed)
    obs = ~np.isnan(x)
    level = float(np.nanmedian(x))
    tot = n = 0
    for _ in range(draws):
        y = device_round(level + noise(rng), metric)
        y[~obs] = np.nan
        s = shown(y, metric)
        k = ~np.isnan(s["sign"])
        tot += int((s["sign"][k] != 0).sum())
        n += int(k.sum())
    return tot / n


def split_half(x: np.ndarray, metric: str) -> dict[str, np.ndarray]:
    """For each day D: two 7-night means from interleaved nights of D-13..D (A: D-13, D-11, ..., D-1; B: D-12, ...,
    D), each scored as the shown word is (5 of its 7 nights) against one reference, the 28 nights D-41..D-14
    (median over max(1.4826 MAD, floor), the metric's reference minimum): zA, zB (NaN where unscored)."""
    n = len(x)
    za, zb = np.full(n, np.nan), np.full(n, np.nan)
    for d in range(41, n):
        a = x[d - 13:d:2]
        b = x[d - 12:d + 1:2]
        ref = x[d - 41:d - 13]
        a, b, ref = a[~np.isnan(a)], b[~np.isnan(b)], ref[~np.isnan(ref)]
        if len(a) < 5 or len(b) < 5 or len(ref) < REF_MIN[metric]:
            continue
        med = np.median(ref)
        sp = max(1.4826 * np.median(np.abs(ref - med)), FLOOR[metric])
        za[d], zb[d] = (a.mean() - med) / sp, (b.mean() - med) / sp
    return {"za": za, "zb": zb}


def split_stats(x: np.ndarray, metric: str, mask: np.ndarray | None = None) -> dict[str, float]:
    """corr(zA, zB) and the replication rate: of days whose A word is non-typical, the share whose B word is
    non-typical on the same side."""
    s = split_half(x, metric)
    k = ~np.isnan(s["za"]) & ~np.isnan(s["zb"])
    if mask is not None:
        k &= mask
    za, zb = s["za"][k], s["zb"][k]
    cut = CUT[metric]
    wa = np.where(np.abs(za) < cut, 0, np.sign(za))
    wb = np.where(np.abs(zb) < cut, 0, np.sign(zb))
    nt = wa != 0
    return {"n": int(k.sum()), "corr": float(np.corrcoef(za, zb)[0, 1]),
            "rate_a": float(nt.mean()), "replicate": float(np.mean(wb[nt] == wa[nt])) if nt.any() else float("nan")}
