"""No text of a request reaches a log through the MCP SDK (package 4, fix round 1: security H1).

Driven through the real transport, below the sign-in. A malformed message from a signed-in client
made the SDK log the whole arguments, the brief token included. A withheld record keeps its level,
logger and exception type, and is withheld before any handler (stderr's, or any other) sees it.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from traen.app.mcp.server import McpSurface, _Transport

TEXT, TOKEN = "Quokka-Zebra-5518-item-words", "Quokka-Zebra-5518-brief-token"
CALL = {"name": "put_plan_items", "arguments": {"reason": TEXT, "brief": TOKEN}}
MALFORMED = {
    "no-id": {"jsonrpc": "2.0", "method": "tools/call", "params": CALL},
    "stray-response": {"jsonrpc": "2.0", "id": 41, "result": CALL},
    "stray-response-text-id": {"jsonrpc": "2.0", "id": TEXT, "result": {}},
    "arguments-as-text": {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                          "params": {"name": "put_plan_items", "arguments": f"{TEXT} {TOKEN}"}},
}


class _Everything(logging.Handler):
    """A handler that reads the record itself, not only its message."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.records: list[logging.LogRecord] = []
        self.seen: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        self.seen.append(self.format(record) + repr(vars(record)))


@pytest.fixture
def logged():
    handler, root = _Everything(), logging.getLogger()
    root.addHandler(handler)
    yield handler
    root.removeHandler(handler)


@pytest.mark.parametrize("message", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_message_logs_none_of_its_text(logged, message):
    surface = McpSurface()
    app = Starlette(routes=[Route("/mcp", endpoint=_Transport(surface.sessions))], lifespan=lambda _: surface.run())
    with TestClient(app) as client:
        client.post("/mcp", json=message, headers={"Accept": "application/json, text/event-stream"})
    assert logged.records, "the SDK logged nothing: this message no longer tests anything"
    for seen in logged.seen:
        assert TEXT not in seen and TOKEN not in seen and "Quokka" not in seen, seen


def _in_the_sdk(source: str) -> None:
    """Run ``source`` as if it were a line of the SDK's: the record's path is the package's."""
    package = Path(importlib.util.find_spec("mcp").submodule_search_locations[0])
    exec(compile(source, str(package / "shared" / "planted.py"), "exec"), {"logging": logging, "TEXT": TEXT})


def test_a_withheld_record_keeps_level_logger_and_type_only(logged):
    McpSurface()
    _in_the_sdk(
        "try:\n"
        "    raise LookupError(TEXT)\n"
        "except LookupError as exc:\n"
        "    logging.exception('failed: %s', exc, stack_info=True)\n"
    )
    (record,) = logged.records
    assert (record.levelname, record.name) == ("ERROR", "root")
    said = record.getMessage()
    assert "LookupError" in said and "ERROR" in said and "root" in said
    assert record.exc_info is None and record.stack_info is None and not record.args
    assert TEXT not in logged.seen[0]


def test_the_sdks_own_logger_is_withheld_whatever_its_path(logged):
    McpSurface()
    logging.getLogger("mcp.server.lowlevel.server").error("Received: %s", TEXT)
    (record,) = logged.records
    assert record.name == "mcp.server.lowlevel.server" and TEXT not in logged.seen[0]


def test_every_other_record_is_logged_as_it_was(logged):
    McpSurface()
    logging.getLogger("traen.planted").warning("made-up %s", "words")
    (record,) = logged.records
    assert record.getMessage() == "made-up words"


def test_a_record_made_from_a_mapping_has_no_name_and_still_builds():
    """``logging.makeLogRecord`` asks the factory for a record with neither a name nor a path."""
    McpSurface()
    assert logging.makeLogRecord({"msg": "made-up words"}).getMessage() == "made-up words"
