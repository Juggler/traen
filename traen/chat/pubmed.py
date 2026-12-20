"""PubMed for the coach: the MCP server the claude.ai connector uses, called by traen as a plain MCP client.

traen calls it, not the Messages API's MCP connector, so the definitions stay byte-stable for the cache (they
are listed once and frozen with the epoch), every call lands in traen's call record, and nothing leaves through
a connector outside zero data retention. The server is stateless JSON-RPC over HTTP (``tools/list``,
``tools/call``) and needs no sign-in. Its tools are offered under a ``pubmed_`` prefix, without the server's
output schemas and annotations (the Messages API takes neither), and an answer is cut at :data:`MAX_RESULT_CHARS`
(one full article can run past 200,000 characters).
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import httpx
import structlog

logger = structlog.get_logger(__name__)

PREFIX = "pubmed_"
MAX_RESULT_CHARS = 40_000
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
#: The listing runs as a message is sent (a new epoch's first): it waits less than a call does.
_LIST_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_ids = itertools.count(1)


class PubMedUnavailable(Exception):  # noqa: N818 (the server did not answer: no tools this epoch)
    pass


async def _rpc(url: str, method: str, params: dict[str, Any], *, client: httpx.AsyncClient | None = None,
               timeout: httpx.Timeout = _TIMEOUT) -> Any:
    body = {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    owned = client is None
    client = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await client.post(url, json=body, headers=headers)
        response.raise_for_status()
        text = response.text
        if response.headers.get("content-type", "").startswith("text/event-stream"):
            data = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
            text = data[-1] if data else "{}"
        payload = json.loads(text)
    except (httpx.HTTPError, ValueError) as exc:
        raise PubMedUnavailable(type(exc).__name__) from None
    finally:
        if owned:
            await client.aclose()
    if "error" in payload:
        raise PubMedUnavailable("rpc_error")
    return payload.get("result")


async def definitions(url: str, *, client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
    """The server's tools as Messages API definitions, in the server's order; [] when it does not answer (the
    epoch then has no PubMed tools, and the next epoch asks again)."""
    try:
        result = await _rpc(url, "tools/list", {}, client=client, timeout=_LIST_TIMEOUT)
    except PubMedUnavailable as exc:
        logger.warning("coach_pubmed_unlisted", error_type=str(exc))
        return []
    tools = []
    for tool in (result or {}).get("tools", []):
        name, schema = tool.get("name"), tool.get("inputSchema")
        if not isinstance(name, str) or not isinstance(schema, dict):
            continue
        schema = {k: v for k, v in schema.items() if k != "$schema"}  # a dialect marker the API does not need
        tools.append({"name": PREFIX + name, "description": tool.get("description") or "", "input_schema": schema})
    return tools


async def call(url: str, name: str, arguments: dict[str, Any], *,
               client: httpx.AsyncClient | None = None) -> tuple[str, bool]:
    """Call one tool (``name`` without the prefix): its text and whether it is an error."""
    try:
        result = await _rpc(url, "tools/call", {"name": name, "arguments": arguments}, client=client)
    except PubMedUnavailable:
        return "PubMed did not answer. Try again later, or go on without it.", True
    parts = [p.get("text", "") for p in (result or {}).get("content", []) if isinstance(p, dict)
             and p.get("type") == "text"]
    text = "\n".join(parts) or json.dumps((result or {}).get("structuredContent") or {}, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + f"\n[cut at {MAX_RESULT_CHARS} characters of {len(text)}]"
    return text, bool((result or {}).get("isError"))
