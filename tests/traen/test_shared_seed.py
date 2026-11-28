"""``shared_seed`` (tests/traen/conftest.py): a seed is reused only while the database holds exactly its rows.

The browser tests seed the gallery athlete once for every test that only reads it. That is safe only
if the seed is redone whenever anything else may be in the database: a write this process makes, a
write the app server logs (``db_write_log``), or a different seed.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from traen.db.identity import User
from traen.db.session import open_session
from traen.db.tenancy import provision_user

seeds: list[str] = []


def _seed_user(subject: str) -> None:
    seeds.append(subject)
    provision_user(subject)


def _subjects() -> list[str]:
    with open_session() as s:
        return sorted(s.execute(select(User.subject)).scalars())


def test_a_seed_is_reused_until_a_logged_write_or_another_seed(shared_seed, db_write_log):
    seeds.clear()
    shared_seed(_seed_user, "test|a")
    shared_seed(_seed_user, "test|a")
    assert seeds == ["test|a"]

    with db_write_log.open("ab") as log:  # the app server changed a row
        log.write(b".")
    shared_seed(_seed_user, "test|a")
    assert seeds == ["test|a", "test|a"]
    assert _subjects() == ["test|a"]

    shared_seed(_seed_user, "test|b")
    assert seeds == ["test|a", "test|a", "test|b"]
    assert _subjects() == ["test|b"]  # reset first: the other seed's rows are gone


def test_a_seed_after_the_tests_own_write_is_refused(shared_seed):
    provision_user("test|written")
    with pytest.raises(pytest.fail.Exception, match="before the test's own writes"):
        shared_seed(_seed_user, "test|a")
