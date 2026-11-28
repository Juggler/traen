"""`traen plan carry-over` — the old season row into the plan store, once (plan-store package 5).

One-shot and temporary: it leaves in a later PR once production is read back (WORKLOG D166). No
other command writes the plan; this one writes only what the old row already said, through the
item write's real path (``put_items``: every format check, a revision with author, reason and write
id, and the whole-write undo, ``plan_revert(write_id=…)``). What it carries and how it dates each
value: ``traen.coach.items.carry_over``.

Two writes when injuries are carried: the facts, then the episodes resting on them (an episode names
its fact's id, which the first write mints). Each prints its write id. Output is counts and ids only,
never a value: the values are the athlete's.
"""

from __future__ import annotations

import json

import typer

from traen.commands.subject import require_subject

plan_app = typer.Typer(help="The plan store's one-shot operator commands.")

#: Who the carried revisions name: the operator, at a terminal.
CARRY_AUTHOR = "operator"


@plan_app.command("carry-over")
def carry_over(
    dry_run: bool = typer.Option(False, "--dry-run", help="Count what would be written; write nothing."),
) -> None:
    """Carry the old season profile's values, windows and injuries into the plan store as facts and
    episodes, for the athlete TRAEN_SUBJECT names. Idempotent: what was carried is not carried again.

    The dry run reads the item store, which is fenced from the read-only role: on production run it
    as the app role, `traen_prod.py --write -- plan carry-over --dry-run` (it writes nothing)."""
    require_subject("traen plan carry-over writes one athlete's plan")
    from sqlalchemy.exc import SQLAlchemyError

    from traen.db.errors import safe_text

    try:
        out = _carry(dry_run)
    except SQLAlchemyError as exc:
        # The type and SQLSTATE only: a database error's text may quote a value or a connection.
        typer.echo(json.dumps({"dry_run": dry_run, "error": safe_text(exc)}))
        raise typer.Exit(1) from None
    typer.echo(json.dumps(out))
    if out.get("refused"):
        raise typer.Exit(1)


def _carry(dry_run: bool) -> dict:
    from traen.analytics.plan_measures import print_measure, stamp
    from traen.coach.items import carry_over as carry
    from traen.coach.items.write import PlanItemsRefused, put_items
    from traen.db.session import get_engine, session_scope
    from traen.plan.items_read import revision_count

    engine = get_engine()
    with session_scope(engine) as s:
        plan = carry.build(s)
        expected = revision_count(s)
    # ``facts`` and ``injuries`` are what this run would carry; ``written`` and ``on_record`` say,
    # after a run, how many items it created and how many it found already stored (a rerun after a
    # half-finished carry-over finds the injury facts and lands only the episodes).
    out: dict = {"dry_run": dry_run, "old_row": plan.has_row, **plan.counts(), "write_ids": [],
                 "written": 0, "on_record": 0}
    if dry_run or not plan.facts:
        return out

    def note(result) -> None:
        if result.write_id is not None:
            out["write_ids"].append(result.write_id)
        out["written"] += sum(1 for o in result.items if o.status == "created")
        out["on_record"] += sum(1 for o in result.items if o.status == "existing")

    try:
        facts = put_items(engine, [carry.item_put(f) for f in plan.facts], reason=carry.CARRY_REASON,
                          author=CARRY_AUTHOR, stamp_measures=stamp, print_measure=print_measure,
                          expected_stamp=expected)
        note(facts)
        if plan.episodes:
            ids = [outcome.id for outcome in facts.items]
            episodes = [carry.item_put({**content, "rests_on": ids[index]}) for index, content in plan.episodes]
            note(put_items(engine, episodes, reason=carry.CARRY_REASON, author=CARRY_AUTHOR,
                           stamp_measures=stamp, print_measure=print_measure, expected_stamp=facts.stamp))
    except PlanItemsRefused as exc:
        # The code only: a refusal's message may quote what was sent.
        out["refused"] = exc.code
    return out
