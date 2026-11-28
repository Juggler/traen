"""The item store's schema at the head (migration ``9d27b4e0a6c1``), on the session's migrated database.

What the database itself refuses is tested with raw SQL, as any writer, past or future, would meet it:
the envelope's shapes, the tenant policy, an item with history that cannot be deleted. The counts views
are read here as the schema-owning test role, whose reads FORCE scopes as it scopes the read-only role's;
that the read-only role is refused the tables and answered by the views is
``test_privilege_login.py``'s. The week-roles view (``c5a19e7f3b20``) is read at the end, its allow-list held
equal to ``WeekRole``.
"""

from __future__ import annotations

import json
from typing import get_args

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.traen.pages.conftest import data_version
from traen.db import readonly_grants
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.schemas.plan_items import WeekRole

TABLES = ("plan_items", "plan_item_revisions")
WRITE = "w_0123456789abcdef"


#: UTC's day, as the counts view reads it (never the session's ``current_date``).
TODAY = "(now() AT TIME ZONE 'UTC')::date"


def _item(s, item_id: str = "i_0123456789ab", *, kind: str = "rule", status: str = "in_force",
          is_open: bool = True, due: int | None = None, week_key: str | None = None, revision: int = 1,
          content: dict | None = None) -> None:
    """One item; ``due`` is its due date in days from UTC's today, so the buckets follow the clock."""
    due_on = "NULL" if due is None else f"{TODAY} + ({due})"
    s.execute(text(
        "INSERT INTO plan_items (id, kind, status, is_open, due_on, week_key, revision, content) "
        f"VALUES (:id, :kind, :status, :is_open, {due_on}, :week_key, :revision, CAST(:content AS jsonb))"
    ), {"id": item_id, "kind": kind, "status": status, "is_open": is_open, "week_key": week_key,
        "revision": revision, "content": json.dumps(content or {"made_up": "item text"})})


def _revision(s, item_id: str = "i_0123456789ab", *, revision: int = 1, **row) -> None:
    values = {"author": "mcp", "write_id": WRITE, "reverts_write_id": None, **row}
    s.execute(text(
        "INSERT INTO plan_item_revisions (id, item_id, revision, content, author, reason, write_id, "
        "reverts_write_id) VALUES (gen_random_uuid(), :item_id, :revision, CAST(:content AS jsonb), :author, "
        "'made up', :write_id, :reverts_write_id)"
    ), {"item_id": item_id, "revision": revision, "content": json.dumps({"made_up": "item text"}), **values})


def test_both_tables_are_forced_with_the_tenant_policy_and_the_page_cache_trigger():
    with open_session() as s:
        for table in TABLES:
            enabled, forced = s.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :t"
            ), {"t": table}).one()
            assert (enabled, forced) == (True, True), table
            (policy,) = s.execute(text("SELECT qual FROM pg_policies WHERE tablename = :t"), {"t": table}).scalars()
            assert policy == "(athlete_id = (current_setting('app.athlete_id'::text))::uuid)"
            triggers = s.execute(text(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                "WHERE c.relname = :t AND NOT t.tgisinternal"
            ), {"t": table}).scalars().all()
            assert triggers == ["bump_athlete_data_version"], table


def test_a_write_to_either_table_bumps_the_athletes_data_version():
    athlete = provision_user("items-version@example.com")
    before = data_version(athlete)
    with use_athlete(athlete), open_session() as s:
        _item(s)
    assert data_version(athlete) == before + 1  # the item's own trigger
    with use_athlete(athlete), open_session() as s:
        _revision(s)  # alone in its transaction: only the revisions' trigger can bump this one
    assert data_version(athlete) == before + 2


def test_another_athlete_reads_no_row_of_either_table():
    alice, bob = provision_user("items-a@example.com"), provision_user("items-b@example.com")
    with use_athlete(alice), open_session() as s:
        _item(s)
        _revision(s)
    with use_athlete(alice), open_session() as s:
        assert [s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [1, 1]
    with use_athlete(bob), open_session() as s:
        assert [s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [0, 0]
        assert s.execute(text("UPDATE plan_items SET status = 'lifted'")).rowcount == 0
        _item(s)  # the same id is bob's own item: the key carries the athlete


def test_a_revision_naming_another_athletes_item_is_refused():
    """A foreign-key check bypasses row-level security: the key carries the athlete, so a revision naming
    an item id that exists only for another athlete finds no item of its own athlete."""
    alice, bob = provision_user("items-fa@example.com"), provision_user("items-fb@example.com")
    with use_athlete(alice), open_session() as s:
        _item(s)
    with pytest.raises(IntegrityError, match="fk_plan_item_rev_item"):
        with use_athlete(bob), open_session() as s:
            _revision(s)


def test_an_item_with_history_cannot_be_deleted_but_its_athlete_can():
    athlete = provision_user("items-delete@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s)
        _revision(s)
        _item(s, "i_nohistory001")
    with pytest.raises(IntegrityError, match="fk_plan_item_rev_item"):
        with use_athlete(athlete), open_session() as s:
            s.execute(text("DELETE FROM plan_items WHERE id = 'i_0123456789ab'"))
    with use_athlete(athlete), open_session() as s:
        assert s.execute(text("DELETE FROM plan_items WHERE id = 'i_nohistory001'")).rowcount == 1
        assert s.execute(text("SELECT count(*) FROM plan_item_revisions")).scalar_one() == 1
    with open_session() as s:  # the schema-owning role, as the suite's reset: both tables cascade
        s.execute(text("DELETE FROM athletes WHERE id = :a"), {"a": athlete})
    with use_athlete(athlete), open_session() as s:
        assert [s.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [0, 0]


@pytest.mark.parametrize(("row", "constraint"), [
    ({"item_id": "s_0123456789ab"}, "ck_plan_item_id"),  # a session id
    ({"item_id": "w_0123456789ab"}, "ck_plan_item_id"),  # a write id's prefix
    ({"item_id": "i_0123456789abcdef"}, "ck_plan_item_id"),  # 16 characters, a write id's length
    ({"item_id": "i_0123456789a"}, "ck_plan_item_id"),  # 11
    ({"item_id": "i_0123456789AB"}, "ck_plan_item_id"),  # uppercase
    ({"kind": "Rule"}, "ck_plan_item_kind"),
    ({"kind": "r"}, "ck_plan_item_kind"),
    ({"kind": "a" * 25}, "ck_plan_item_kind"),
    ({"kind": "rule 2"}, "ck_plan_item_kind"),
    ({"status": "in force"}, "ck_plan_item_status"),
    ({"status": "lifted!"}, "ck_plan_item_status"),
    ({"week_key": "2026-W1"}, "ck_plan_item_week_key"),
    ({"week_key": "2026W48"}, "ck_plan_item_week_key"),
    ({"week_key": "2026-48"}, "ck_plan_item_week_key"),
    ({"revision": 0}, "ck_plan_item_revision"),
])
def test_a_malformed_item_is_refused(row, constraint):
    values = {"item_id": "i_0123456789ab", "kind": "rule", "status": "in_force", "week_key": None, "revision": 1,
              **row}
    with pytest.raises(IntegrityError, match=constraint):
        with use_athlete(provision_user("items-shape@example.com")), open_session() as s:
            _item(s, values["item_id"], kind=values["kind"], status=values["status"], week_key=values["week_key"],
                  revision=values["revision"])


@pytest.mark.parametrize(("row", "constraint"), [
    ({"author": "Claude"}, "ck_plan_item_rev_author"),
    ({"author": "the athlete's claude"}, "ck_plan_item_rev_author"),
    ({"write_id": "w_0123456789ABCDEF"}, "ck_plan_item_rev_write_id"),
    ({"write_id": "w_0123456789abcde"}, "ck_plan_item_rev_write_id"),
    ({"write_id": "i_0123456789abcdef"}, "ck_plan_item_rev_write_id"),
    ({"reverts_write_id": "w_nope"}, "ck_plan_item_rev_reverts_write_id"),
    ({"revision": 0}, "ck_plan_item_rev_revision"),
])
def test_a_malformed_revision_is_refused(row, constraint):
    athlete = provision_user("items-rev-shape@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s)
    with pytest.raises(IntegrityError, match=constraint):
        with use_athlete(athlete), open_session() as s:
            _revision(s, **row)


def test_a_well_formed_item_and_revision_are_stored_and_a_week_is_held_once():
    athlete = provision_user("items-ok@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s, "i_week00000048", kind="week", status="planned", week_key="2026-W48")
        _item(s, "i_rule00000001")  # no week key
        _item(s, "i_rule00000002")  # no week key either: the uniqueness is partial
        _revision(s, "i_week00000048", reverts_write_id="w_fedcba9876543210")
        _revision(s, "i_week00000048", revision=2)
    with pytest.raises(IntegrityError, match="uq_plan_item_week"):
        with use_athlete(athlete), open_session() as s:
            _item(s, "i_week00000049", kind="week", status="planned", week_key="2026-W48")
    with pytest.raises(IntegrityError, match="uq_plan_item_rev_revision"):
        with use_athlete(athlete), open_session() as s:
            _revision(s, "i_week00000048", revision=2)


# ── the counts views ─────────────────────────────────────────────────────────


def _counts(athlete, *, zone: str | None = None) -> list[tuple]:
    """``plan_item_counts`` for one athlete, read in the session TimeZone ``zone`` when given."""
    with use_athlete(athlete), open_session() as s:
        if zone:
            s.execute(text(f"SET LOCAL TIME ZONE '{zone}'"))
        return sorted(s.execute(text("SELECT * FROM plan_item_counts")).all(), key=lambda r: (r[0], str(r[1:3])))


def test_the_views_are_barriers_with_their_pinned_columns_and_definitions_and_no_athlete():
    with open_session() as s:
        cur = s.connection().connection.driver_connection.cursor()
        for view, pinned in readonly_grants.COUNT_VIEWS.items():
            options = s.execute(text("SELECT reloptions FROM pg_class WHERE relname = :v AND relkind = 'v'"),
                                {"v": view}).scalar_one()
            assert tuple(sorted(options)) == readonly_grants.COUNT_VIEW_OPTIONS, view
            columns = s.execute(text(
                "SELECT column_name FROM information_schema.columns WHERE table_name = :v ORDER BY ordinal_position"
            ), {"v": view}).scalars().all()
            assert tuple(columns) == pinned, view
            assert "status" not in columns and "athlete_id" not in columns
            # The migration's view is the pinned one; a changed view prints the digest to pin.
            digest = readonly_grants.view_definition_digest(cur, view)
            assert digest == readonly_grants.COUNT_VIEW_DEFINITIONS[view], f"{view}: pin {digest}"


def test_the_health_bearing_and_unknown_kinds_fold_into_other_with_their_state_blank():
    athlete = provision_user("items-fold@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s, "i_episode00001", kind="episode", status="open", due=-30)
        _item(s, "i_fact00000001", kind="fact", status="current", is_open=False)
        _item(s, "i_review000001", kind="review", status="done", due=3)
        _item(s, "i_unknown00001", kind="not_yet_a_kind", status="whatever", due=-1)
        _item(s, "i_ask000000001", kind="ask", status="waiting")
        for item_id in ("i_episode00001", "i_fact00000001", "i_review000001"):
            _revision(s, item_id)
    rows = _counts(athlete)
    assert len(rows) == 1
    kind_group, is_open, overdue, items, size = rows[0]
    assert (kind_group, is_open, overdue, items) == ("other", None, None, 5)
    one = len(json.dumps({"made_up": "item text"}))  # jsonb prints this object exactly as json.dumps does
    assert size == 5 * one
    with use_athlete(athlete), open_session() as s:
        assert s.execute(text("SELECT * FROM plan_item_revision_counts")).all() == [("other", 3, 3 * one)]


def test_the_named_kinds_show_their_open_state_and_an_overdue_bucket_but_no_status():
    athlete = provision_user("items-named@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s, "i_rule00000001", kind="rule", status="in_force", due=7)
        _item(s, "i_rule00000002", kind="rule", status="lifted", due=0)  # another status: the same row
        _item(s, "i_gate00000001", kind="gate", status="open", due=-1)
        _item(s, "i_gate00000002", kind="gate", status="open", due=-14)
        _item(s, "i_hypo00000001", kind="hypothesis", status="open", due=-15)
        _item(s, "i_note00000001", kind="note", status="closed", is_open=False, due=-60)
        _item(s, "i_week00000048", kind="week", status="planned", week_key="2026-W48")
        _item(s, "i_episode00001", kind="episode", status="open", due=-60)
    shown = [row[:4] for row in _counts(athlete)]
    assert shown == [
        ("gate", True, "0_to_2", 2),
        ("hypothesis", True, "over_2", 1),
        ("note", False, "not_due", 1),
        ("other", None, None, 1),
        ("rule", True, "not_due", 2),
        ("week", True, "not_due", 1),
    ]


def test_the_overdue_bucket_counts_utcs_day_whatever_the_readers_time_zone():
    """A reader that set its session TimeZone could move ``current_date`` a day either way and read an
    item's exact due date off a bucket edge; the view counts UTC's day. At any hour at least one of the
    two zones below is on another date than UTC, and each item sits on an edge one way or the other."""
    athlete = provision_user("items-zone@example.com")
    with use_athlete(athlete), open_session() as s:
        _item(s, "i_rule00000001", kind="rule", due=0)  # not_due; a day later 0_to_2
        _item(s, "i_gate00000001", kind="gate", due=-1)  # 0_to_2; a day earlier not_due
        _item(s, "i_hypo00000001", kind="hypothesis", due=-14)  # 0_to_2; a day later over_2
        _item(s, "i_goal00000001", kind="goal", due=-15)  # over_2; a day earlier 0_to_2
    in_utc = _counts(athlete, zone="UTC")
    assert [row[:3] for row in in_utc] == [
        ("gate", True, "0_to_2"), ("goal", True, "over_2"), ("hypothesis", True, "0_to_2"),
        ("rule", True, "not_due"),
    ]
    for zone in ("Pacific/Kiritimati", "Etc/GMT+12"):  # UTC+14 and UTC-12
        assert _counts(athlete, zone=zone) == in_utc, zone


def test_the_views_count_one_athlete_at_a_time():
    alice, bob = provision_user("items-va@example.com"), provision_user("items-vb@example.com")
    with use_athlete(alice), open_session() as s:
        _item(s)
    with use_athlete(bob), open_session() as s:
        _item(s, "i_bob000000001")
        _item(s, "i_bob000000002")
        _revision(s, "i_bob000000001")
    assert sum(row[3] for row in _counts(alice)) == 1
    assert sum(row[3] for row in _counts(bob)) == 2
    with use_athlete(alice), open_session() as s:
        assert s.execute(text("SELECT count(*) FROM plan_item_revision_counts")).scalar_one() == 0


def test_the_trigger_function_is_no_longer_executable_by_public():
    with open_session() as s:
        acl = s.execute(text(
            "SELECT proacl::text FROM pg_proc WHERE proname = 'bump_athlete_data_version' "
            "AND pronamespace = 'public'::regnamespace"
        )).scalar_one()
        assert acl is not None  # NULL is the default ACL, which lets PUBLIC execute
        public = s.execute(text(
            "SELECT count(*) FROM pg_proc p, aclexplode(p.proacl) a WHERE p.proname = 'bump_athlete_data_version' "
            "AND p.pronamespace = 'public'::regnamespace AND a.grantee = 0"
        )).scalar_one()
        assert public == 0


# ── the week-roles view (migration ``c5a19e7f3b20``) ─────────────────────────


def _week_roles(athlete) -> list[tuple]:
    with use_athlete(athlete), open_session() as s:
        return sorted(s.execute(text("SELECT week_key, role FROM plan_week_roles")).all())


def _week(s, week: int, role, *, status: str = "set") -> None:
    _item(s, f"i_week0000{week:04d}", kind="week", status=status, week_key=f"2026-W{week:02d}",
          content={"role": role, "intent": "made-up intent"})


def test_the_week_roles_view_shows_each_set_weeks_role_for_the_athlete_in_scope_only():
    alice, bob = provision_user("items-wa@example.com"), provision_user("items-wb@example.com")
    with use_athlete(alice), open_session() as s:
        _week(s, 47, "step")
        _week(s, 48, "unload")
    with use_athlete(bob), open_session() as s:
        _week(s, 47, "taper")
    assert _week_roles(alice) == [("2026-W47", "step"), ("2026-W48", "unload")]
    assert _week_roles(bob) == [("2026-W47", "taper")]


def test_a_withdrawn_week_and_any_other_kind_are_absent_from_the_week_roles_view():
    athlete = provision_user("items-wx@example.com")
    with use_athlete(athlete), open_session() as s:
        _week(s, 48, "hold")
        _week(s, 49, "step", status="withdrawn")
        # A goal's `role` is prose, and a phase is `set` too: neither is a week, so neither shows.
        _item(s, "i_goal00000001", kind="goal", status="set", content={"role": "made-up goal role text"})
        _item(s, "i_phase0000001", kind="phase", status="set", week_key="2026-W50", content={"role": "step"})
        _item(s, "i_rule00000001", kind="rule", status="in_force", content={"role": "off"})
    assert _week_roles(athlete) == [("2026-W48", "hold")]


def test_a_week_role_outside_the_allow_list_reads_null_never_its_text():
    """The database checks nothing inside ``content``: a role the format would refuse (a bug, a hand
    write) must not reach the read-only role, so the view folds it to NULL, a role that is not a text too."""
    athlete = provision_user("items-wr@example.com")
    with use_athlete(athlete), open_session() as s:
        _week(s, 47, "made-up free text under role")
        _week(s, 48, "Step")  # not the literal: the list is exact
        _week(s, 49, {"made_up": "nested text"})
        _item(s, "i_week00000050", kind="week", status="set", week_key="2026-W50", content={"intent": "no role"})
    assert _week_roles(athlete) == [("2026-W47", None), ("2026-W48", None), ("2026-W49", None),
                                    ("2026-W50", None)]


def test_every_week_role_the_format_allows_reads_through_the_view():
    """The view's allow-list and ``WeekRole`` are one list: a role added to the format without a stacked
    migration would read NULL to the operator, and this fails first."""
    roles = get_args(WeekRole)
    athlete = provision_user("items-wl@example.com")
    with use_athlete(athlete), open_session() as s:
        for n, role in enumerate(roles, start=40):
            _week(s, n, role)
    assert [role for _week_key, role in _week_roles(athlete)] == list(roles)
