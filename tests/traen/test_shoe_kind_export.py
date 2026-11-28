"""The athlete's kind corrections as test data (WP46 PR 3, part 2): ``traen shoes kind-corrections OUT``.

A read-only operator command: it writes one case per corrected run (the athlete set the kind for the session's
present content) to a file OUTSIDE the repository, and prints counts only. Each case is the eval's own case
(``scripts/eval/shoe_pick.py``'s ``EvalCase``, one per line of a JSON list, so ``--corpus`` reads the file as it
is): the session as the job validated and sent it, the athlete's kind as the expected kind, and the model's kind
from the job row as a tag. It runs on the read-only role: nothing it reads is a secret table, and it writes
nothing to the database. Athlete text never enters git: a path inside the repository is refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import time_machine
from sqlalchemy import text
from typer.testing import CliRunner

from scripts.eval import shoe_pick as shoe_eval
from tests.traen.shoe_fixtures import NOW, W42_FOUR, W43, _Client, _seed, _shoe, _sweep
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.readonly_grants import SECRET_TABLES
from traen.db.session import open_session
from traen.enums import ShoeType
from traen.shoes import kind_export, pick_job

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def corrected(cli_subject):
    """The CLI's athlete with two easy runs and a tempo run job-picked; the athlete set Friday's kind to long and
    the tempo run's to fast intervals; Thursday's kind is the model's."""
    athlete = DEFAULT_ATHLETE_ID
    _seed(athlete, W42_FOUR, W43)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(lambda request: "tempo" if "Tempo" in request["messages"][0]["content"] else "easy"))
    with use_athlete(athlete), open_session() as s:
        pick_job.set_session_kind(s, "s_fri0000042", "long")
        pick_job.set_session_kind(s, "s_plus700043", "fast_intervals")
    return athlete


def test_the_command_writes_one_eval_case_per_corrected_run_and_prints_counts_only(corrected, tmp_path):
    out = tmp_path / "corrections.json"
    result = CliRunner().invoke(app, ["shoes", "kind-corrections", str(out)])
    assert result.exit_code == 0, result.output

    cases = shoe_eval.load_cases(out)  # the eval's own loader reads it as it is
    assert sorted((case.expected.value, case.tags[1]) for case in cases) == [
        ("fast_intervals", "model_kind:tempo"), ("long", "model_kind:easy")]
    assert all(case.slice == "correction" and case.tags[0] == "correction" for case in cases)
    friday = next(case for case in cases if case.expected.value == "long")
    assert friday.session["title"] == "Easy Run" and friday.session["sport"] == "run"
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2 + 2  # one case per line, in brackets

    # Counts only: no session id, title, kind or path of the athlete's is printed.
    assert result.stdout.strip().splitlines() == ["corrections: 2", "with the model's kind: 2",
                                                  "without the model's kind: 0"]
    for word in ("s_fri0000042", "Easy Run", "long", str(tmp_path)):
        assert word not in result.output


def test_a_path_inside_the_repository_is_refused(corrected):
    inside = REPO / ".gallery" / "corrections.json"
    for path in (inside, Path(".") / "corrections.json"):
        result = CliRunner().invoke(app, ["shoes", "kind-corrections", str(path)])
        assert result.exit_code == 2, result.output
        assert kind_export.INSIDE_REPO in result.output
        assert not path.exists()


def test_the_command_needs_a_subject(tmp_path):
    result = CliRunner().invoke(app, ["shoes", "kind-corrections", str(tmp_path / "x.json")])
    assert result.exit_code == 2
    assert not (tmp_path / "x.json").exists()


def test_the_export_reads_in_a_read_only_transaction_and_no_secret_table(corrected):
    """What the operator runs on production's read-only role: a write would raise here, and every table it reads
    is one the role is granted (all but the secret tables)."""
    with use_athlete(corrected), open_session() as s:
        s.execute(text("SET LOCAL transaction_read_only = on"))
        cases = kind_export.kind_corrections(s)
    assert len(cases) == 2
    assert not set(kind_export.TABLES_READ) & set(SECRET_TABLES)
    assert set(kind_export.TABLES_READ) == {"session_shoes", "shoe_pick_jobs", "plan_sessions"}


def test_a_correction_for_other_content_is_not_exported(corrected, tmp_path):
    """A correction holds for the content it was made for; once the session changes it is read again, and only
    corrections still standing are exported."""
    from tests.traen.shoe_fixtures import _repurpose

    _repurpose(corrected, "s_fri0000042", "a different purpose")
    with use_athlete(corrected), open_session() as s:
        cases = kind_export.kind_corrections(s)
    assert [case.expected for case in cases] == ["fast_intervals"]


def test_a_case_carries_the_planned_session_and_the_two_kinds_and_nothing_more(corrected, tmp_path, cli_subject):
    """The science post-review of #813: no shoe name or id, no run distance (the session is exactly a planned
    session: its own estimate is the plan's), nothing of the athlete's identity, no note
    or report beyond the planned session itself."""
    from sqlalchemy import select

    from traen.db.shoe_models import Shoe
    from traen.plan.schema import PlannedSession

    out = tmp_path / "c.json"
    assert CliRunner().invoke(app, ["shoes", "kind-corrections", str(out)]).exit_code == 0
    raw = out.read_text(encoding="utf-8")
    cases = json.loads(raw)
    assert {tuple(sorted(case)) for case in cases} == {("expected", "name", "session", "slice", "tags")}
    assert all(len(case["tags"]) == 2 for case in cases)
    for case in cases:  # the session is exactly a planned session, as the plan stores it
        assert PlannedSession.model_validate(case["session"]).model_dump(mode="json") == case["session"]
    with use_athlete(corrected), open_session() as s:
        shoes = list(s.execute(select(Shoe.id, Shoe.name)).all())
    for shoe_id, name in shoes:
        assert str(shoe_id) not in raw and name not in raw
    for word in (str(corrected), cli_subject, "km_run", "comment", "report"):
        assert word not in raw, word


def test_the_file_is_json_a_list_of_cases(corrected, tmp_path):
    out = tmp_path / "c.json"
    assert CliRunner().invoke(app, ["shoes", "kind-corrections", str(out)]).exit_code == 0
    assert isinstance(json.loads(out.read_text(encoding="utf-8")), list)
