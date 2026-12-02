"""`traen db export-snapshot` writes one athlete's training-data snapshot to a new folder outside
every git work tree, on a read-only connection, and writes nothing to the database.

The snapshot's own content is `tests/traen/app/test_query_training_data.py`'s; this holds the
command: the folder rules, the files, the athlete scope and the printed line.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import sqlite3

import pytest
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from traen.analytics.training_query import snapshot
from traen.analytics.training_query.dictionary import TABLES
from traen.cli import app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType


@pytest.fixture(autouse=True)
def _fresh_cache():
    snapshot.clear_cache()
    yield
    snapshot.clear_cache()


def _noon(days_ago: int) -> dt.datetime:
    day = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=days_ago)
    return dt.datetime.combine(day, dt.time(12, 0), tzinfo=dt.UTC)


def _export(subject: str, out) -> object:
    return CliRunner().invoke(app, ["db", "export-snapshot", "--athlete", subject, str(out)])


def test_it_writes_the_sqlite_file_and_one_csv_per_table_for_the_named_athlete_only(tmp_path):
    alice = provision_user("export-alice@example.com")
    bob = provision_user("export-bob@example.com")
    with use_athlete(alice), open_session() as s:
        add_activity(s, _noon(3), sport=SportType.RUN, minutes=50, load_score=60.0, key="a-1")
        add_activity(s, _noon(2), sport=SportType.BIKE, minutes=90, load_score=80.0, key="a-2")
    with use_athlete(bob), open_session() as s:
        add_activity(s, _noon(1), sport=SportType.SWIM, minutes=40, load_score=33.0, key="b-1")

    out = tmp_path / "advisor-data"
    result = _export("export-alice@example.com", out)
    assert result.exit_code == 0, result.output
    assert "export-alice@example.com" not in result.output
    line = json.loads(result.stdout)
    assert line["athlete"] == str(alice) and line["rows"]["activities"] == 2

    assert sorted(p.name for p in (out / "csv").iterdir()) == sorted(f"{t.name}.csv" for t in TABLES)
    with (out / "csv" / "activities.csv").open(encoding="utf-8") as fh:
        activities = list(csv.DictReader(fh))
    assert sorted(a["sport"] for a in activities) == ["bike", "run"]
    with (out / "csv" / "data_dictionary.csv").open(encoding="utf-8") as fh:
        assert sum(1 for _ in csv.DictReader(fh)) == line["rows"]["data_dictionary"] > 0

    conn = sqlite3.connect(out / "training.sqlite")
    try:
        assert conn.execute("SELECT count(*) FROM activities").fetchone() == (2,)
    finally:
        conn.close()


def test_a_folder_that_exists_or_lies_in_a_git_work_tree_is_refused_before_any_read(tmp_path):
    provision_user("export-refused@example.com")
    existing = tmp_path / "there"
    existing.mkdir()
    assert _export("export-refused@example.com", existing).exit_code == 2

    tree = tmp_path / "clone"
    (tree / ".git").mkdir(parents=True)
    result = _export("export-refused@example.com", tree / "data")
    assert result.exit_code == 2 and "git work tree" in result.output
    assert not (tree / "data").exists()


def test_an_unknown_subject_is_refused_without_echoing_it(tmp_path):
    result = _export("nobody@example.com", tmp_path / "out")
    assert result.exit_code == 3 and "nobody@example.com" not in result.output
    assert not (tmp_path / "out").exists()
