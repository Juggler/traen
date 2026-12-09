"""A recorded illness in the query snapshot: ``days.illness_id`` (WORKLOG D220).

The athlete's query reads it with its data-dictionary row; the advisors' export
(``traen db export-snapshot``) never reads the plan store and holds neither, under a cache key of its
own; a role that cannot read the store leaves the column out and the answer's note says so; a write
to the plan store moves the data version, so the next query sees the illness. Which days carry the
id is ``tests/traen/plan_items/test_illness_days.py``'s. Made-up content only.
"""

from __future__ import annotations

import csv
import datetime as dt
import sqlite3

import pytest
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_items.seed import seed_item
from traen.analytics.training_query import snapshot
from traen.app import tools
from traen.cli import app
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.refusal import CodedRefused
from traen.timezone import athlete_today

SUBJECT = "query-illness@example.invalid"
ILL = "i_illquery0001"


@pytest.fixture(autouse=True)
def _fresh_cache():
    snapshot.clear_cache()
    yield
    snapshot.clear_cache()


@pytest.fixture
def builds(monkeypatch) -> list[str]:
    """The illness mode of each snapshot build, in order."""
    seen: list[str] = []
    real = snapshot._build

    def counted(session, athlete_id, key, today, zone, mode):
        seen.append(mode)
        return real(session, athlete_id, key, today, zone, mode)

    monkeypatch.setattr(snapshot, "_build", counted)
    return seen


def _illness() -> dict:
    today = athlete_today()
    return {
        "kind": "episode", "status": "resolved", "episode_type": "illness", "site": "chest",
        "onset": (today - dt.timedelta(days=5)).isoformat(), "closed_on": (today - dt.timedelta(days=3)).isoformat(),
        "next_check_on": "not stated", "rests_on": "i_illqfact0001", "current_state": "not stated",
    }


def _athlete(*, ill: bool = True):
    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        noon = dt.datetime.combine(athlete_today() - dt.timedelta(days=10), dt.time(12), tzinfo=dt.UTC)
        add_activity(s, noon, minutes=45, key="ill-q-run-1")
        if ill:
            seed_item(s, ILL, _illness())
    return athlete


def _ask(sql: str) -> dict:
    with use_subject(SUBJECT):
        return tools.query_training_data(sql, 200)


ILL_ROWS = "SELECT count(DISTINCT illness_id), count(illness_id) FROM days"
DESCRIBED = "SELECT count(*) FROM data_dictionary WHERE table_name = 'days' AND column_name = 'illness_id'"


def test_the_query_reads_the_illness_by_id_and_describes_the_column():
    _athlete()
    assert _ask(ILL_ROWS)["rows"] == [[1, 3]]
    assert _ask(DESCRIBED)["rows"] == [[1]]
    assert snapshot.ILLNESS_NOT_READ_NOTE not in _ask(ILL_ROWS)["note"]


#: The ``days.illness_id`` recipes (the column's dictionary row): illnesses by their onset's year, then days ill.
INCIDENCE = ("SELECT substr(first, 1, 4), count(*) FROM (SELECT illness_id, min(date) AS first FROM days "
             "WHERE illness_id IS NOT NULL GROUP BY illness_id) GROUP BY 1")
DAYS_ILL = "SELECT count(illness_id) FROM days"


def test_a_resolved_illness_with_no_last_day_stated_counts_once_by_its_onset_with_one_day():
    athlete = _athlete(ill=False)
    onset = athlete_today() - dt.timedelta(days=7)
    with use_athlete(athlete), open_session() as s:
        seed_item(s, ILL, {**_illness(), "onset": onset.isoformat(), "closed_on": "not stated"})
    assert _ask(INCIDENCE)["rows"] == [[str(onset.year), 1]]
    assert _ask(DAYS_ILL)["rows"] == [[1]]
    assert _ask(f"SELECT date FROM days WHERE illness_id = '{ILL}'")["rows"] == [[onset.isoformat()]]


def test_the_export_never_reads_the_store_and_holds_no_illness(tmp_path, monkeypatch):
    _athlete()

    def refuse(*_args, **_kwargs):
        raise AssertionError("the export read the plan store")

    for name in ("items_readable", "illness_spans", "ill_days"):
        monkeypatch.setattr(snapshot, name, refuse)
    out = tmp_path / "advisor-data"
    result = CliRunner().invoke(app, ["db", "export-snapshot", "--athlete", SUBJECT, str(out)])
    assert result.exit_code == 0, result.output

    with (out / "csv" / "days.csv").open(encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert "illness_id" not in (reader.fieldnames or []) and "date" in (reader.fieldnames or [])
    with (out / "csv" / "data_dictionary.csv").open(encoding="utf-8") as fh:
        assert not [r for r in csv.DictReader(fh) if r["column_name"] == "illness_id"]
    conn = sqlite3.connect(out / "training.sqlite")
    try:
        assert "illness_id" not in {row[1] for row in conn.execute("PRAGMA table_info(days)")}
    finally:
        conn.close()


def test_the_export_and_the_query_never_serve_each_others_snapshot(builds):
    athlete = _athlete()
    with use_athlete(athlete):
        with open_session() as s:
            assert snapshot.current_snapshot(s).illness == "read"
        with open_session() as s:
            exported = snapshot.current_snapshot(s, illness=False)
        assert exported.illness == "left_out"
        with open_session() as s:
            assert snapshot.current_snapshot(s).illness == "read"
    assert builds == ["read", "left_out", "read"]
    assert _ask(ILL_ROWS)["rows"] == [[1, 3]]


def test_a_role_that_cannot_read_the_store_leaves_the_column_out_and_says_so(monkeypatch):
    _athlete()
    monkeypatch.setattr(snapshot, "items_readable", lambda session: False)
    answer = _ask(DESCRIBED)
    assert answer["rows"] == [[0]]
    assert snapshot.ILLNESS_NOT_READ_NOTE in answer["note"]
    with pytest.raises(CodedRefused) as refused:
        _ask("SELECT illness_id FROM days")
    assert "no such column: illness_id" in str(refused.value)


def test_a_plan_item_write_moves_the_version_so_the_next_query_sees_the_illness(builds):
    athlete = _athlete(ill=False)
    assert _ask(ILL_ROWS)["rows"] == [[0, 0]]
    assert _ask(ILL_ROWS)["rows"] == [[0, 0]]
    assert builds == ["read"]  # the same version is served from the cache
    with use_athlete(athlete), open_session() as s:
        seed_item(s, ILL, _illness())
    assert _ask(ILL_ROWS)["rows"] == [[1, 3]]
    assert builds == ["read", "read"]
