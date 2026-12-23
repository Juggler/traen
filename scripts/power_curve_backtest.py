"""Score the power curve (WORKLOG D309, E-S285) on other cyclists: each all-out effort against the curve of its morning.

GoldenCheetah's OpenData (CC0) holds every ride's best powers of some 6,500 anonymous riders. Nobody labelled an
effort there, so one is inferred: even, near the rider's top heart rate, and the rider stopped after it. The curve
reads each rider's rides in order, as it does in the app, and is judged by its own record (``AbilityCurve.judged``).
Riders are split in two halves at random: choose on A, report B.

    uv run --with duckdb --with pandas --with pyarrow python scripts/power_curve_backtest.py DIR [A|B]

DIR keeps the download (about 200 MB); ten minutes the first time, two after.
"""

from __future__ import annotations

import datetime as dt
import math
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from traen.analytics.ability_curve import LONG_FROM, AbilityCurve, Ride

SOURCE = "https://huggingface.co/datasets/GoldenCheetah/opendata-test/resolve/main/data/activities/part-{:05d}.parquet"
PARTS = 9
POWERS = {"30s": 30, "1m": 60, "2m": 120, "3m": 180, "5m": 300, "8m": 480, "10m": 600, "20m": 1200, "30m": 1800,
          "60m": 3600, "90m": 5400}
#: An all-out effort of a duration: the heart rate of that duration's best (of the whole ride, for the shortest two)
#: over this share of the rider's top, the best of a longer duration under the first limit of its power, since they
#: stopped, and of each shorter one under the second, since they rode it evenly.
EFFORT = {
    "1m": ("top", 0.88, {"3m": 0.78}, {"30s": 1.12}),
    "3m": ("top", 0.92, {"5m": 0.84}, {"2m": 1.06}),
    "5m": ("h5m", 0.88, {"8m": 0.88}, {"3m": 1.07}),
    "10m": ("h10m", 0.88, {"20m": 0.90}, {"8m": 1.03, "5m": 1.07}),
    "20m": ("h20m", 0.88, {"30m": 0.92}, {"10m": 1.05, "5m": 1.12}),
    "30m": ("h30m", 0.87, {"60m": 0.90}, {"20m": 1.04, "10m": 1.08}),
    "60m": ("h60m", 0.86, {"90m": 0.92}, {"30m": 1.05, "20m": 1.07}),
}
#: Two efforts further apart than this (log) are an error in the data; the rider's first days are a run-up.
APART, RUN_UP_DAYS, REPEAT_DAYS = 0.35, 90, 5


def download(folder: Path) -> None:
    con = duckdb.connect()
    con.execute("install httpfs; load httpfs")
    columns = ", ".join([f'"{name}_critical_power" p{name}' for name in POWERS]
                        + [f'"{h[1:]}_critical_power_hr" {h}' for h, *_ in EFFORT.values() if h != "top"])
    for part in range(PARTS):
        out = folder / f"rides-{part}.parquet"
        if not out.exists():
            con.execute(f"""copy (
                select athlete_id a, cast(start_time_utc at time zone 'UTC' as date) d, max_heartrate top, {columns}
                from '{SOURCE.format(part)}'
                where sport in ('Bike', 'VirtualRide', '', 'Rennrad', 'MTB', 'Ride') and workout_time > 600
                and year(start_time_utc) between 2006 and 2020 and "5m_critical_power" between 80 and 700
                ) to '{out}' (format parquet)""")


def riders(folder: Path) -> dict[str, list[Ride]]:
    d = duckdb.sql(f"select * from '{folder}/rides-*.parquet'").df()
    top = d.a.map(d[d.top.between(120, 215)].groupby("a").top.quantile(0.99))
    d["all_out"] = False
    for name, (heart, least, longer, shorter) in EFFORT.items():
        found = d[heart] > least * top
        for other, most in longer.items():
            found &= d[f"p{other}"].fillna(0) < most * d[f"p{name}"]
        for other, most in shorter.items():
            found &= d[f"p{other}"].fillna(np.inf) < most * d[f"p{name}"]
        d["all_out"] |= found
    out = defaultdict(list)
    powers = d[[f"p{name}" for name in POWERS]].to_numpy()
    for athlete, day, all_out, row in zip(d.a, pd.to_datetime(d.d).dt.date, d.all_out, powers, strict=True):
        bests = {s: float(w) for s, w in zip(POWERS.values(), row, strict=True) if w > 0}
        out[athlete].append(Ride(day, bests, all_out))
    return {athlete: rides for athlete, rides in out.items() if sum(r.all_out for r in rides) > 1}


def score(item: tuple[str, list[Ride]]) -> list[tuple]:
    athlete, rides = item
    first, before, rows = min(r.day for r in rides), {}, []
    trained = [(r.day, r.bests.get(1200, 0.0)) for r in rides if not r.all_out]
    for judged in AbilityCurve(rides).judged:
        seconds, day = judged.estimate.seconds, judged.day
        end = "long" if seconds >= LONG_FROM else seconds
        gap = (day - before.get(end, dt.date.min)).days
        before[end] = day
        apart = abs(math.log(judged.watts / judged.latest))
        if (day - first).days < RUN_UP_DAYS or gap < REPEAT_DAYS or apart > APART:
            continue
        month, half = (max((w for d, w in trained if 0 < (day - d).days <= n), default=0.0) for n in (28, 180))
        rows.append((athlete, seconds, 100 * math.log(judged.estimate.watts / judged.watts),
                     100 * math.log(judged.latest / judged.watts), judged.inside, gap,
                     50 * math.log(judged.estimate.high / judged.estimate.low), month / half if half else 1.0))
    return rows


def report(name: str, o: pd.DataFrame) -> None:
    curve, latest = o.curve.abs(), o.latest.abs()
    print(f"{name:24s} n {len(o):5d}  curve {curve.mean():5.2f} % ({o.curve.mean():+.1f})  "
          f"latest {latest.mean():5.2f} % ({o.latest.mean():+.1f})  nearer {(curve < latest).mean():.0%}  "
          f"inside {o.inside.mean():.1%}  half width {o.width.mean():.1f} %")


def main() -> None:
    folder, half = Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "B"
    folder.mkdir(parents=True, exist_ok=True)
    download(folder)
    found = riders(folder)
    names = sorted(found)
    random.Random(11).shuffle(names)
    chosen = names[::2] if half == "A" else names[1::2]
    with ProcessPoolExecutor() as pool:
        rows = [row for rows in pool.map(score, [(n, found[n]) for n in chosen], chunksize=16) for row in rows]
    o = pd.DataFrame(rows, columns=["athlete", "seconds", "curve", "latest", "inside", "gap", "width", "month"])
    print(f"half {half}: {o.athlete.nunique()} riders")
    for seconds, part in o.groupby("seconds"):
        report(f"{seconds / 60:g} min", part)
    o = o[o.seconds >= LONG_FROM]
    report("10 min and longer", o)
    report("90 days or more since", o[o.gap >= 90])
    report("after an easy month", o[o.month < 0.9])
    report("after a very easy month", o[o.month < 0.8])
    gain = (o.latest.abs() - o.curve.abs()).groupby(o.athlete).agg(["sum", "size"]).to_numpy()
    draws = gain[np.random.default_rng(0).integers(0, len(gain), (2000, len(gain)))].sum(axis=1)
    low, high = np.percentile(draws[:, 0] / draws[:, 1], [2.5, 97.5])
    print(f"gain {gain[:, 0].sum() / gain[:, 1].sum():.2f} points, 95 % {low:.2f} to {high:.2f}, {len(gain)} riders")


if __name__ == "__main__":
    main()
