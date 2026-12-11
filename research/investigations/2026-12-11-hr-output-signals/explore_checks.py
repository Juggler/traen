"""EXPLORATORY checks behind log.md's 21:24-21:34 entry, on the exploration export only: the session noise of HR - k*v
and of EF (bpm-equivalent) inside the EF trend's own speed band; wrist-sensor against strap runs; and whether
temperature and duration differences explain differences between runs at most 14 days apart.

Run from the repository's root: uv run --project research python
research/investigations/2026-12-11-hr-output-signals/explore_checks.py (the private folder as in explore_variogram.py).
"""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import explore_variogram as ev  # noqa: E402


def short_pairs(c, max_lag: int = 7):
    t = c.t.to_numpy()
    i, j = np.triu_indices(len(t), 1)
    m = np.abs(t[j] - t[i]) <= max_lag
    return i[m], j[m]


def nugget(c, y, max_lag: int = 7) -> tuple[float, int]:
    i, j = short_pairs(c, max_lag)
    return float(np.sqrt(0.5 * np.mean((y[j] - y[i]) ** 2))), len(i)


def easy(df, lo: float = 0.70, hi: float = 0.88):
    return df[(df.dur >= 30) & (df.ratio >= lo) & (df.ratio <= hi)]


def main() -> None:
    df = ev.load(os.path.join(ev.PRIVATE, "data", "runs_explore.csv"))
    k = ev.K
    # 1) the EF trend's own speed band against the HR-at-pace band, strap runs
    for lo, hi in ((0.70, 0.88), (0.78, 0.88)):
        c = easy(df, lo, hi)
        c = c[c.hs != "w"].sort_values("t").reset_index(drop=True)
        hm = c.hr.median()
        (sh, n), (se, _) = nugget(c, (c.hr - k * c.v).to_numpy()), nugget(c, -np.log(c.ef.to_numpy()) * hm)
        print(f"band {lo}-{hi} strap: runs {len(c)} pairs<=7d {n} hrk {sh:.2f} ef {se:.2f} "
              f"ratioSD {se / sh:.2f} speed SD {c.v.std():.3f}")
    # 2) wrist against strap, overall and in adjacent periods
    wrist, strap = df.hs == "w", df.hs != "w"
    for label, sel in (("wrist all", wrist), ("strap all", strap),
                       ("wrist 2024-06..2024-12", wrist & (df.date >= "2024-06-01") & (df.date < "2025-01-01")),
                       ("strap 2024-10..2025-03", strap & (df.date >= "2024-10-01") & (df.date < "2025-04-01"))):
        c = easy(df[sel]).sort_values("t").reset_index(drop=True)
        if len(c) < 5:
            print(label, "few", len(c))
            continue
        s, n = nugget(c, (c.hr - k * c.v).to_numpy())
        print(f"{label}: runs {len(c)} pairs<=7d {n} hrk nugget SD {s:.2f}")
    # 3) temperature and duration against differences of runs at most 14 days apart
    c = easy(df)
    c = c[c.hs != "w"].sort_values("t").reset_index(drop=True)
    y = (c.hr - k * c.v).to_numpy()
    i, j = short_pairs(c, 14)
    dy = y[j] - y[i]
    d_temp = c.tc.to_numpy()[j] - c.tc.to_numpy()[i]
    d_dur = c.dur.to_numpy()[j] - c.dur.to_numpy()[i]
    ok = ~np.isnan(d_temp)
    x = np.column_stack([d_temp[ok], d_dur[ok]])
    b, *_ = np.linalg.lstsq(x, dy[ok], rcond=None)
    res = dy[ok] - x @ b
    print(f"pairs<=14d with temp: {ok.sum()}; coef per degC {b[0]:.3f} bpm, per min {b[1]:.4f} bpm; "
          f"SD of diffs {dy[ok].std():.2f} -> resid {res.std():.2f}")
    for name, v in (("temp", d_temp[ok]), ("dur", d_dur[ok])):
        print(name, "corr with dy", np.corrcoef(v, dy[ok])[0, 1].round(3))


if __name__ == "__main__":
    main()
