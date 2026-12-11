"""plan items: withdraw every open gate, and read a planner's rule as "not stated" (WORKLOG D259, D260)

Data only: no table, column or constraint changes. Two kinds of stored item leave the formats in
the same release (``traen.schemas.plan_items``):

- **The gate kind is retired** (D260, ``RETIRED_KINDS``). Every gate still ``open`` is withdrawn: its
  row's ``status`` and its content's ``status`` become ``withdrawn``, ``is_open`` false and ``due_on``
  NULL, and a new revision records it. Nothing else of the gate changes, and every earlier revision
  stays, so ``plan_history`` and ``plan_items`` (by id) still show what it said. A closed gate is
  left as it is: the readers pass the kind over.
- **A rule's ``set_by`` is the athlete, a clinician or "not stated"** (D259). A stored rule, in any
  status, whose ``set_by`` says ``planner`` would no longer parse and would drop out of every read; its
  ``set_by`` becomes ``not stated`` in a new revision, the one value that claims no setter (the
  athlete-notes skill: ask who set it before loosening). Its earlier revisions keep ``planner``.

Each new revision is by ``system`` (no athlete and no Claude wrote it, as a re-issued prediction's),
one write id per athlete, with a reason that says why; the brief's last changes and ``plan_history``
show it. Counts go to stderr and the migration logger; no content is printed.

Tenancy: both tables are under FORCED row-level security and CI runs migrations as a NOBYPASSRLS
role, so the migration walks ``athletes``, enters each tenant's scope with ``set_config`` and names
the athlete in every predicate (the shape of ``d65e554ba82c``). One transaction: a failure leaves
every row as it was.

**The deploy's window.** The deploy migrates before it rolls the container, so for a minute or so the old
code still serves ``/mcp``: a gate or a planner's rule written then stays as written. A gate needs nothing
(no reader shows the kind); such a rule would read as unreadable in the brief until rewritten, so the
production read-back after the deploy looks for that count.

**Downgrade** is a no-op: the withdrawn gates and the rules' "not stated" are valid content under the
earlier formats too, and the revisions are append-only history.

Revision ID: f3c8a5d17e42
Revises: e7a2c9d41f53
Create Date: 2026-12-11
"""

from __future__ import annotations

import logging
import secrets
import string
import sys

import sqlalchemy as sa

from alembic import op

revision: str = "f3c8a5d17e42"
down_revision: str | None = "e7a2c9d41f53"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

#: Who the revisions are by, and why (kept word for word with each revision; at most 2,000 characters).
AUTHOR = "system"
#: Read by the athlete's Claude (``plan_history``, the brief's last changes) and, a rule's, by the athlete on
#: the Plan screen's Changes: plain words, no field names or decision ids.
GATE_REASON = (
    "Gates are retired: this open gate is withdrawn and its text stays in its history. A step that waits on "
    "a check is now a line in the week's intent or the phase's method."
)
RULE_REASON = (
    "Rules are now set by the athlete or a clinician. This one was marked as set by the coach, so who set it "
    "now reads not stated."
)

_OPEN_GATES = sa.text(
    "SELECT id FROM plan_items WHERE athlete_id = :aid AND kind = 'gate' AND status = 'open' ORDER BY id"
)
_PLANNER_RULES = sa.text(
    "SELECT id FROM plan_items WHERE athlete_id = :aid AND kind = 'rule' AND content->>'set_by' = 'planner'"
    " ORDER BY id"
)
_WITHDRAW = sa.text(
    "UPDATE plan_items SET status = 'withdrawn', is_open = false, due_on = NULL,"
    " content = content || jsonb_build_object('status', 'withdrawn'),"
    " revision = revision + 1, updated_at = :now"
    " WHERE athlete_id = :aid AND id = :item_id"
)
_NOT_STATED = sa.text(
    "UPDATE plan_items SET content = content || jsonb_build_object('set_by', 'not stated'),"
    " revision = revision + 1, updated_at = :now"
    " WHERE athlete_id = :aid AND id = :item_id"
)
_RECORD = sa.text(
    "INSERT INTO plan_item_revisions (id, athlete_id, item_id, revision, content, author, reason, write_id, ts)"
    " SELECT gen_random_uuid(), athlete_id, id, revision, content, :author, :reason, :write_id, :now"
    " FROM plan_items WHERE athlete_id = :aid AND id = :item_id"
)


def _write_id() -> str:
    """A write id of ``coach_models.WRITE_ID_PATTERN``'s shape (``w_`` + 16 of ``[a-z0-9]``)."""
    alphabet = string.ascii_lowercase + string.digits
    return "w_" + "".join(secrets.choice(alphabet) for _ in range(16))


def _say(message: str) -> None:
    _log.info(message)
    sys.stderr.write(f"[f3c8a5d17e42] {message}\n")


def upgrade() -> None:
    bind = op.get_bind()
    now = bind.execute(sa.text("SELECT clock_timestamp()")).scalar_one()
    athlete_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM athletes ORDER BY id"))]
    gates = rules = athletes_changed = 0
    for athlete_id in athlete_ids:
        bind.execute(sa.text("SELECT set_config('app.athlete_id', :aid, true)"), {"aid": str(athlete_id)})
        open_gates = list(bind.execute(_OPEN_GATES, {"aid": athlete_id}).scalars())
        planner_rules = list(bind.execute(_PLANNER_RULES, {"aid": athlete_id}).scalars())
        if not open_gates and not planner_rules:
            continue
        write_id = _write_id()
        for item_id, change, reason in (
            [(i, _WITHDRAW, GATE_REASON) for i in open_gates] + [(i, _NOT_STATED, RULE_REASON) for i in planner_rules]
        ):
            params = {"aid": athlete_id, "item_id": item_id, "now": now}
            bind.execute(change, params)
            bind.execute(_RECORD, {**params, "author": AUTHOR, "reason": reason, "write_id": write_id})
        gates += len(open_gates)
        rules += len(planner_rules)
        athletes_changed += 1
    # Leave the transaction-local setting unset, not on the last athlete: a later migration in the same
    # run must not inherit a tenant's scope.
    bind.execute(sa.text("SELECT set_config('app.athlete_id', '', true)"))
    _say(f"over {len(athlete_ids)} athlete(s): {gates} open gate(s) withdrawn, {rules} planner rule(s) set to "
         f"not stated, {athletes_changed} athlete(s) changed")


def downgrade() -> None:
    """Deliberately a no-op (the module docstring)."""
