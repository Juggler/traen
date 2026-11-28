"""The data version's trigger, read off the live database (migration ``e3b7c5a9d2f4``).

A table a page reads that does not bump the version would serve a stale page; a table that bumps
without being read would only cost hits. So every table with ``athlete_id`` in the database
carries the trigger exactly when it is not in ``UNREAD_TABLES``: a new table fails here until its
migration adds the trigger, or it is shown unread. The rest pins how the bump behaves: once per
transaction and athlete, at commit, announced on ``DATA_VERSION_CHANNEL``, whoever writes.
"""

from __future__ import annotations

import json

import psycopg
from sqlalchemy import text
from sqlalchemy.engine import make_url

from tests.traen.pages.conftest import data_version
from traen.config import get_settings
from traen.db.context import use_athlete
from traen.db.session import get_engine, open_session
from traen.db.tenancy import provision_user
from traen.pages.cache import DATA_VERSION_CHANNEL, UNREAD_TABLES, page_tables

TRIGGER = "bump_athlete_data_version"


def _triggered() -> dict[str, str]:
    """Each table carrying the bump trigger, with the trigger's definition."""
    with open_session() as s:
        return dict(s.execute(text(
            "SELECT c.relname, pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
            "WHERE t.tgname = :name AND NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace"
        ), {"name": TRIGGER}).all())


def _athlete_tables() -> set[str]:
    with open_session() as s:
        return set(s.execute(text(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND column_name = 'athlete_id'"
        )).scalars())


def test_every_athlete_table_is_triggered_or_listed_as_unread():
    definitions = _triggered()
    triggered = set(definitions) - {"athletes"}
    athlete_tables = _athlete_tables()
    untriggered = athlete_tables - triggered - set(UNREAD_TABLES)
    assert not untriggered, (
        f"{sorted(untriggered)}: a table with athlete_id carries the {TRIGGER} trigger (added by its "
        "migration) unless it is in traen.pages.cache.UNREAD_TABLES, because no page reads it")
    assert not triggered & set(UNREAD_TABLES), "an unread table bumps the version: the cache would never hit"
    assert set(UNREAD_TABLES) <= athlete_tables, "a listed table that does not exist"
    # The ORM's list is the database's: the harness reads the ORM's.
    assert page_tables() == triggered
    for table in triggered:
        definition = definitions[table]
        assert "AFTER INSERT OR DELETE OR UPDATE" in definition, definition
        assert "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW" in definition, definition


def test_the_registry_bumps_on_the_zone_and_the_sex_only():
    definition = _triggered()["athletes"]
    assert "AFTER UPDATE OF timezone, sex ON public.athletes" in definition
    assert "DEFERRABLE INITIALLY DEFERRED" in definition
    athlete = provision_user("registry-version@example.com")
    before = data_version(athlete)
    with open_session() as s:
        s.execute(text("UPDATE athletes SET name = 'renamed' WHERE id = :id"), {"id": athlete})
    assert data_version(athlete) == before
    with open_session() as s:
        s.execute(text("UPDATE athletes SET timezone = 'Europe/Oslo' WHERE id = :id"), {"id": athlete})
    assert data_version(athlete) == before + 1
    with open_session() as s:
        s.execute(text("UPDATE athletes SET sex = 'female' WHERE id = :id"), {"id": athlete})
    assert data_version(athlete) == before + 2


def test_the_bump_runs_as_the_version_tables_owner_whoever_writes():
    """Why no writer needs a grant on ``athlete_data_versions``: the trigger's function is SECURITY
    DEFINER and owned by the role that owns the table (the migrating role, ``traen_owner`` in
    production), so the version is written with the owner's rights whatever role wrote the row.
    Its search path is pinned, as a definer's must be."""
    with open_session() as s:
        definer, same_owner, config = s.execute(text(
            "SELECT p.prosecdef, p.proowner = c.relowner, p.proconfig FROM pg_proc p, pg_class c "
            "WHERE p.proname = :name AND c.relname = 'athlete_data_versions'"
        ), {"name": TRIGGER}).one()
    assert definer and same_owner
    assert config == ["search_path=pg_catalog, public, pg_temp"]


def test_the_runtime_role_writes_and_the_version_moves_once_per_transaction():
    """Through the app's own engine (the runtime role): several rows of several page tables in one
    transaction are one bump; a rolled-back write is none; two athletes in one transaction are one
    each."""
    alice, bob = provision_user("once-a@example.com"), provision_user("once-b@example.com")
    a0, b0 = data_version(alice), data_version(bob)
    with use_athlete(alice), open_session() as s:
        for n in range(3):
            s.execute(text("INSERT INTO plan_weeks (iso_week, revision) VALUES (:w, 1)"), {"w": f"2026-W0{n + 1}"})
        s.execute(text("UPDATE plan_macro SET notes = 'x'"))
        s.execute(text("UPDATE coach_meta SET change_seq = change_seq + 1"))
    assert data_version(alice) == a0 + 1
    with use_athlete(alice), open_session() as s:
        s.execute(text("UPDATE plan_weeks SET notes = 'rolled back'"))
        s.rollback()
    assert data_version(alice) == a0 + 1
    with get_engine().begin() as conn:  # an operator's unscoped transaction, both athletes' rows
        conn.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(alice)})
        conn.execute(text("UPDATE plan_weeks SET notes = 'a'"))
        conn.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(bob)})
        conn.execute(text("INSERT INTO plan_weeks (iso_week, revision) VALUES ('2026-W09', 1)"))
        conn.execute(text("UPDATE plan_weeks SET notes = 'b'"))
    assert (data_version(alice), data_version(bob)) == (a0 + 2, b0 + 1)


def test_the_bump_is_announced_at_commit():
    athlete = provision_user("notify-version@example.com")
    url = make_url(get_settings().database_url).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False), autocommit=True) as listener:
        listener.execute(f"LISTEN {DATA_VERSION_CHANNEL}")
        with use_athlete(athlete), open_session() as s:
            s.execute(text("INSERT INTO plan_weeks (iso_week, revision) VALUES ('2026-W11', 1)"))
            s.flush()
            assert list(listener.notifies(timeout=0.2, stop_after=1)) == []  # not before the commit
        (note,) = list(listener.notifies(timeout=5, stop_after=1))
    assert note.channel == DATA_VERSION_CHANNEL
    assert json.loads(note.payload) == {"athlete_id": str(athlete), "version": data_version(athlete)}


def test_deleting_an_athlete_cascades_without_a_version_to_bump():
    """The rows an athlete's delete cascades to fire the trigger at commit, for an athlete who is
    gone by then: nothing to bump, and the delete commits (the test suite's own reset is one)."""
    athlete = provision_user("deleted-version@example.com")
    with use_athlete(athlete), open_session() as s:
        s.execute(text("INSERT INTO plan_weeks (iso_week, revision) VALUES ('2026-W10', 1)"))
    assert data_version(athlete) > 0
    with open_session() as s:
        s.execute(text("DELETE FROM athletes WHERE id = :id"), {"id": athlete})
    with open_session() as s:
        assert s.execute(text("SELECT count(*) FROM athlete_data_versions WHERE athlete_id = :id"),
                         {"id": athlete}).scalar_one() == 0
