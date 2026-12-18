"""The call recorder: one ``tool_calls`` row per call of a traen tool (package 1, PR E).

A row says which tool, when, how long, how it ended (and for a refusal, which one, by its code)
and who called: the calling surface (``mcp`` or ``cli``), and on ``/mcp`` the connector
registration's reference and the client's kind. It never holds an argument, a result, a text or
the raw client string (the owner's approval of 2026-11-19; ``wiki/security.md``). The handler every call passes through
(``traen.app.mcp.toolspec._make_handler``) writes it, for ``/mcp`` and ``traen tool`` alike,
so a failing or slow tool shows somewhere other than logs nobody can read.

**Fail open, as ``traen.db.tenancy.record_seen`` does.** The record runs after the tool has
finished, in its own session (its own transaction), inside ``try``/``except``: a failure is
logged with the error's type and SQLSTATE only and never changes the tool's result, and the
tool's own failure never prevents the record. On the read-only role the insert fails and is
swallowed.
"""

from __future__ import annotations

import re
from typing import Literal, NamedTuple

import psycopg
import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as SATimeoutError

from traen.db.errors import database_error, error_fields
from traen.db.session import side_session
from traen.db.tenancy import scope_transaction_to_subject
from traen.db.tool_call_models import REFUSAL_CODE_PATTERN, TOOL_CALL_CALLERS, ToolCall
from traen.refusal import Refused

logger = structlog.get_logger(__name__)

ClientFamily = Literal["claude-ai", "claude-code", "chatgpt", "other"]
Outcome = Literal["ok", "refused", "refused_no_brief", "refused_stale_brief", "error"]

#: The brief gate's two refusals, kept apart in the record (test 7 counts them).
_BRIEF_OUTCOMES: dict[str, Outcome] = {"NO_BRIEF": "refused_no_brief", "STALE_BRIEF": "refused_stale_brief"}

#: The shape of the token's ``c`` claim (``traen.app.mcp.oauth.client_ref``): anything else is
#: stored as NULL rather than let the table's CHECK drop the whole row.
_CLIENT_REF = re.compile(r"[0-9a-f]{32}")
#: The shape of a refusal code (``ck_tool_call_refusal_code``), matched whole: anything else is
#: stored as NULL, as ``_CLIENT_REF`` is.
_REFUSAL_CODE = re.compile(REFUSAL_CODE_PATTERN)
#: The code of a call whose arguments the tool's contract refused before it started
#: (``toolspec.validated_arguments``); the handler records it without asking :func:`refusal_code_of`.
INVALID_ARGUMENTS = "INVALID_ARGUMENTS"

#: The closed mapping from a User-Agent to a client family, first match wins (so Claude Code is
#: tested before claude.ai). Matched case-insensitively as a substring. Only claude.ai's is
#: reported (scout-p1, E-A98): claude.ai, Desktop and the phone send ``Claude-User``. The
#: ``claude-code`` and ``openai-mcp`` / ``chatgpt`` markers are unverified guesses at Claude Code's
#: and ChatGPT's agents: a wrong one shows up as ``other``. Anything else, or no header, is ``other``.
_FAMILY_MARKERS: tuple[tuple[str, ClientFamily], ...] = (
    ("claude-code", "claude-code"),
    ("claude-user", "claude-ai"),
    ("claude-ai", "claude-ai"),
    ("openai-mcp", "chatgpt"),
    ("chatgpt", "chatgpt"),
)


class CallClient(BaseModel):
    """Who called, as the record keeps it: NULL and NULL from the command line."""

    model_config = ConfigDict(frozen=True)

    client_ref: str | None = None
    client_family: ClientFamily | None = None


def client_family(user_agent: str | None) -> ClientFamily:
    """The client's family from its User-Agent, through ``_FAMILY_MARKERS``; ``other`` when
    nothing matches. The header itself is never stored or logged."""
    agent = (user_agent or "").lower()
    for marker, family in _FAMILY_MARKERS:
        if marker in agent:
            return family
    return "other"


#: A product name in a User-Agent: the word before its ``/version``. Nothing else of the header leaves
#: :func:`client_fingerprint`: no version, no comment in parentheses, no free text.
_UA_PRODUCT = re.compile(r"([A-Za-z][A-Za-z0-9._-]{0,39})/")
#: A header name or a ``_meta`` key, kept only in this shape (lower case, at most 60 characters).
_FINGERPRINT_NAME = re.compile(r"[a-z0-9][a-z0-9._/-]{0,59}")
#: The most names of each kind a fingerprint keeps.
_FINGERPRINT_MAX = 40


class ClientFingerprint(NamedTuple):
    """What a ``/mcp`` request says about the program that sent it, reduced to names: the family it
    maps to, its User-Agent's product names, its header names and its ``_meta`` keys. Never a
    value: no version, no token, no address, no argument.

    Why it exists (WORKLOG D271): a development session that reads through the athlete's claude.ai
    connector arrives with the same client family and the same client reference as the athlete's
    own Claude (measured on production, 2026-12-12: the 2026-12-11 store audit's calls are
    ``claude-ai`` under the connector's one reference), so the call record counted it as the
    athlete's. ``/mcp`` logs each fingerprint it has not seen in the process
    (``traen.app.mcp.server``); a name only one of them carries is what ``_FAMILY_MARKERS`` or a
    marker beside it can then map, in a change of its own."""

    family: ClientFamily
    ua_products: tuple[str, ...]
    header_names: tuple[str, ...]
    meta_keys: tuple[str, ...]


def _names(values) -> tuple[str, ...]:
    kept = {value.lower() for value in values if isinstance(value, str)}
    return tuple(sorted(name for name in kept if _FINGERPRINT_NAME.fullmatch(name)))[:_FINGERPRINT_MAX]


def client_fingerprint(user_agent: str | None, header_names, meta_keys) -> ClientFingerprint:
    """A request's :class:`ClientFingerprint`: names only, each in a closed shape, sorted."""
    products = _names(_UA_PRODUCT.findall(user_agent or ""))
    return ClientFingerprint(client_family(user_agent), products, _names(header_names), _names(meta_keys))


def mcp_client(client_ref: str | None, user_agent: str | None) -> CallClient:
    """The client of a ``/mcp`` call: the validated access token's client reference (the
    ``c`` claim traen signed into it, already a hash, never the raw client id), and the
    family its User-Agent maps to."""
    ref = client_ref if client_ref is not None and _CLIENT_REF.fullmatch(client_ref) else None
    return CallClient(client_ref=ref, client_family=client_family(user_agent))


def outcome_of(exc: Exception) -> Outcome:
    """How a call that raised ended: ``refused`` (``refused_no_brief`` and ``refused_stale_brief``
    for the brief gate's two) or ``error``. The one statement of the rule, and it reads the class
    alone (the outermost type, never its cause: ``PlanWriteConflict`` raised from a lost insert race
    is the refusal it was written as):

    - A ``traen.refusal.Refused`` is ``refused``: every deliberate refusal is one, whatever raised
      it (the write gates, the past/done guard, a stale ``base_revision``, an unknown handle, no or
      an unknown subject, a pull that cannot run, the core's checks on what the caller sent). Its
      code ``NO_BRIEF`` or ``STALE_BRIEF`` (the gate's, or the item write's own stamp comparison) is
      ``refused_no_brief`` or ``refused_stale_brief``.
    - Anything else is ``error``: a database error, a ``KeyError``, a ``TypeError``, a bare
      ``ValueError`` wherever it was raised (traen's own ``raise ValueError`` marks a bug, as a
      builtin's or a library's does), a pydantic ``ValidationError`` raised inside a tool body.

    Invalid arguments are refused before the tool starts (``toolspec.validated_arguments``) and the
    handler records them as ``refused`` (``INVALID_ARGUMENTS``) without calling this. A refusal
    returned in-band (an ``ok`` result that says no) is counted ``ok``. A tool that builds a pydantic
    model from the call turns its ``ValidationError`` into its own refusal (``log_activity`` does).
    Known limit: ``sync_now`` wraps a credential-vault or Garmin sign-in outage in ``SyncRefused``,
    so that outage counts as a refusal.

    It never raises: anything raised while classifying means ``error``, so the
    classification cannot replace the tool's answer.
    """
    try:
        if isinstance(exc, Refused):
            return _BRIEF_OUTCOMES.get(exc.code, "refused")
        return "error"
    except Exception:  # noqa: BLE001 — a classification that fails is an error, never a new answer
        return "error"


def _fits(code: object) -> bool:
    return isinstance(code, str) and _REFUSAL_CODE.fullmatch(code) is not None


def refusal_code_of(exc: BaseException) -> str | None:
    """Which refusal a call that raised met, as the record keeps it (``tool_calls.refusal_code``): a
    ``Refused``'s own code (``traen.refusal``), never the message, which may quote the caller. The
    handler asks it for a call :func:`outcome_of` calls refused, and the record keeps it for a
    refusal alone (:func:`record_call`).

    The code is the one the raise named (``STALE_BASE_REVISION``, ``BUSY``, validation's first
    blocking code, the item store's ``STALE_ITEM``) or else its class's (``PLAN_WRITE_CONFLICT``,
    ``PAST_OR_DONE_REFUSED``, ``SYNC_REFUSED``, ``REFUSED``). A raised code that does not fit the
    column's pattern falls back to its class's. ``None`` for anything that is not a ``Refused``, or
    when no code fits. It never raises: anything raised while reading the code means ``None``, and
    the record keeps the row without one.
    """
    try:
        if not isinstance(exc, Refused):
            return None
        for code in (exc.code, type(exc).code):
            if _fits(code):
                return code
        return None
    except Exception:  # noqa: BLE001 — a code that cannot be read is none, never a new answer
        return None


def _stored_refusal_code(outcome: Outcome, code: str | None) -> str | None:
    """What the record stores for ``code``: the code on a refused outcome when it fits the column's
    pattern, else ``None``, so the table's CHECK never drops the whole row. Never raises."""
    refused = isinstance(outcome, str) and outcome.startswith("refused")
    return code if refused and _fits(code) else None


#: SQLSTATE classes and codes that say the database cannot be reached (08: connection
#: exception; 57P01-57P03: the server is shutting down or not accepting connections).
_UNREACHABLE_SQLSTATES = ("08", "57P01", "57P02", "57P03")


def database_unreachable(exc: BaseException) -> bool:
    """Whether ``exc`` says the database could not be reached at all: a connection-level
    ``OperationalError`` (no SQLSTATE, or one in ``_UNREACHABLE_SQLSTATES``), an invalidated
    connection, or the pool's own wait timing out. The handler then skips the record, so the
    caller does not wait for a second failure. Never raises."""
    try:
        chain, current = [], exc
        while current is not None and len(chain) < 16:
            chain.append(current)
            current = current.__cause__ or current.__context__
        if any(isinstance(e, SATimeoutError) for e in chain):
            return True
        if any(isinstance(e, DBAPIError) and e.connection_invalidated for e in chain):
            return True
        found = database_error(exc)
        if not isinstance(found, psycopg.OperationalError):
            return False
        sqlstate = getattr(found, "sqlstate", None)
        return sqlstate is None or sqlstate.startswith(_UNREACHABLE_SQLSTATES)
    except Exception:  # noqa: BLE001 — unsure means record as usual (which itself fails open)
        return False


#: The recorder's own bound, set transaction-locally on its one transaction: no statement or
#: lock wait of the record may take longer than this, so a slow or locked database delays a
#: call's answer by at most about this much. The engine's settings are untouched. The wait for
#: the connection is bounded alike, on the side pool (``traen.db.session.get_side_engine``):
#: a full shared pool never queues the record.
RECORD_TIMEOUT = "2s"

#: Failures that mean the role may not write here: the read-only role (no INSERT grant, 42501)
#: or a read-only transaction (25006). Expected for ``traen tool`` run on the read-only role, so
#: logged at debug for the ``cli`` caller; everywhere else they warn like any failure.
_READ_ONLY_SQLSTATES = frozenset({"42501", "25006"})


def record_call(
    subject: str, *, tool: str, caller: str, outcome: Outcome, duration_ms: int, client: CallClient,
    refusal_code: str | None = None,
) -> None:
    """Write one ``tool_calls`` row for ``subject``'s call of ``tool``; fail open.

    ``tool`` is a name from traen's own registry, never text from the request; ``refusal_code`` is
    :func:`refusal_code_of`'s (or the handler's ``INVALID_ARGUMENTS``), stored through
    :func:`_stored_refusal_code`: on a refusal alone, and only when it fits. A caller
    outside ``TOOL_CALL_CALLERS`` (a test's own label) records nothing; a subject no user has
    records nothing and logs a warning (``UnknownSubjectError``). One connection from the side
    pool (``side_session``: its checkout bounded too), one transaction: its timeouts
    (``RECORD_TIMEOUT``), then the subject's athlete resolved and stamped in one statement
    (``traen.db.tenancy.scope_transaction_to_subject``), so the column default and row-level
    security name the athlete, then the insert.
    """
    if caller not in TOOL_CALL_CALLERS:
        return
    try:
        with side_session() as session:
            session.execute(
                text("SELECT set_config('statement_timeout', :t, true), set_config('lock_timeout', :t, true)"),
                {"t": RECORD_TIMEOUT},
            )
            # Raises UnknownSubjectError for a subject no user has: caught below, so an
            # unprovisioned subject records nothing and warns, as it did before.
            scope_transaction_to_subject(session, subject)
            session.add(ToolCall(
                tool=tool, duration_ms=max(0, duration_ms), outcome=outcome, caller=caller,
                client_ref=client.client_ref, client_family=client.client_family,
                refusal_code=_stored_refusal_code(outcome, refusal_code),
            ))
    except Exception as exc:  # noqa: BLE001 — fail-open; see the module docstring
        # Type and SQLSTATE, no traceback: libpq quotes the connection string into its text.
        error, sqlstate = error_fields(exc)
        log = logger.debug if caller == "cli" and sqlstate in _READ_ONLY_SQLSTATES else logger.warning
        log("tool call record failed", tool=tool, error_type=error, sqlstate=sqlstate)
