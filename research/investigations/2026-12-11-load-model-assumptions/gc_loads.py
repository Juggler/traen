"""Two of traen's load instruments on the same rides: power TSS against the HR TRIMP.

Public tier: GoldenCheetah OpenData's example athlete (research/README.md, "Data"). For every ride whose
stream carries both power and heart rate, this recomputes the two figures traen would store if each were the
ride's load basis, with traen's own formulas (traen/transformers/garmin.py):

- power load: (NP / FTP)^2 x timer hours x 100, NP the 30 s rolling mean's fourth-power mean's fourth root;
- HR load: Banister's TRIMP, per-sample weight 0.64 x e^(1.92 x), x the reserve fraction, summed over observed
  samples, scaled to the timer, normalised so one hour at LTHR = 100; the LTHR variant (top = LTHR, x capped at
  1.5) as primary, the published HRmax model (top = observed HRmax, cap 1.0) as a sensitivity; a ride with less
  than 80 % HR coverage gets none (traen's MIN_HR_COVERAGE); resting HR = 0.5 x LTHR (traen's fallback, the
  dataset stores none).

Anchors, per calendar year (the dataset stores the athlete's configured CP but no LTHR): FTP = the year's median
configured CP; LTHR = the heart rate at that power on the year's line of best-20-min HR against best-20-min power
(GoldenCheetah's 20m_critical_power and 20m_critical_power_hr per ride), so both anchors name the same
physiological point. HRmax = the year's second-highest ride maximum (one spike ignored).

Usage: uv run --project research python -I gc_loads.py <extract dir> <out csv> <first year> <last year>
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

MIN_HR_COVERAGE = 0.8
MIN_POWER_COVERAGE = 0.8
MIN_RIDE_S = 20 * 60
TRIMP_B = 1.92


def _f(value):
    if isinstance(value, list):
        value = value[0]
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(out) else out


def _weight(hr: float, rest: float, top: float, cap: float) -> float:
    x = max(0.0, min((hr - rest) / (top - rest), cap))
    return 0.64 * x * math.exp(TRIMP_B * x)


def _np(power: list[float], dt: float) -> float | None:
    window = max(1, round(30 / dt))
    if len(power) < window:
        return None
    rolling, total = [], sum(power[:window])
    rolling.append(total / window)
    for i in range(window, len(power)):
        total += power[i] - power[i - window]
        rolling.append(total / window)
    return (sum(p**4 for p in rolling) / len(rolling)) ** 0.25


def _stream_file(extract: Path, utc: str) -> str:
    """The ride's stream: files are named by local start time, the summary dates in UTC, so the UK offset
    (0 or +1 h) is tried, then -1 and +2 h."""
    start = dt.datetime.strptime(utc[:19], "%Y/%m/%d %H:%M:%S")
    for hours in (0, 1, -1, 2):
        name = (start + dt.timedelta(hours=hours)).strftime("%Y_%m_%d_%H_%M_%S") + ".csv"
        if (extract / name).exists():
            return name
    return ""


def _anchors(rides: list[dict]) -> dict[str, dict]:
    """FTP, LTHR and HRmax per year, from the summary metrics alone."""
    by_year: dict[str, list[dict]] = defaultdict(list)
    for ride in rides:
        by_year[ride["year"]].append(ride)
    out = {}
    for year, group in by_year.items():
        cps = [r["cp"] for r in group if r["cp"]]
        pairs = [(r["p20"], r["hr20"]) for r in group if r["p20"] and r["hr20"] and r["p20"] > 50 and 90 < r["hr20"] < 200]
        maxes = sorted((r["max_hr"] for r in group if r["max_hr"] and r["max_hr"] < 220), reverse=True)
        if not cps or len(pairs) < 5 or len(maxes) < 2:
            continue
        ftp = statistics.median(cps)
        xs, ys = zip(*pairs)
        slope, intercept = statistics.linear_regression(xs, ys)
        lthr = intercept + slope * ftp
        out[year] = {"ftp": ftp, "lthr": lthr, "hr_max": maxes[1], "n_pairs": len(pairs)}
    return out


def main(extract: Path, out_csv: Path, first: int, last: int) -> None:
    summary = json.loads(next(extract.glob("*.json")).read_text())
    rides = []
    for ride in summary["RIDES"]:
        flags = ride.get("data", "")
        year = ride["date"][:4]
        if ride.get("sport") != "Bike" or len(flags) < 5 or flags[3] != "P" or flags[4] != "H":
            continue
        if not first <= int(year) <= last:
            continue
        m = ride["METRICS"]
        rides.append({
            "year": year, "date": ride["date"][:10].replace("/", "-"), "file": _stream_file(extract, ride["date"]),
            "cp": _f(m.get("cp_setting")), "p20": _f(m.get("20m_critical_power")),
            "hr20": _f(m.get("20m_critical_power_hr")), "max_hr": _f(m.get("max_heartrate")),
            "gc_trimp100": _f(m.get("trimp_100_points")), "gc_tss": _f(m.get("coggan_tss")),
        })
    anchors = _anchors(rides)
    rows = []
    for ride in rides:
        a = anchors.get(ride["year"])
        path = extract / ride["file"]
        if a is None or not ride["file"] or not path.exists():
            continue
        secs, power, hr = [], [], []
        with path.open() as fh:
            for rec in csv.DictReader(fh):
                secs.append(float(rec["secs"]))
                power.append(_f(rec["power"]))
                hr.append(_f(rec["hr"]))
        if len(secs) < 3:
            continue
        dt = statistics.median(b - a_ for a_, b in zip(secs, secs[1:]))
        if dt <= 0:
            continue
        n = len(secs)
        timer_s = n * dt
        p_obs = [p for p in power if p is not None]
        h_obs = [h for h in hr if h is not None and h > 0]
        if timer_s < MIN_RIDE_S or len(p_obs) < MIN_POWER_COVERAGE * n or len(h_obs) < MIN_HR_COVERAGE * n:
            continue
        avg_p = sum(p_obs) / len(p_obs)
        np_ = _np(p_obs, dt)
        if not np_ or avg_p <= 0:
            continue
        hours = timer_s / 3600
        power_load = (np_ / a["ftp"]) ** 2 * hours * 100
        rest = 0.5 * a["lthr"]
        scale_lthr = _weight(a["lthr"], rest, a["lthr"], 1.5) * 3600
        hr_lthr = sum(_weight(h, rest, a["lthr"], 1.5) for h in h_obs) * dt * (n / len(h_obs)) / scale_lthr * 100
        top = a["hr_max"] if a["hr_max"] > a["lthr"] else None
        hr_pub = None
        if top is not None:
            scale_pub = _weight(a["lthr"], rest, top, 1.0) * 3600
            hr_pub = sum(_weight(h, rest, top, 1.0) for h in h_obs) * dt * (n / len(h_obs)) / scale_pub * 100
        rows.append({
            "date": ride["date"], "year": ride["year"], "hours": round(hours, 4), "if_power": round(np_ / a["ftp"], 4),
            "vi": round(np_ / avg_p, 4), "power_load": round(power_load, 2), "hr_load_lthr": round(hr_lthr, 2),
            "hr_load_pub": None if hr_pub is None else round(hr_pub, 2),
            "avg_hr_frac": round(sum(h_obs) / len(h_obs) / a["lthr"], 4),
            "gc_trimp100": ride["gc_trimp100"], "gc_tss": ride["gc_tss"],
        })
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"years {first}-{last}: {len(rides)} rides with power and HR flags, {len(rows)} kept; anchors per year:")
    for year, a in sorted(anchors.items()):
        print(f"  {year}: ftp {a['ftp']:.0f} W, lthr {a['lthr']:.1f} bpm, hrmax {a['hr_max']:.0f}, pairs {a['n_pairs']}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
