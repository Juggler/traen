"""traen's own functions on the exported nights: for every day with an observed value, each metric's shown numbers
as the dose's `latest` and the `wellness` tool compute them (latest_readings._hrv / _banded): the 7-day mean, its
reference median and nights, the z, the word, and the 3-night mean. Run with traen's .venv:

    .venv/bin/python research/investigations/2026-12-11-shown-numbers-noise/code/traen_rules.py [pattern] [out.csv]

Illness days: the recorded ones (days.illness_id) are passed in and left out, as traen leaves them out."""

from __future__ import annotations

import csv
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from load import load, private_dir  # noqa: E402

from traen.analytics import wellness_view as wv  # noqa: E402
from traen.db.models import WellnessMetric, WellnessStatus  # noqa: E402


def main(pattern: str, out_name: str, ill_file: str | None = None) -> None:
    rows = load(pattern)
    ill: frozenset[dt.date] = frozenset()
    if ill_file:
        ill = frozenset(dt.date.fromisoformat(x.strip()) for x in open(private_dir() / "data" / ill_file) if x.strip())
    today = rows[-1][0]
    readings = {}
    for day, vals in rows:
        for m, v in vals.items():
            if v is not None:
                readings[(day, m)] = wv.WellnessReading(day, WellnessMetric(m), WellnessStatus.OBSERVED, v)
    out = []
    for m in ("resting_hr", "sleep_duration", "overnight_hrv"):
        cfg = wv.METRIC_CFG[m]
        days = [d for d, vals in rows if vals[m] is not None]
        bands = wv.daily_baselines(readings, m, days, today=today, cfg=cfg, ill_days=ill)
        hrv = {d: vals[m] for d, vals in rows if vals[m] is not None} if m == "overnight_hrv" else None
        for day, b in zip(days, bands):
            rec = dict(metric=m, day=day.isoformat(), r3=b.rolling_3d_mean, n3=b.rolling_3d_n, r7=b.rolling_7d_mean,
                       n7=b.rolling_7d_n, ref_med=b.rolling_7d_ref_median, ref_n=b.rolling_7d_ref_n,
                       ref_spread=b.rolling_7d_ref_spread, z=b.z_rolling_7d, word=b.deviation_rolling_7d)
            if hrv is not None:
                e = wv._compute_hrv_endpoint(hrv, day, ill)
                rec.update(r7=None if e.trend_ln is None else __import__("math").exp(e.trend_ln), n7=e.trend_n,
                           ref_med=None if e.reference_median_ln is None else __import__("math").exp(e.reference_median_ln),
                           ref_n=e.reference_n, ref_spread=e.reference_scale_ln, z=e.delta_scale,
                           word=e.band or e.state)
            out.append(rec)
    with open(private_dir() / out_name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(f"{len(out)} rows -> {out_name}")


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["well_202[2-5]*.txt", "traen_rules_explore.csv"]))
