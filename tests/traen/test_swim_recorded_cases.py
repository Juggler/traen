"""The athlete's recorded swim reports as test data for the swim-parse eval: ``traen swim recorded-cases OUT``.

A read-only operator command: it writes one case per distinct recorded report (the words, the CSS the report
froze, the planned pool, and the parse the athlete accepted as the labels) to a directory OUTSIDE the
repository, and prints counts only. Each case is the eval's own case file (``scripts/eval/swim_parse.py``,
``--corpus``), and the eval scores a candidate on the accepted parse's agreement form: a parse of the same words
as recorded scores right, one that reads them otherwise is a miss, silent unless the gate asked. Athlete text
never enters git: a directory inside the repository is refused.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from typer.testing import CliRunner

from scripts.eval import swim_parse as swim_eval
from tests.traen.swim_report_fixtures import SESSION, SWIM_WEEK_YAML, _seed_week
from traen.analytics.swim_fill import fill_report
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.readonly_grants import FENCED_TABLES, SECRET_TABLES
from traen.db.session import get_engine, session_scope
from traen.interactions import swim_export
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.sync.manual import log_manual_activity

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

REPO = Path(__file__).resolve().parents[2]

WRITTEN = "10x100 on 2:00 holding 1:30, 20 min"
VAGUE = "lots of 25s fast, easy swimming for the rest, 1000 m in 30 min"


def _written(css: float | None = 85.0) -> SwimReport:
    """10 x 100 on 2:00 holding 1:30 in 20 minutes: every number stated, and nothing to ask."""
    return SwimReport(
        text=WRITTEN, pool_length_m=25, total_minutes=20, css_seconds_per_100m=css, confirmed=True,
        sets=[SwimSet(order=1, label="10x100", intent="work", reps=10, rep_distance_m=100, rep_seconds=90,
                      send_off_seconds=120, stated=["rep_distance_m", "rep_seconds", "send_off_seconds"])],
    )


def _vague() -> SwimReport:
    """A count left to a word and a part with no distance against a stated 1000 m: the fill completes it."""
    return fill_report(SwimReport(
        text=VAGUE, total_minutes=30, total_distance_m=1000, css_seconds_per_100m=85.0, confirmed=True,
        sets=[
            SwimSet(order=1, label="lots of 25s fast", intent="work", reps=1, count_word="many",
                    rep_distance_m=25, intensity=["sprint"], stated=["rep_distance_m"]),
            SwimSet(order=2, label="easy swimming for the rest", intent="recovery", reps=1, intensity=["easy"]),
        ],
    ), planned_pool_m=25)


def _log(day: dt.date, report: SwimReport, **fields) -> ManualActivityLog:
    return ManualActivityLog.model_validate({"sport": "swim", "title": "Pool swim", "date": day,
                                             "duration_minutes": report.total_minutes, "source": "dashboard",
                                             "swim_report": report, **fields})


@pytest.fixture
def recorded(cli_subject):
    """The CLI's athlete with three swim reports recorded, one of them the planned 25 m pool swim and one a
    second send of the same words, and a run with no report."""
    _seed_week(DEFAULT_ATHLETE_ID, SWIM_WEEK_YAML)
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(get_engine()) as s:
        log_manual_activity(s, _log(dt.date(2026, 7, 8), _vague(), planned_session_id=SESSION))
        log_manual_activity(s, _log(dt.date(2026, 7, 1), _written()))
        log_manual_activity(s, _log(dt.date(2026, 7, 3), _written()), allow_duplicate=True)
        log_manual_activity(s, ManualActivityLog.model_validate({
            "sport": "run", "title": "Easy run", "date": dt.date(2026, 7, 2), "duration_minutes": 40,
            "source": "dashboard"}))


def test_the_command_writes_one_eval_case_per_distinct_report_and_prints_counts_only(recorded, tmp_path):
    out = tmp_path / "recorded"
    result = CliRunner().invoke(app, ["swim", "recorded-cases", str(out)])
    assert result.exit_code == 0, result.output

    cases = {case["text"]: case for case in swim_eval.load_cases(None, out)}  # the eval's own loader
    assert sorted(cases) == sorted([WRITTEN, VAGUE])
    written, vague = cases[WRITTEN], cases[VAGUE]
    assert written["expected"] == {"agreement": "10x100m @1:30 st2:00", "total_distance_m": 1000.0,
                                   "swum_seconds_range": [1053, 1287]}  # 19.5 min swum, nine rests in it
    assert written["css_seconds_per_100m"] == 85.0 and "planned_pool_length" not in written
    # The planned session's pool reaches the case, and the labels are the parse before the fill.
    assert vague["planned_pool_length"] == "25m"
    assert vague["expected"]["agreement"] == "25m\n?m"
    assert vague["expected"]["total_distance_m"] == 1000.0
    assert all(case["name"].startswith("recorded-") for case in cases.values())

    # Counts only: no text, set or path of the athlete's is printed.
    assert result.stdout.strip().splitlines() == [
        "recorded reports: 2", "with a CSS: 2", "with a planned pool: 1", "repeated texts skipped: 1",
        "unreadable rows skipped: 0"]
    for word in ("10x100", "25s", SESSION, str(tmp_path)):
        assert word not in result.output


def test_a_recorded_case_scores_its_own_parse_right_and_another_reading_as_a_miss(recorded, tmp_path):
    out = tmp_path / "recorded"
    assert CliRunner().invoke(app, ["swim", "recorded-cases", str(out)]).exit_code == 0
    case = next(c for c in swim_eval.load_cases(None, out) if c["text"] == WRITTEN)

    same = swim_eval.score_case(case, _written())
    assert (same["agreement_exact"], same["distance_ok"], same["breaches"], same["silent_error"]) == (
        True, True, [], False)

    misread = _written().model_copy(update={"sets": [_written().sets[0].model_copy(update={"rep_seconds": 95})]})
    other = swim_eval.score_case(case, misread)
    assert other["agreement_exact"] is False and other["clean"] and other["silent_error"]  # nothing asked

    nine = _written().model_copy(update={"sets": [_written().sets[0].model_copy(update={"reps": 9})]})
    assert (swim_eval.score_case(case, nine)["agreement_exact"], swim_eval.score_case(case, nine)["distance_ok"]) == (
        False, False)

    unstated = _written().model_copy(update={"sets": [_written().sets[0].model_copy(update={
        "stated": ["rep_distance_m", "send_off_seconds"]})]})
    assert swim_eval.score_case(case, unstated)["agreement_exact"] is False  # a stated pace read as inferred


def test_a_directory_inside_the_repository_is_refused(recorded):
    for path in (REPO / ".gallery" / "recorded", Path(".") / "recorded"):
        result = CliRunner().invoke(app, ["swim", "recorded-cases", str(path)])
        assert result.exit_code == 2, result.output
        assert swim_export.INSIDE_REPO in result.output


def test_the_export_reads_no_secret_or_fenced_table():
    """It runs on the read-only role, which reads neither."""
    assert not set(swim_export.TABLES_READ) & (set(SECRET_TABLES) | set(FENCED_TABLES))
