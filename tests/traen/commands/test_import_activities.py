"""`traen import-activities` — bulk import of an athlete's pre-device log through the manual write path."""

import json

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session

pytestmark = pytest.mark.usefixtures("cli_subject")  # without --athlete, the athlete TRAEN_SUBJECT names


def _row(**kw) -> str:
    base = {
        "sport": "swim",
        "title": "Swim 2,900 m",
        "date": "2018-07-02",
        "duration_minutes": 63,
        "distance_km": 2.9,
        "notes": "Crawl and fly. Imported from an old training sheet.",
        "source": "import",
    }
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


def _file(tmp_path, *lines: str):
    path = tmp_path / "sessions.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _raws():
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:  # the athlete cli_subject names
        return s.execute(select(RawActivity)).scalars().all()


def test_dry_run_writes_nothing_and_says_what_it_would(tmp_path):
    strength = _row(sport="strength", title="Strength 90 min", duration_minutes=90, distance_km=None)
    path = _file(tmp_path, _row(), strength)
    result = CliRunner().invoke(app, ["import-activities", str(path), "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["applied"] is False
    assert report["written"] == 2
    assert report["by_year_sport"] == {"2018": {"strength": 1, "swim": 1}}
    assert _raws() == []


def test_apply_writes_through_the_manual_path_and_a_rerun_writes_nothing(tmp_path):
    path = _file(tmp_path, _row(), _row(date="2018-07-04", title="Swim 3,000 m", distance_km=3.0))
    first = CliRunner().invoke(app, ["import-activities", str(path), "--apply", "--json"])
    assert first.exit_code == 0, first.output
    assert json.loads(first.output)["written"] == 2

    raws = _raws()
    assert len(raws) == 2
    assert {r.provider for r in raws} == {"manual"}
    assert {r.generated_by for r in raws} == {"import"}
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        results = s.execute(select(ActivityResult)).scalars().all()
    assert sorted(a.duration_minutes for a in results) == [63, 63]
    assert {a.generated_by for a in results} == {"import"}

    again = CliRunner().invoke(app, ["import-activities", str(path), "--apply", "--json"])
    assert again.exit_code == 0, again.output
    report = json.loads(again.output)
    assert report["written"] == 0
    assert len(report["duplicates"]) == 2
    assert len(_raws()) == 2


def test_dry_run_reports_an_in_file_same_day_same_sport_collision(tmp_path):
    path = _file(tmp_path, _row(), _row(title="Swim again"))
    result = CliRunner().invoke(app, ["import-activities", str(path), "--json"])
    report = json.loads(result.output)
    assert report["written"] == 1
    assert report["duplicates"] == ["line 2: 2018-07-02 swim — Swim again"]


@pytest.mark.parametrize("rows,written", [
    # A 07:00 hour and an untimed swim that day: the untimed one meets any swim of its day.
    ([{"start_time": "07:00"}, {"title": "Swim again"}], 1),
    # Two timed hours that overlap, at different start times.
    ([{"start_time": "07:00"}, {"start_time": "07:30", "title": "Swim again"}], 1),
    # Two timed hours that do not: both are written.
    ([{"start_time": "07:00"}, {"start_time": "18:00", "title": "Evening swim"}], 2),
], ids=["timed-then-untimed", "overlapping-starts", "apart"])
def test_the_dry_run_says_what_apply_then_writes(tmp_path, rows, written):
    """I-3: the dry run once matched rows of one file only on equal date, sport and start time, so it promised
    rows the duplicate guard then refused on --apply."""
    path = _file(tmp_path, *(_row(**row) for row in rows))
    dry = json.loads(CliRunner().invoke(app, ["import-activities", str(path), "--json"]).output)
    applied = json.loads(CliRunner().invoke(app, ["import-activities", str(path), "--apply", "--json"]).output)
    assert (dry["written"], dry["duplicates"]) == (applied["written"], applied["duplicates"])
    assert applied["written"] == written


def test_one_invalid_line_refuses_the_whole_file(tmp_path):
    path = _file(tmp_path, _row(), _row(duration_minutes=0))
    result = CliRunner().invoke(app, ["import-activities", str(path), "--apply"])
    assert result.exit_code == 1
    assert "line 2: duration_minutes" in result.output
    assert _raws() == []


def test_a_row_not_marked_as_an_import_is_refused(tmp_path):
    path = _file(tmp_path, _row(source="chat"))
    result = CliRunner().invoke(app, ["import-activities", str(path), "--apply"])
    assert result.exit_code == 1
    assert "source must be 'import'" in result.output
    assert _raws() == []
