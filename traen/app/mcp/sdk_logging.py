"""The MCP SDK's log records, without their text (package 4, security H1).

The SDK logs what it could not read: a malformed ``tools/call`` prints its whole arguments (item
text, the brief token), a stray response its whole body. Such a message takes only a signed-in
client. So every record the SDK makes keeps its level, its logger and the exception's type, and
loses its message, arguments and traceback. The record is changed as it is created, before any
handler sees it: a handler's filter would leave another handler, or one added later, the text.
A record is the SDK's by its logger's name or by the file that made it, since the SDK's session
logs through the root logger.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys

_INSTALLED = "_withholds_mcp_sdk_text"


def withhold_sdk_text() -> None:
    """Install the rule for the process; a second call changes nothing. ``/mcp`` calls it as it is
    built, so a ``--reload`` worker, which never runs the CLI's logging setup, has it too."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, _INSTALLED, False):
        return
    package = os.path.join(importlib.util.find_spec("mcp").submodule_search_locations[0], "")

    def make(*args, **kwargs) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        name, path = record.name or "", record.pathname or ""  # makeLogRecord passes neither
        if name == "mcp" or name.startswith("mcp.") or path.startswith(package):
            _withhold(record)
        return record

    setattr(make, _INSTALLED, True)
    logging.setLogRecordFactory(make)


def _withhold(record: logging.LogRecord) -> None:
    # The SDK often logs a handled exception through its message alone, so its type is read from
    # the exception being handled when the record carries none.
    kind = record.exc_info[0] if record.exc_info else sys.exc_info()[0]
    said = f", {kind.__name__}" if kind is not None else ""
    record.msg = f"{record.levelname} {record.name}: MCP SDK message withheld ({record.module}:{record.lineno}{said})"
    record.args = ()
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None
