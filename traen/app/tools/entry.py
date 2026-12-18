"""How every tool enters its work: the athlete's scope, then a read's request memo, then the session.

The order is fixed here, once. The scope comes first: it resolves the caller's subject to its athlete,
fail-closed (``traen.db.tenancy.athlete_context``), and a session stamps the database's athlete when its
transaction begins (``traen.db.context.use_athlete``), so a session opened before the scope would not
run as this athlete. The memo comes inside the scope, so it is this call's and this athlete's (its keys
need no tenant half, ``traen.memo.tenant_key``), and the session last. ``confined-names`` keeps the
primitives (the scope, the memo, the bounds, a session) out of every other module of ``traen.app.tools``.

**Which memo a tool takes** (``memo``); each answers the same, only the speed differs
(``tests/traen/app/test_reads_under_one_memo.py``):

- ``None``, no memo: every write, since a memo across a write can answer a read after it with what it
  cached before it (``traen.memo.memo_suspended``); ``put_plan_items`` alone enters one around its core
  write (:func:`request_memo`; its comment says why). And a read that makes each of its reads once, where
  a memo would hold what nothing asks again: on the screen gallery's athlete a memo saves none of these
  reads a statement.
- ``"bounded"``: a read of a few days, a week or one or two sessions that repeats reads (the threshold
  pipeline's passes, the plan weeks, the week summaries), each window then read once by targeted SQL
  (``traen.memo.bounded_reads``). On years of history a whole-table read costs such a read more than
  every windowed read it repeats (``scripts/perf/tool_bench.py``'s athlete, WORKLOG D179).
- ``"whole"``: a read across the history (``training_load``, ``session_context``, ``session_history``),
  for which one whole-table read, sliced, costs less than its many windows.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import TYPE_CHECKING, Literal

from traen.db.session import open_session
from traen.db.tenancy import athlete_context
from traen.memo import analytics_memo, bounded_reads

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

#: How a read's request memo makes its reads (the module docstring says which tool takes which).
Memo = Literal["bounded", "whole"]


@contextmanager
def tool_entry(memo: Memo | None = None) -> Iterator[Session]:
    """The whole entry: :func:`athlete_scope`, ``memo``'s :func:`request_memo`, then a session."""
    with athlete_scope(), scoped_session(memo) as session:
        yield session


@contextmanager
def athlete_scope() -> Iterator[UUID]:
    """The scope alone, yielding the athlete's id: for a tool whose core opens its own sessions on the
    engine (the plan's reads and writes), or one that opens a session inside it (:func:`scoped_session`)."""
    with athlete_context() as athlete_id:
        yield athlete_id


@contextmanager
def scoped_session(memo: Memo | None = None) -> Iterator[Session]:
    """``memo``'s :func:`request_memo`, then a session, inside a scope :func:`athlete_scope` entered."""
    with request_memo(memo), open_session() as session:
        yield session


@contextmanager
def request_memo(memo: Memo | None) -> Iterator[None]:
    """``memo``'s request memo alone, inside a scope :func:`athlete_scope` entered; None enters none."""
    if memo is None:
        yield
        return
    with analytics_memo(), bounded_reads() if memo == "bounded" else nullcontext():
        yield
