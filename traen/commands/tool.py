"""`traen tool` — run one read tool for one athlete and print exactly what it returns (owner D71).

The tool runs through the path ``/mcp`` uses (``traen.app.mcp.toolspec.spec_for``): its own
argument validation, the athlete the subject names, RLS, the error text a caller gets, and the
server's tenancy mode, fail-closed (``require_explicit_athlete``). What it prints is the tool's
output, byte for byte. Only reads run: the registry decides
(``tools.is_read_only``), published and optional alike; a write is refused before anything runs.

The calling surface a spec is built for is ``cli``. No read stores it as an author: a read never
asks for one (``write_author`` is the writes'), which ``tests/traen/commands/test_tool_command.py``
holds. The call record (``traen.app.mcp.calls``) keeps it as the call's ``caller``, with no client;
a write refused here never reaches the handler and records nothing.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Annotated, Optional

import typer

#: The calling surface ``traen tool`` builds a spec for: never ``mcp``, the athlete's own Claude.
CLI_CALLER = "cli"

#: Where a write a tool would make is made instead, for the writes that have a CLI of their own.
_WRITTEN_BY_CLI = {
    "declare_threshold": "`traen thresholds declare`",
    "set_athlete_timezone": "`traen athlete set-timezone`",
}


def _runnable() -> list[tuple[str, object, bool]]:
    """Every read tool as ``(name, callable, published)``: the published reads, then the optional."""
    from traen.app import tools

    return [
        *((name, fn, True) for name, fn in tools.iter_tools() if tools.is_read_only(fn)),
        *((name, fn, False) for name, fn in tools.iter_optional_tools() if tools.is_read_only(fn)),
    ]


def _arguments(pairs: list[str]) -> dict:
    """``key=value`` is text (the tool's schema converts a number or a yes/no it expects);
    ``key:=JSON`` is a JSON value, for a list or an object."""
    args: dict = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.rstrip(":"):
            raise typer.BadParameter(f"{pair!r}: arguments are key=value (text) or key:=JSON")
        if key.endswith(":"):
            try:
                args[key[:-1]] = json.loads(value)
            except ValueError as exc:
                raise typer.BadParameter(f"{key}= takes JSON, got {value!r}") from exc
        else:
            args[key] = value
    return args


def tool(
    name: Annotated[Optional[str], typer.Argument(help="The read tool to run (`traen tool --list`).")] = None,
    arguments: Annotated[
        Optional[list[str]],
        typer.Argument(help="The tool's arguments: key=value (text) or key:=JSON (a list or object).",
                       metavar="[KEY=VALUE | KEY:=JSON]..."),
    ] = None,
    list_: Annotated[bool, typer.Option("--list", help="List the read tools; the unpublished are marked.")] = False,
) -> None:
    """Run one read tool for the athlete TRAEN_SUBJECT names and print exactly what it returns.

    The tool runs as the athlete's Claude would run it over the plugin (its own argument checks,
    the same athlete scope, the same answer), so this is the CLI's way to read anything a tool
    reads. Writes are refused: they are made by the athlete's Claude through the plugin.

    Examples:
      traen tool --list
      traen tool athlete_overview
      traen tool week_review iso_week=last detail=true
      traen tool athlete_overview sections:='["all"]'
      traen tool session_stats activity_key=7300000001 segments:='["steady"]' channels:='["hr"]' stats:='["mean"]'
    """
    from traen.app import tools
    from traen.app.mcp.toolspec import description_for

    runnable = _runnable()
    if list_:
        width = max(len(n) for n, _, _ in runnable)
        for tool_name, fn, published in runnable:
            first = " ".join(description_for(fn).split()).split(". ")[0].rstrip(".") + "."
            typer.echo(f"{tool_name:<{width}}  {'' if published else '(unpublished) '}{first}")
        return
    if name is None:
        typer.echo("error: name a read tool (`traen tool --list` lists them)", err=True)
        raise typer.Exit(2)

    registry = {n: fn for n, fn in [*tools.iter_tools(), *tools.iter_optional_tools()]}
    fn = registry.get(name)
    if fn is None:
        typer.echo(f"error: no tool {name!r}: `traen tool --list` lists the read tools", err=True)
        raise typer.Exit(2)
    if not tools.is_read_only(fn):
        where = "the athlete's Claude, through the traen plugin (/mcp)"
        if name in _WRITTEN_BY_CLI:
            where += f"; from the CLI, {_WRITTEN_BY_CLI[name]}"
        typer.echo(f"error: {name} writes, and traen tool runs read tools only. That write is made by {where}.",
                   err=True)
        raise typer.Exit(2)

    from traen.commands.subject import require_subject
    from traen.db.context import SUBJECT_ENV, require_explicit_athlete

    require_subject("traen tool reads one athlete's data")
    # /mcp's handler, in /mcp's tenancy mode: a path that reaches a table outside the subject's scope
    # errors here as it does there, never reads the CLI's default athlete.
    require_explicit_athlete()

    import anyio

    from traen.app.mcp.toolspec import spec_for

    spec = spec_for(name, fn, os.environ[SUBJECT_ENV], caller=CLI_CALLER)
    result = anyio.run(spec.handler, _arguments(arguments or []))
    if result.is_error:
        sys.stderr.write(result.output + "\n")
        raise typer.Exit(1)
    sys.stdout.write(result.output + "\n")
