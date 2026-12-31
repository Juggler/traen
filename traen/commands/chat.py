"""`traen chat status | cap | review | looks | reprice | probe`: the in-app coach chat from the command line.

Thin, like every command module: parse, call ``traen.chat.admin`` or ``traen.chat.probe``, print. ``status``
reads one athlete's chat as counts on the read-only role; ``cap`` sets their monthly cap, ``review`` switches
their weekly review and ``looks`` the looks between two reviews on or off (each ``--write`` on production);
``reprice`` prices their coach ledger rows again from the usage each stored and with ``--write`` corrects those
that differ; ``probe`` sends one synthetic turn, one compaction and one request of each reader (the check of a
weekly review, the second opinion, the subagent) to the real API, no athlete and no database. No command writes or
reads a message's words.
"""

from __future__ import annotations

from typing import Annotated

import typer

from traen.commands.subject import require_subject

chat_app = typer.Typer(no_args_is_help=True)


@chat_app.command("status")
def status() -> None:
    """Print the athlete's chat as counts: the cap and this month's spend, the epochs, the messages by kind, the
    turns by status, the latest reply's context size, how often the evidence reviews were read, the latest checks
    of a weekly review, the looks between two and the coach's wake-ups. Read-only."""
    import datetime as dt

    from traen.chat import admin
    from traen.db.session import open_session

    require_subject("traen chat status reads one athlete's chat")
    with open_session() as session:
        lines = admin.status_lines(session, now=dt.datetime.now(dt.timezone.utc))
        session.rollback()
    for line in lines:
        typer.echo(line)


@chat_app.command("cap")
def set_cap(
    usd: Annotated[float | None, typer.Option(help="The monthly cap in USD.", min=0)] = None,
    none: Annotated[bool, typer.Option("--none", help="Lift the cap: no monthly limit.")] = False,
) -> None:
    """Set the athlete's monthly coach budget (--usd N), or lift it (--none)."""
    from traen.chat import admin
    from traen.db.session import open_session

    require_subject("traen chat cap sets one athlete's chat budget")
    if none == (usd is not None):
        typer.echo("error: give --usd N or --none", err=True)
        raise typer.Exit(2)
    with open_session() as session:
        typer.echo(admin.set_cap(session, None if none else usd))


@chat_app.command("review")
def weekly_review(
    on: Annotated[bool, typer.Option("--on/--off", help="Send the athlete's weekly review, or stop it.")],
) -> None:
    """Switch the athlete's weekly review on (--on) or off (--off): in the night after Sunday the coach reviews
    the week that ended and plans the one that starts (traen.chat.review)."""
    from traen.chat import admin
    from traen.db.session import open_session

    require_subject("traen chat review switches one athlete's weekly review")
    with open_session() as session:
        typer.echo(admin.set_weekly_review(session, on))


@chat_app.command("looks")
def looks(
    on: Annotated[bool, typer.Option("--on/--off", help="Let the coach look between two reviews, or stop it.")],
) -> None:
    """Switch the looks between two weekly reviews on (--on) or off (--off): when something that happened may change
    the days ahead, or a wake-up the coach set is due, the coach checks them and says so only when it changes or asks
    something, or had said that it would look (traen.chat.looks)."""
    from traen.chat import admin
    from traen.db.session import open_session

    require_subject("traen chat looks switches one athlete's looks between reviews")
    with open_session() as session:
        typer.echo(admin.set_between_reviews(session, on))


@chat_app.command("reprice")
def reprice(
    write: Annotated[bool, typer.Option("--write", help="Correct the rows that differ; without it, only count.")]
    = False,
) -> None:
    """Price the athlete's coach ledger rows again from the usage each stored, and print how many differ and the
    spend before and after; --write corrects them (tokens, cost, rate revision)."""
    from traen.chat import admin
    from traen.db.session import open_session

    require_subject("traen chat reprice prices one athlete's coach ledger rows again")
    with open_session() as session:
        line = admin.reprice(session, write=write)
        if not write:
            session.rollback()
    typer.echo(line)


@chat_app.command("probe")
def probe() -> None:
    """Send one synthetic turn, one compaction and one request of each reader (the check of a weekly review, the second
    opinion, the subagent) to the real API with this release's prompts and tools, and print what it took: each
    request's form, stop reason, tokens and the cost (not written to the ledger)."""
    import asyncio

    from traen.chat import probe as chat_probe
    from traen.config import get_settings

    for line in asyncio.run(chat_probe.run(get_settings())):
        typer.echo(line)
