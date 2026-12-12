"""Load the private wellness export (one line a month: `YYYY-MM<TAB>hrv,rhr,sleep;...` a day, empty when
unobserved), standard library only, so traen's .venv and the research environment both read it.

The export was taken with `query_training_data` (see ../log.md for the SQL); its monthly sums were checked
against a second query. Values never leave the private folder."""

from __future__ import annotations

import datetime as dt
import glob
import os
from pathlib import Path

METRICS = ("overnight_hrv", "resting_hr", "sleep_duration")


def private_dir() -> Path:
    root = os.environ.get("TRAEN_RESEARCH_PRIVATE") or str(Path.home() / "traen-research-private")
    return Path(root) / "2026-12-11-shown-numbers-noise"


def load(pattern: str = "well_*.txt") -> list[tuple[dt.date, dict[str, float | None]]]:
    """Every day in the files matching `pattern`, in date order, with each metric's value or None."""
    out = []
    for path in sorted(glob.glob(str(private_dir() / "data" / pattern))):
        for line in open(path):
            month, body = line.rstrip("\n").split("\t")
            year, mon = map(int, month.split("-"))
            for i, cell in enumerate(body.split(";")):
                vals = cell.split(",")
                out.append((dt.date(year, mon, i + 1),
                            {m: (float(v) if v else None) for m, v in zip(METRICS, vals)}))
    out.sort(key=lambda t: t[0])
    days = [d for d, _ in out]
    assert all((b - a).days == 1 for a, b in zip(days, days[1:])), "the export must hold every day"
    return out
