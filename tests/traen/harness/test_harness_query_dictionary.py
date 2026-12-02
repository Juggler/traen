"""The ``query-dictionary`` guard: the query tool's data dictionary describes exactly the snapshot.

Green on the real ``schema.DDL`` and ``dictionary.TABLES``; red on a planted column on either
side, a type or kind that differs, a column order that differs, a column named against its unit,
and a ``measured_by`` outside the closed list.
"""

from __future__ import annotations

from scripts.harness import served_text
from traen.analytics.training_query import dictionary, schema
from traen.analytics.training_query.dictionary import DEVICE, Column, Table


def _with(name: str, change) -> tuple[Table, ...]:
    """The dictionary with table ``name`` changed by ``change``."""
    return tuple(change(t) if t.name == name else t for t in dictionary.TABLES)


def _fails(result, *phrases: str) -> None:
    assert not result.ok
    for phrase in phrases:
        assert phrase in result.detail, result.detail


def test_the_dictionary_describes_the_snapshot_exactly():
    result = served_text.check_query_dictionary()
    assert result.ok, result.detail
    assert f"{len(dictionary.TABLES)} tables and views" in result.detail


def test_a_column_built_but_not_described_fails():
    ddl = schema.DDL.replace("is_future INTEGER\n", "is_future INTEGER, holiday TEXT\n", 1)
    assert ddl != schema.DDL
    _fails(served_text.check_query_dictionary(ddl=ddl), "days's columns differ", "not described: ['holiday']")


def test_a_column_described_but_not_built_fails():
    extra = Column("ghost_min", "REAL", "min", "Not in the snapshot.", DEVICE)
    tables = _with("days", lambda t: t._replace(columns=(*t.columns, extra)))
    _fails(served_text.check_query_dictionary(tables=tables), "not built: ['ghost_min']")


def test_a_table_or_view_on_one_side_only_fails():
    tables = tuple(t for t in dictionary.TABLES if t.name != "weekly_by_sport")
    _fails(served_text.check_query_dictionary(tables=tables), "view weekly_by_sport is not in the dictionary")
    ghost = Table("ghosts", "table", "One row per ghost.", "id", "none", ())
    _fails(served_text.check_query_dictionary(tables=(*dictionary.TABLES, ghost)),
           "table ghosts is not in the snapshot")


def test_a_type_a_kind_or_an_order_that_differs_fails():
    retyped = _with("days", lambda t: t._replace(columns=(t.columns[0]._replace(type="INTEGER"), *t.columns[1:])))
    _fails(served_text.check_query_dictionary(tables=retyped), "days.date is TEXT in the snapshot, INTEGER")
    rekinded = _with("weekly_by_sport", lambda t: t._replace(kind="table"))
    _fails(served_text.check_query_dictionary(tables=rekinded), "weekly_by_sport is a view in the snapshot")
    reordered = _with("days", lambda t: t._replace(columns=(t.columns[1], t.columns[0], *t.columns[2:])))
    _fails(served_text.check_query_dictionary(tables=reordered), "days's columns differ")


def test_a_column_named_against_its_unit_or_measured_by_no_one_fails():
    def misnamed(t):
        return t._replace(columns=tuple(c._replace(unit="km") if c.name == "duration_min" else c for c in t.columns))

    _fails(served_text.check_query_dictionary(tables=_with("activities", misnamed)),
           "activities.duration_min is in km but does not end in _km")

    def unsourced(t):
        return t._replace(columns=(t.columns[0]._replace(measured_by="a guess"), *t.columns[1:]))

    _fails(served_text.check_query_dictionary(tables=_with("days", unsourced)), "measured by 'a guess'")


def test_a_ddl_sqlite_cannot_run_fails_without_raising():
    _fails(served_text.check_query_dictionary(ddl="CREATE TABLE ("), "does not run")
