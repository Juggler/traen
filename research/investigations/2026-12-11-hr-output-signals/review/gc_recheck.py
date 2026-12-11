"""REVIEWER'S TEST (not the researcher's). H2 re-checked with the cyclist's streams read at their real sampling.

The archive's streams are mostly 1 s (some 1.26 s), not 5 s as gc_summarise.py assumes, so its `minutes` is five
times the ride's length (its 30-minute floor admits rides of 6 minutes) and its "NP" is a 6-second rolling mean's
fourth-power mean, not a 30-second one. This script summarises each ride again with the time span of its stream, a
30 s time-based rolling window for NP (Coggan's definition), and GoldenCheetah's own `coggan_np` from the archive's
summary JSON as a cross-check; then repeats gc_prequential.py's design (b within 28-day blocks on the exploration
rides, the exploration's NP P10-P90 band, 56-day lookback, at least 3 prior rides, targets from 2013-01-01) and adds
the comparison H2 left out: the ratio against the intercept with the output held equal on NP (b fitted on NP the
same way). Seed and tests as prequential.py's `compare`.

Usage (from the repository's root): uv run --project research python -I
research/investigations/2026-12-11-hr-output-signals/review/gc_recheck.py <unzipped dir> <summary json> <out dir>
Output: printed; keep it in the private folder.
"""

from __future__ import annotations

import glob
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prequential import compare  # noqa: E402

SPLIT = "2013-01-01"


def summarise(path: str) -> dict | None:
    try:
        df = pd.read_csv(path)
    except Exception:
        return None
    if not {"secs", "hr", "power"} <= set(df.columns) or len(df) < 12:
        return None
    hr, pw = df["hr"].to_numpy(float), df["power"].to_numpy(float)
    hr_ok = hr > 0
    pw_share = float((pw > 0).mean())
    if hr_ok.mean() < 0.8 or pw_share < 0.5:
        return None
    secs = df["secs"].to_numpy(float)
    step = float(np.median(np.diff(secs)))
    minutes = len(df) * step / 60.0
    s = pd.Series(np.nan_to_num(pw), index=pd.to_timedelta(secs, unit="s"))
    roll = s.rolling("30s").mean()
    roll = roll[s.index >= s.index[0] + pd.Timedelta(seconds=30)]
    name = os.path.basename(path)[:-4]
    return {
        "date": f"{name[0:4]}-{name[5:7]}-{name[8:10]}", "start": name[11:16].replace("_", ":"),
        "hms": name[11:19], "minutes": minutes, "minutes_5s": len(df) * 5 / 60.0, "step": step,
        "hr": float(hr[hr_ok].mean()), "ap": float(np.nan_to_num(pw).mean()),
        "np30": float(np.mean(roll.to_numpy() ** 4) ** 0.25),
        "np6": float(np.mean(pd.Series(pw).rolling(6, min_periods=6).mean().dropna().to_numpy() ** 4) ** 0.25),
    }


def gc_metrics(path: str) -> pd.DataFrame:
    rides = json.load(open(path))["RIDES"]
    rows = []
    for r in rides:
        m = r.get("METRICS", {})
        ts = pd.Timestamp(r["date"].replace(" UTC", ""))
        np_ = m.get("coggan_np")
        rows.append({"utc": ts, "mmss": ts.strftime("%M_%S"),
                     "gc_np": float(np_[0] if isinstance(np_, list) else np_) if np_ not in (None, "") else np.nan})
    return pd.DataFrame(rows)


def fit_b(explore: pd.DataFrame, col: str) -> float:
    d = explore[explore.minutes >= 30].copy()
    d["block"] = d.day // 28
    x = d[col] - d.groupby("block")[col].transform("mean")
    y = d.hr - d.groupby("block").hr.transform("mean")
    return float((x * y).sum() / (x * x).sum())


def run(allr: pd.DataFrame, npcol: str, label: str, seed: int = 20261211) -> None:
    explore = allr[allr.date < SPLIT]
    b_ap, b_np = fit_b(explore, "ap"), fit_b(explore, npcol)
    lo, hi = np.percentile(explore[explore.minutes >= 30][npcol], [10, 90])
    pool = allr[(allr.minutes >= 30) & (allr[npcol] >= lo) & (allr[npcol] <= hi)]
    targets = pool[pool.date >= SPLIT]
    rows = []
    for _, r in targets.iterrows():
        prior = pool[(pool.day >= r.day - 56) & (pool.day <= r.day - 1)]
        if len(prior) < 3:
            continue
        rows.append({
            "day": r.day,
            "err_hrb": r.hr - (float(np.median(prior.hr - b_ap * prior.ap)) + b_ap * r.ap),
            "err_ef": r.hr - r[npcol] / float(np.median(prior[npcol] / prior.hr)),
            "err_naive": r.hr - float(np.median(prior.hr)),
            "err_efap": r.hr - r.ap / float(np.median(prior.ap / prior.hr)),
            "err_hrbnp": r.hr - (float(np.median(prior.hr - b_np * prior[npcol])) + b_np * r[npcol]),
        })
    out = pd.DataFrame(rows).sort_values("day")
    vi = (targets[npcol] / targets.ap).median()
    print(f"== {label}: targets {len(out)}; cohort band from exploration; median VI of targets {vi:.3f}")
    compare(out, "hrb", "ef", seed, "H2 primary as designed: ef(NP) vs hrb(AP)")
    compare(out, "hrb", "efap", seed, "ef(AP) vs hrb(AP), output held equal on AP")
    compare(out, "hrbnp", "ef", seed, "REVIEWER: ef(NP) vs hrb(NP), output held equal on NP")
    compare(out, "ef", "naive", seed, "naive vs ef(NP)")
    compare(out, "hrbnp", "naive", seed, "naive vs hrb(NP)")


def main() -> int:
    src, js, out = sys.argv[1], sys.argv[2], sys.argv[3]
    rows = [r for f in sorted(glob.glob(os.path.join(src, "*.csv"))) if (r := summarise(f))]
    df = pd.DataFrame(rows).sort_values(["date", "start"])
    df["day"] = (pd.to_datetime(df.date) - pd.Timestamp("2005-01-01")).dt.days
    os.makedirs(out, exist_ok=True)
    df.to_csv(os.path.join(out, "gc_rides_resummarised.csv"), index=False)
    print(f"rides with HR and power: {len(df)}; sampling step (s): {df.step.round(2).value_counts().to_dict()}")
    print(f"true minutes / gc_summarise minutes, median {np.median(df.minutes / df.minutes_5s):.3f}; rides under 30 "
          f"true minutes that pass the 5 s floor: {int(((df.minutes < 30) & (df.minutes_5s >= 30)).sum())}")
    gm = gc_metrics(js)
    df["mmss"] = df.hms.str[3:]
    m = df.merge(gm, on="mmss", how="left")
    m = m[(pd.to_datetime(m.date) - m.utc.dt.normalize()).abs() <= pd.Timedelta(days=1)]
    m = m.drop_duplicates(["date", "start"])
    ok = m.gc_np.notna() & (m.gc_np > 0)
    r30, r6 = np.median(m.np30[ok] / m.gc_np[ok]), np.median(m.np6[ok] / m.gc_np[ok])
    c30, c6 = np.corrcoef(m.np30[ok], m.gc_np[ok])[0, 1], np.corrcoef(m.np6[ok], m.gc_np[ok])[0, 1]
    print(f"matched to GoldenCheetah's coggan_np: {int(ok.sum())}; median ratio ours(30 s)/GC {r30:.3f}, "
          f"ours(6-sample)/GC {r6:.3f}; corr 30 s {c30:.3f}, 6-sample {c6:.3f}")
    print(f"median VI with the 6-sample NP {np.median(df.np6 / df.ap):.3f}, "
          f"with the 30 s NP {np.median(df.np30 / df.ap):.3f}")
    # 1) the researcher's pipeline as run (5 s minutes, 6-sample NP) reproduced from these summaries
    a = df.assign(minutes=df.minutes_5s)
    run(a, "np6", "as run: 5 s minutes, 6-sample NP (should match the confirm log)")
    # 2) true minutes, 6-sample NP
    run(df, "np6", "true minutes, 6-sample NP")
    # 3) true minutes, 30 s NP
    run(df, "np30", "true minutes, 30 s NP (corrected)")
    # 4) true minutes, GoldenCheetah's own NP where matched
    g = df.merge(m[["date", "start", "gc_np"]], on=["date", "start"], how="inner")
    g = g[g.gc_np.notna() & (g.gc_np > 0)]
    run(g, "gc_np", "true minutes, GoldenCheetah's coggan_np")
    return 0


if __name__ == "__main__":
    sys.exit(main())
