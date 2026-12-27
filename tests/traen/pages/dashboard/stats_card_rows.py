"""Each Stats card's rows of chips and its range row, for an athlete with data on every one: one table
for the payload's keys (``test_stats_cards.py`` here) and the screen's labels
(``tests/traen/e2e/test_stats_cards.py``). A card opens on each row's first chip."""

from __future__ import annotations

_SPORTS = ["all", "run", "bike", "swim", "strength"]
#: Each card's rows of chips, by key; a card with no entry has one option.
ROWS = {
    "load.weekly": {"sport": _SPORTS, "measure": ["tss", "hours", "km"]},
    "int.weekly": {"sport": ["all", "run", "bike"]},
    "vol.longest": {"sport": ["run", "bike"], "measure": ["time", "km"]},
    "perf.threshold_history": {"threshold": ["ftp", "threshold_pace", "css"]},
    "perf.best_efforts": {"sport": ["bike", "run"]},
    "perf.ai_curve": {"sport": ["bike", "run"]},
    "perf.ai_zones": {"sport": ["bike", "run"]},
    "perf.efficiency": {"sport": ["bike", "run"]},
    "perf.aerobic": {"metric": ["endurance", "vo2_run", "vo2_bike"]},
    "tbl.bests": {"sport": ["bike", "run"]},
    "tbl.strength": {"part": ["lower", "upper"]},
    "vol.year_over_year": {"sport": ["all", "run", "bike", "swim"], "measure": ["hours", "km", "tss"]},
    "vol.year_by_year": {"sport": _SPORTS, "measure": ["hours", "km", "tss"]},
    "vol.months_by_year": {"sport": _SPORTS, "measure": ["hours", "km", "tss"]},
}
#: The words the screen draws for each row's and chip's key.
LABELS = {
    "sport": "Sport", "measure": "Measure", "threshold": "Threshold", "metric": "Metric",
    "part": "Body part", "lower": "Lower body", "upper": "Upper body",
    "all": "All", "run": "Run", "bike": "Bike", "swim": "Swim", "strength": "Strength",
    "tss": "TSS", "hours": "Hours", "km": "Km", "time": "Time",
    "ftp": "FTP", "threshold_pace": "Threshold pace", "css": "CSS",
    "endurance": "Endurance", "vo2_run": "VO2 run", "vo2_bike": "VO2 bike",
}
_ALL_RANGES = ["3m", "6m", "1y", "2y"]
#: Each card's range row for an athlete with two years and more of everything (the gallery's), and the
#: range it opens on, today's window; a card with no entry has no range row.
RANGES = {
    "load.weekly": (_ALL_RANGES, "6m"), "load.trajectory": (_ALL_RANGES, "3m"), "int.weekly": (_ALL_RANGES, "6m"),
    "vol.longest": (_ALL_RANGES, "6m"), "perf.threshold_history": (["3m", "6m", "1y"], "1y"),
    "perf.best_efforts": (_ALL_RANGES, "3m"),
    "perf.ai_curve": (_ALL_RANGES, "6m"), "perf.ai_zones": (_ALL_RANGES, "6m"),
    "perf.efficiency": (_ALL_RANGES, "6m"),
    "perf.aerobic": (_ALL_RANGES, "1y"),
    "well.hrv": (_ALL_RANGES, "3m"), "well.rhr": (_ALL_RANGES, "3m"), "well.sleep": (_ALL_RANGES, "3m"),
    "well.weight": (_ALL_RANGES, "6m"),
}
