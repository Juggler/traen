"""The ``flag-readers`` guard must catch what it claims (WP34, WORKLOG D63).

Green on the served tree, red on planted offenders in a scratch ``traen/`` tree: the check takes ``root`` and
``readers`` for exactly this, so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

from scripts.harness import data_kept, gate

ROOT = Path(__file__).resolve().parents[3]


READERS = {
    "analytics/reader.py::best_of": "athlete_flagged",
    "analytics/curve.py::efforts": "BLOCKING_ANOMALIES",
}


def _scratch(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "traen"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


_GOOD = {
    "analytics/threshold_state/candidates.py": (
        "ATHLETE_FLAGGED = 'athlete_flagged'\n"
        "def athlete_flagged(anomalies):\n"
        "    return isinstance(anomalies, list) and ATHLETE_FLAGGED in anomalies\n"
    ),
    "analytics/reader.py": (
        "from traen.analytics.threshold_state.candidates import athlete_flagged\n"
        "def best_of(rows):\n"
        "    return max(r.peak for r in rows if not athlete_flagged(r.anomalies))\n"
    ),
    "analytics/curve.py": (
        "from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES\n"
        "def efforts(anomalies):\n"
        "    return or_(*[anomalies.like(f'%{a}%') for a in sorted(BLOCKING_ANOMALIES)])\n"
    ),
    # Filtering the code out of a list is no membership test of it.
    "sync/activity_flags.py": (
        "def stamp(row, live):\n"
        "    codes = [c for c in row.anomalies if c != ATHLETE_FLAGGED]\n"
    ),
}


def test_the_served_tree_passes():
    result = data_kept.check_flag_readers()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    """A check nothing runs guards nothing."""
    assert gate.CHECKS["flag-readers"].run is data_kept.check_flag_readers


def test_the_legitimate_shapes_pass(tmp_path):
    result = data_kept.check_flag_readers(_scratch(tmp_path, _GOOD), READERS)
    assert result.ok, result.detail


def test_a_census_reader_that_never_reads_the_predicate_fails(tmp_path):
    files = dict(_GOOD, **{"analytics/reader.py": "def best_of(rows):\n    return max(r.peak for r in rows)\n"})
    result = data_kept.check_flag_readers(_scratch(tmp_path, files), READERS)
    assert not result.ok
    assert "traen/analytics/reader.py::best_of: reads a recording's efforts but never athlete_flagged" in result.detail


def test_a_census_reader_that_is_gone_fails(tmp_path):
    files = dict(_GOOD, **{"analytics/curve.py": "def renamed(anomalies):\n    return BLOCKING_ANOMALIES\n"})
    result = data_kept.check_flag_readers(_scratch(tmp_path, files), READERS)
    assert not result.ok and "traen/analytics/curve.py::efforts: the census reader is gone" in result.detail


def test_a_second_copy_of_the_predicate_fails(tmp_path):
    files = dict(_GOOD, **{"analytics/other.py": (
        "def keep(rows):\n"
        "    return [r for r in rows if ATHLETE_FLAGGED not in (r.anomalies or [])]\n"
        "def drop(rows):\n"
        "    return [r for r in rows if 'athlete_flagged' in r.anomalies]\n"
    )})
    result = data_kept.check_flag_readers(_scratch(tmp_path, files), READERS)
    assert not result.ok
    assert "traen/analytics/other.py:2: tests the flag's code itself" in result.detail
    assert "traen/analytics/other.py:4: tests the flag's code itself" in result.detail
