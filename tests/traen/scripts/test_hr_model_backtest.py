"""The personal heart-rate model's backtest script, end to end on a made-up athlete: ``read`` over the census's
read-only connection to a file outside the repository, then ``develop`` and ``score`` from that file alone."""

import datetime as dt
import json
import os
import random

import pytest

from scripts import hr_model_backtest as script
from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.pages.dashboard.stats_seed import add_wellness
from traen.db.context import use_athlete
from traen.db.models import ActivityStream, AnchorId, AnchorSport, WellnessMetric
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

FIRST = script.SCORED_FROM - dt.timedelta(days=60)


def _ride(s, day: dt.date, hr: float, **fields) -> None:
    """An hour at 160 W."""
    row = add_activity(s, dt.datetime.combine(day, dt.time(9), tzinfo=dt.UTC), sport=SportType.BIKE, minutes=60,
                       avg_hr=int(hr), **{"hr_source": HrSource.PAIRED_SENSOR, **fields})
    s.flush()
    s.add(ActivityStream(activity_result_id=row.id, step_s=5, start_ts=row.started_at, payload=encode_stream(
        StreamPayload(step_s=5, pause_masked=True, channels={"hr": [hr] * 720, "power": [160.0] * 720}))))


@pytest.fixture()
def rider(monkeypatch):
    rng = random.Random(2)
    athlete = provision_user("hr-backtest@example.invalid", name="A")
    with use_athlete(athlete), open_session() as s:
        for anchor, value, unit in ((AnchorId.FTP, 250.0, "W"), (AnchorId.LTHR_CYCLING, 160.0, "bpm")):
            add_candidate(s, AnchorSport.CYCLING, anchor, value, unit, FIRST - dt.timedelta(days=20))
        for k in range(-30, 120):
            day = FIRST + dt.timedelta(days=k)
            add_wellness(s, day - dt.timedelta(days=1), WellnessMetric.RESTING_HR, 50.0)
            if k >= 0 and k % 3 == 0:
                _ride(s, day, 142.0 + rng.gauss(0, 2))
        _ride(s, FIRST + dt.timedelta(days=1), 190.0, hr_source=HrSource.WRIST_OPTICAL)
    monkeypatch.setenv("TRAEN_CENSUS_DSN", os.environ["DATABASE_URL"])


def _run(monkeypatch, capsys, command: str, path) -> str:
    monkeypatch.setattr("sys.argv", ["hr_model_backtest.py", command, str(path)])
    script.main()
    return capsys.readouterr().out


def test_the_three_commands_on_a_made_up_rider(rider, monkeypatch, capsys, tmp_path):
    path = tmp_path / "history.json"
    counts = _run(monkeypatch, capsys, "read", path)
    assert '"bike: wrist sensor": 1' in counts and "hr-backtest" not in counts
    history = json.loads(path.read_text())
    assert len(history["stretches"]) == 40 and {s["hr"] < 160 for s in history["stretches"]} == {True}

    chosen = _run(monkeypatch, capsys, "develop", path)
    assert '"bike": 20' in chosen and "Settings(" in chosen  # the scored period's twenty are not read

    report = _run(monkeypatch, capsys, "score", path)
    bike = next(line for line in report.splitlines() if line.startswith("== bike"))
    assert '"passes": true' in bike  # 142 at 0.64 of FTP is over the table's 110 to 134


def test_the_file_stays_outside_the_repository():
    with pytest.raises(SystemExit, match="outside the repository"):
        script._read(script.REPO / "history.json")
