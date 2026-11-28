"""The speed benchmark writes only to a local database named for it, as the sessions see it.

`bench_athlete.py` seeds and `tool_bench.py --write` rewrites a plan item, so both refuse a
database that is not a local one whose name holds ``bench``. The guard reads the settings every
session is opened with: it once read the environment alone, so with only DATABASE_URL exported a
`.env` naming another database for APP_DATABASE_URL took every write. And `--write` runs only on
a `_write` copy, so the seeded database every `--compare` reads stays as it was seeded.
"""

from __future__ import annotations

import pytest

from scripts.perf.bench_athlete import require_local_bench_database
from traen.config import TraenSettings

BENCH = "postgresql+psycopg://traen:traen@localhost:5432/traen_bench"


@pytest.fixture
def bench_env(monkeypatch, tmp_path):
    """DATABASE_URL on the bench, APP_DATABASE_URL unset, and a working directory with no `.env`."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", BENCH)
    monkeypatch.delenv("APP_DATABASE_URL", raising=False)
    return tmp_path


def test_a_local_bench_database_is_allowed(bench_env, monkeypatch):
    assert require_local_bench_database() == "traen_bench"
    monkeypatch.setenv("APP_DATABASE_URL", BENCH.replace("traen:traen", "traen_app:x"))
    assert require_local_bench_database() == "traen_bench"


def test_a_dotenv_that_names_another_database_is_refused(bench_env, monkeypatch):
    monkeypatch.setitem(TraenSettings.model_config, "env_file", ".env")  # the suite ignores .env (conftest)
    (bench_env / ".env").write_text(
        "APP_DATABASE_URL=postgresql+psycopg://traen:traen@db.example.invalid:5432/traen\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="local database whose name holds 'bench'"):
        require_local_bench_database()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://traen:traen@localhost:5432/traen",
        "postgresql+psycopg://traen:traen@db.example.invalid:5432/traen_bench",
    ],
)
def test_a_database_that_is_not_the_local_bench_is_refused(bench_env, monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(SystemExit, match="local database"):
        require_local_bench_database()


def test_an_app_url_on_another_database_is_refused(bench_env, monkeypatch):
    monkeypatch.setenv("APP_DATABASE_URL", BENCH.replace("traen_bench", "traen"))
    with pytest.raises(SystemExit, match="local database"):
        require_local_bench_database()


def test_a_write_runs_only_on_a_copy(bench_env, monkeypatch):
    with pytest.raises(SystemExit, match="createdb -T traen_bench traen_bench_write"):
        require_local_bench_database(throwaway=True)
    monkeypatch.setenv("DATABASE_URL", BENCH + "_write")
    assert require_local_bench_database(throwaway=True) == "traen_bench_write"
