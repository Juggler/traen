"""Score the ability curve (WORKLOG D310, D312; E-S291, E-S296) on other athletes: each all-out effort against the curve
of its morning.

GoldenCheetah's OpenData (CC0) holds every ride's best powers and every run's best times of some 6,500 anonymous users.
Nobody labelled an effort there, so one is inferred: even, near the athlete's top heart rate, and they stopped after it.
The curve reads each athlete's rides, or runs, in order, as it does in the app, and is judged by its own record
(``AbilityCurve.judged``). Athletes are split in two halves at random: choose on A, report B.

    uv run --with duckdb --with pandas --with pyarrow python scripts/power_curve_backtest.py DIR [A|B] [run|back]

DIR keeps the download (about 200 MB a sport); ten minutes the first time, two after. ``run`` scores the runs. ``back``
scores the look back on rides instead (D311, E-S295): one long effort hidden, its day settled from the efforts on both
sides.
"""

from __future__ import annotations

import datetime as dt
import math
import random
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import pairwise
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from traen.analytics.ability_curve import BIKE, RUN, AbilityCurve, Outing, Shape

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
#: Best times over a distance, and a run's all-out effort by the same marks. No longer best tells whether they stopped
#: after a half marathon, so there the whole run is no longer than :data:`HALF_AT_MOST` km.
SPEEDS = {"400m": 400, "800m": 800, "1000m": 1000, "1500m": 1500, "2000m": 2000, "3000m": 3000, "4000m": 4000,
          "5000m": 5000, "10km": 10000, "15km": 15000, "half_marathon": 21097.5}
RUN_EFFORT = {
    "800m": ("top", 0.92, {"1500m": 0.90}, {"400m": 1.08}),
    "1000m": ("top", 0.92, {"2000m": 0.90}, {"400m": 1.09, "800m": 1.03}),
    "1500m": ("h5m", 0.90, {"3000m": 0.93}, {"1000m": 1.05}),
    "3000m": ("h10m", 0.90, {"5000m": 0.95}, {"1500m": 1.07}),
    "5000m": ("h20m", 0.89, {"10km": 0.93}, {"3000m": 1.05}),
    "10km": ("h30m", 0.88, {"15km": 0.94}, {"5000m": 1.05}),
    "half_marathon": ("h60m", 0.85, {}, {"10km": 1.06}),
}
HALF_AT_MOST = 23.2
#: Two efforts further apart than this (log) are an error in the data; the rider's first days are a run-up.
APART, RUN_UP_DAYS, REPEAT_DAYS = 0.35, 90, 5
#: The most efforts of one rider the look back hides, one at a time.
HIDDEN = 12


def download_runs(folder: Path) -> None:
    con = duckdb.connect()
    con.execute("install httpfs; load httpfs")
    columns = ", ".join([f'"best_{name}" p{name}' for name in SPEEDS]
                        + [f'"{h[1:]}_critical_pace_hr" {h}' for h, *_ in RUN_EFFORT.values() if h != "top"])
    for part in range(PARTS):
        out = folder / f"runs-{part}.parquet"
        if not out.exists():
            con.execute(f"""copy (
                select athlete_id a, cast(start_time_utc at time zone 'UTC' as date) d, max_heartrate top,
                    total_distance km, {columns}
                from '{SOURCE.format(part)}'
                where sport = 'Run' and workout_time > 240 and year(start_time_utc) between 2006 and 2020
                and "best_800m" > 0) to '{out}' (format parquet)""")


def read_runs(folder: Path) -> pd.DataFrame:
    """The runs with each best as a speed; one with a jump in it left out: a longer best cannot beat a shorter one."""
    d = duckdb.sql(f"select * from '{folder}/runs-*.parquet'").df()
    for name, metres in SPEEDS.items():
        speed = metres / (60 * d[f"p{name}"])
        d[f"p{name}"] = speed.where(speed.between(1.5, 7.6))
    sound = (d.p800m < 7.2) & d.p1000m.notna()
    for shorter, longer in pairwise(SPEEDS):
        sound &= ~(d[f"p{longer}"] > 1.03 * d[f"p{shorter}"])
    return d[sound].reset_index(drop=True)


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


def athletes(folder: Path, run: bool) -> dict[str, list[Outing]]:
    d = read_runs(folder) if run else duckdb.sql(f"select * from '{folder}/rides-*.parquet'").df()
    sizes, efforts = (SPEEDS, RUN_EFFORT) if run else (POWERS, EFFORT)
    top = d.a.map(d[d.top.between(120, 215)].groupby("a").top.quantile(0.99))
    d["all_out"] = False
    for name, (heart, least, longer, shorter) in efforts.items():
        found = d[heart] > least * top
        for other, most in longer.items():
            found &= d[f"p{other}"].fillna(0) < most * d[f"p{name}"]
        for other, most in shorter.items():
            found &= d[f"p{other}"].fillna(np.inf) < most * d[f"p{name}"]
        if name == "half_marathon":
            found &= d.km <= HALF_AT_MOST
        d["all_out"] |= found
    out = defaultdict(list)
    held = d[[f"p{name}" for name in sizes]].to_numpy()
    for athlete, day, all_out, row in zip(d.a, pd.to_datetime(d.d).dt.date, d.all_out, held, strict=True):
        bests = {s: float(w) for s, w in zip(sizes.values(), row, strict=True) if w > 0}
        out[athlete].append(Outing(day, bests, all_out))
    return {athlete: rides for athlete, rides in out.items() if sum(r.all_out for r in rides) > 1}


def score(item: tuple[str, list[Outing]], shape: Shape) -> list[tuple]:
    athlete, rides = item
    first, before, rows = min(r.day for r in rides), {}, []
    trained = [(r.day, r.bests.get(shape.reference, 0.0)) for r in rides if not r.all_out]
    for judged in AbilityCurve(rides, shape).judged:
        size, day = judged.estimate.size, judged.day
        end = "long" if size >= shape.long_from else size
        gap = (day - before.get(end, dt.date.min)).days
        before[end] = day
        apart = abs(math.log(judged.value / judged.latest))
        if (day - first).days < RUN_UP_DAYS or gap < REPEAT_DAYS or apart > APART:
            continue
        month, half = (max((w for d, w in trained if 0 < (day - d).days <= n), default=0.0) for n in (28, 180))
        rows.append((athlete, size, 100 * math.log(judged.estimate.value / judged.value),
                     100 * math.log(judged.latest / judged.value), judged.inside, gap,
                     50 * math.log(judged.estimate.high / judged.estimate.low), month / half if half else 1.0))
    return rows


def look_back(item: tuple[str, list[Outing]]) -> list[tuple]:
    """Each hidden effort's 20 minutes against what the efforts left say of its day."""
    athlete, rides = item
    first, rows = min(r.day for r in rides).toordinal(), []
    hidden = AbilityCurve(rides)._long
    random.Random(athlete).shuffle(hidden)
    for effort in hidden[:HIDDEN]:
        n, day = effort.day, dt.date.fromordinal(effort.day)
        left = AbilityCurve([r for r in rides if not (r.all_out and r.day == day)])
        before, after = [e for e in left._long if e.day < n], [e for e in left._long if e.day > n]
        if not (before and after) or n - first < RUN_UP_DAYS:
            continue
        a, b = before[-1], after[0]
        if min(n - a.day, b.day - n) < REPEAT_DAYS or max(abs(e.reached - effort.reached) for e in (a, b)) > APART:
            continue
        morning = left.on(day, [BIKE.reference])
        said = a.reached, math.log(morning[0].value) if morning else math.nan, math.log(left.settled(day)), b.reached
        rows.append((athlete, b.day - a.day, b.day - n, *(100 * (w - effort.reached) for w in said)))
    return rows


def gained(better: pd.Series, worse: pd.Series, athlete: pd.Series) -> str:
    """How much smaller the one miss is than the other, resampled over riders."""
    gain = (worse.abs() - better.abs()).groupby(athlete).agg(["sum", "size"]).to_numpy()
    draws = gain[np.random.default_rng(0).integers(0, len(gain), (2000, len(gain)))].sum(axis=1)
    low, high = np.percentile(draws[:, 0] / draws[:, 1], [2.5, 97.5])
    return f"gain {gain[:, 0].sum() / gain[:, 1].sum():.2f} points, 95 % {low:.2f} to {high:.2f}, {len(gain)} riders"


def report_back(o: pd.DataFrame) -> None:
    curve = o[o.morning.notna()]
    parts = [("all", curve), *((f"{low} to {high} days between", curve[(curve.gap >= low) & (curve.gap < high)])
                               for low, high in ((10, 30), (30, 90), (90, 365), (365, 9999))),
             ("no curve that morning", o[o.morning.isna()]),
             *((f"the next {low} to {high} days on", o[(o.ahead > low) & (o.ahead <= high)])
               for low, high in ((0, 90), (0, 30), (30, 60), (60, 90)))]
    for name, part in parts:
        misses = "  ".join(f"{rule} {part[rule].abs().mean():5.2f} % ({part[rule].mean():+.1f})"
                           for rule in ("before", "morning", "settled", "after"))
        print(f"{name:24s} n {len(part):5d} of {part.athlete.nunique()}  {misses}  "
              f"nearer {(part.settled.abs() < part.morning.abs()).mean():.0%}")
    print(gained(curve.settled, curve.morning, curve.athlete))


def report(name: str, o: pd.DataFrame) -> None:
    curve, latest = o.curve.abs(), o.latest.abs()
    print(f"{name:24s} n {len(o):5d}  curve {curve.mean():5.2f} % ({o.curve.mean():+.1f})  "
          f"latest {latest.mean():5.2f} % ({o.latest.mean():+.1f})  nearer {(curve < latest).mean():.0%}  "
          f"inside {o.inside.mean():.1%}  half width {o.width.mean():.1f} %")


def main() -> None:
    folder, half = Path(sys.argv[1]), "A" if "A" in sys.argv[2:] else "B"
    back, run = "back" in sys.argv[2:], "run" in sys.argv[2:]
    shape = RUN if run else BIKE
    folder.mkdir(parents=True, exist_ok=True)
    (download_runs if run else download)(folder)
    found = athletes(folder, run)
    names = sorted(found)
    random.Random(11).shuffle(names)
    chosen = names[::2] if half == "A" else names[1::2]
    with ProcessPoolExecutor() as pool:
        scored = pool.map(look_back if back else partial(score, shape=shape), [(n, found[n]) for n in chosen],
                          chunksize=16)
        rows = [row for rows in scored for row in rows]
    if back:
        report_back(pd.DataFrame(rows, columns=["athlete", "gap", "ahead", "before", "morning", "settled", "after"]))
        return
    o = pd.DataFrame(rows, columns=["athlete", "size", "curve", "latest", "inside", "gap", "width", "month"])
    print(f"half {half}: {o.athlete.nunique()} athletes")
    for size, part in o.groupby("size"):
        report(f"{size:g} m" if run else f"{size / 60:g} min", part)
    o = o[o["size"] >= shape.long_from]
    report("3 km and longer" if run else "10 min and longer", o)
    report("90 days or more since", o[o.gap >= 90])
    report("after an easy month", o[o.month < 0.9])
    report("after a very easy month", o[o.month < 0.8])
    print(gained(o.curve, o.latest, o.athlete))


if __name__ == "__main__":
    main()
