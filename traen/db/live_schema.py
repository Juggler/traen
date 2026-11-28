"""Read at the live schema: a census on branch code against a database that lacks the
branch's migrations (session stimulus, the census tools against production's schema).

The design session runs each census on production, read-only, with the branch's code,
BEFORE the merge. Production then sits at ``main``'s Alembic head, without the program's
unmerged migrations, while the branch's ORM already maps what those migrations add (W3b's
``activity_results.hr_load_score``, W3f's ``hr_load_model``; W2c's ``plan_revisions``
column; any new table a later unit adds). An ORM select of such a model fails with
``UndefinedColumn`` — even one deep in the threshold pipeline that a census reaches through
``build_threshold_dict``.

``at_live_schema(engine)`` is the one piece every census tool wraps its work in:

- it compares ``Base.metadata`` with the live schema (one catalogue read) and records the
  gap: the mapped tables the database lacks, and per existing table the mapped columns it
  lacks;
- while the context is open, every ORM SELECT on any ``Session`` in the process leaves a
  missing column out (``defer``), and each loaded object reads it as ``None`` — "not
  derived yet", which is production's truth until the migration runs; the census's
  in-memory "after" side still carries whatever the branch computes;
- an ORM SELECT that names a missing table is never sent: it reads as empty (no rows,
  ``session.get`` returns ``None``, a relationship to it loads nothing);
- on exit every listener is removed. With no gap (the database is at the branch's head)
  it installs nothing, so the tools behave exactly as before.

It is confined to the census tools' own entry points (the ``census-live-schema-confined``
harness check): the app and every writer never import it, so nothing they do
changes. What it does not cover, by design: Core statements outside a ``Session``, a gap
column named explicitly in a statement (``select(Model.missing)`` or a WHERE on it), and
a joined eager load of a model with a gap. Each of those still fails loudly with
``UndefinedColumn``/``UndefinedTable`` rather than reading anything wrong; read the
attribute through the entity instead.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, MetaData, event
from sqlalchemy.engine.result import IteratorResult, SimpleResultMetaData
from sqlalchemy.orm import Mapper, ORMExecuteState, Session, defer
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql import Select
from sqlalchemy.sql.util import find_tables


class LiveSchemaGap(BaseModel):
    """What the ORM maps that the live database lacks."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    #: Mapped tables the database does not have.
    missing_tables: frozenset[str] = frozenset()
    #: Per table the database has, the mapped columns it lacks.
    missing_columns: dict[str, frozenset[str]] = {}

    @property
    def empty(self) -> bool:
        return not self.missing_tables and not self.missing_columns

    def describe(self) -> str:
        """One line for the census's stderr: what reads as None or empty."""
        if self.empty:
            return "live schema: matches the models; nothing is left out"
        parts = [f"{t}.{c}" for t, cols in sorted(self.missing_columns.items()) for c in sorted(cols)]
        out = "live schema: "
        if parts:
            out += f"columns read as None (not derived yet): {', '.join(parts)}"
        if self.missing_tables:
            out += ("; " if parts else "") + f"tables read as empty: {', '.join(sorted(self.missing_tables))}"
        return out


def _models(base: type | None) -> type:
    """The declarative base whose models are compared: traen's own, every model registered."""
    if base is not None:
        return base
    from traen.db.base import Base
    from traen.db.session import register_models

    register_models()
    return Base


def live_schema_gap(engine: Engine, base: type | None = None) -> LiveSchemaGap:
    """Compare the models of ``base`` (default: traen's ``Base``, every model registered)
    with the live database behind ``engine``. Reads only the catalogue, so it works on a
    read-only connection."""
    metadata: MetaData = _models(base).metadata
    with engine.connect() as conn:
        live = sa.inspect(conn).get_multi_columns()
    live_columns = {(schema, table): {c["name"] for c in cols} for (schema, table), cols in live.items()}
    missing_tables: set[str] = set()
    missing_columns: dict[str, frozenset[str]] = {}
    for table in metadata.tables.values():
        have = live_columns.get((table.schema, table.name))
        if have is None:
            missing_tables.add(table.name)
            continue
        lacking = frozenset(c.name for c in table.columns if c.name not in have)
        if lacking:
            missing_columns[table.name] = lacking
    return LiveSchemaGap(missing_tables=frozenset(missing_tables), missing_columns=missing_columns)


def _gap_keys(mapper: Mapper, gap: LiveSchemaGap) -> tuple[str, ...]:
    """The mapper's attribute keys whose column the live table lacks."""
    keys = []
    for prop in mapper.column_attrs:
        for col in prop.columns:
            table = getattr(col, "table", None)
            if isinstance(col, sa.Column) and table is not None and col.name in gap.missing_columns.get(table.name, ()):
                keys.append(prop.key)
                break
    return tuple(keys)


def _names_a_missing_table(state: ORMExecuteState, gap: LiveSchemaGap) -> bool:
    if not gap.missing_tables:
        return False
    for mapper in state.all_mappers:
        if any(t.name in gap.missing_tables for t in mapper.tables):
            return True
    return any(
        getattr(t, "name", None) in gap.missing_tables
        for t in find_tables(state.statement, include_joins=True, include_aliases=True)
    )


def _empty_result(statement: Select) -> IteratorResult:
    keys = [d.get("name") or f"col{i}" for i, d in enumerate(statement.column_descriptions)]
    return IteratorResult(SimpleResultMetaData(keys), iter(()))


@contextmanager
def at_live_schema(engine: Engine, base: type | None = None) -> Iterator[LiveSchemaGap]:
    """Read at the live schema of ``engine``'s database while the context is open; see the
    module. Yields the gap (``describe()`` is the line a census prints to stderr).
    ``base`` is for tests, which map probe models on a declarative base of their own."""
    base = _models(base)
    gap = live_schema_gap(engine, base)
    if gap.empty:
        yield gap
        return

    keys_by_mapper: dict[Mapper, tuple[str, ...]] = {}

    def keys_of(mapper: Mapper) -> tuple[str, ...]:
        if mapper not in keys_by_mapper:
            keys_by_mapper[mapper] = _gap_keys(mapper, gap)
        return keys_by_mapper[mapper]

    def on_execute(state: ORMExecuteState):  # noqa: ANN202 (SQLAlchemy event signature)
        statement = state.statement
        if not state.is_select or not isinstance(statement, Select):
            return None
        if _names_a_missing_table(state, gap):
            return _empty_result(statement)
        options = []
        for desc in statement.column_descriptions:
            expr = desc.get("expr")
            insp = sa.inspect(expr, raiseerr=False) if expr is not None else None
            if not (getattr(insp, "is_mapper", False) or getattr(insp, "is_aliased_class", False)):
                continue  # a column or an expression, not a whole entity
            options.extend(defer(getattr(expr, key)) for key in keys_of(insp.mapper))
        if options:
            state.statement = statement.options(*options)
        return None

    def fill(target, *_args) -> None:  # noqa: ANN001 (SQLAlchemy event signature)
        state = sa.inspect(target)
        for key in keys_of(state.mapper):
            if key not in state.dict:
                set_committed_value(target, key, None)

    classes = [mapper.class_ for mapper in base.registry.mappers if keys_of(mapper)]

    event.listen(Session, "do_orm_execute", on_execute)
    for cls in classes:
        event.listen(cls, "load", fill)
        event.listen(cls, "refresh", fill)
    try:
        yield gap
    finally:
        event.remove(Session, "do_orm_execute", on_execute)
        for cls in classes:
            event.remove(cls, "load", fill)
            event.remove(cls, "refresh", fill)

