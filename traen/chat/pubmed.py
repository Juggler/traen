"""PubMed for the coach: two tools of traen's own over the MCP server the claude.ai connector uses.

The server has seven tools, whose definitions were a quarter of all the coach's (15,800 characters, each repeating what
PubMed does not index) and which took three calls to open one paper. Here they are two questions: which papers are there
(:class:`Search`), and what does this one say (:class:`Read`). Each does the server's calls itself and answers with the
fields a reader weighs a paper by. The definitions are traen's, so they are the same whether or not the server answers.

traen calls the server as a plain MCP client, not through the Messages API's MCP connector, so every call lands in
traen's call record and nothing leaves through a connector outside zero data retention. The server is stateless
JSON-RPC over HTTP (``tools/call``) and needs no sign-in. Its terms ask that PubMed and each paper's DOI are named
wherever its information is used: the definitions say so, and every answer carries the DOI as a link. An answer's full
text comes in parts of :data:`PART_CHARS` (one article can run past 200,000 characters).
"""

from __future__ import annotations

import itertools
import json
import re
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from traen.app.mcp.toolspec import schema_of

PREFIX = "pubmed_"
#: How much of a full text one call returns.
PART_CHARS = 40_000
#: The authors named of a paper; the rest are "et al.".
AUTHORS_SHOWN = 3
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
_ids = itertools.count(1)
_CITE = "Say that it is from PubMed and link the paper's DOI whenever you use what you found."


class Search(BaseModel):
    """pubmed_search's input."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(None, min_length=1, max_length=500, description=(
        'A few key terms in PubMed syntax, not a question: every term must match. Field tags work ("taper[Title]", '
        '"meta-analysis[Publication Type]"), and so do AND, OR and NOT.'))
    similar_to: str | None = Field(None, pattern=r"^\d{1,9}$", description=(
        "Instead of query: the PMID of a paper to find ones like."))
    since: int | None = Field(None, ge=1900, le=2200, description="With query: only papers from this year on.")
    newest_first: bool = Field(False, description="With query: the newest first instead of the most relevant.")
    limit: int = Field(10, ge=1, le=20, description="How many papers to return.")


class Read(BaseModel):
    """pubmed_read's input."""

    model_config = ConfigDict(extra="forbid")

    paper: str = Field(min_length=1, max_length=200, description="Its PMID, PMC id (PMC…) or DOI.")
    full_text: bool = Field(False, description="The article's text too, where PubMed Central has it.")
    part: int = Field(1, ge=1, le=50, description="With full_text: which part of a long text.")


DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": PREFIX + "search",
        "description": (
            "Search PubMed, the index of medical and sports science papers, for what traen's own reviews do not cover "
            "or what is newer. Returns how many papers match and the first of them: PMID, title, authors, journal, "
            "year, type of study, DOI, and whether the full text can be read. The words of the search leave traen, so "
            "search for the subject, never with anything about the athlete. Open a paper with pubmed_read before you "
            f"rest on it. {_CITE}"
        ),
        "input_schema": schema_of(Search),
    },
    {
        "name": PREFIX + "read",
        "description": (
            "Read one paper from PubMed: its abstract, and with full_text the article itself where PubMed Central has "
            "it, a long one in parts. An abstract leaves out much of who was studied and how, so read the full text "
            f"when a decision turns on the paper, and say which of the two you read. {_CITE}"
        ),
        "input_schema": schema_of(Read),
    },
]


class PubMedUnavailable(Exception):  # noqa: N818 (the server did not answer)
    pass


async def _rpc(url: str, method: str, params: dict[str, Any], *, client: httpx.AsyncClient | None = None) -> Any:
    body = {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    owned = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT)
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
    if not isinstance(payload, dict) or "error" in payload:
        raise PubMedUnavailable("rpc_error")
    return payload.get("result")


async def _ask(url: str, name: str, arguments: dict[str, Any],
               client: httpx.AsyncClient | None) -> dict[str, Any] | None:
    """The answer of one of the server's tools; None where it answers with an error, as it does for an unknown id."""
    result = await _rpc(url, "tools/call", {"name": name, "arguments": arguments}, client=client) or {}
    if result.get("isError"):
        return None
    text = "\n".join(p.get("text", "") for p in result.get("content", []) if isinstance(p, dict)
                     and p.get("type") == "text")
    try:
        answer = json.loads(text) if text else result.get("structuredContent")
    except ValueError:
        raise PubMedUnavailable("unreadable") from None
    return answer if isinstance(answer, dict) else None


def _paper(article: dict[str, Any]) -> dict[str, Any]:
    """What a reader weighs a paper by, from the server's metadata; what it does not say is left out."""
    ids = article.get("identifiers") or {}
    authors = [a.get("last_name") for a in article.get("authors") or [] if isinstance(a, dict) and a.get("last_name")]
    doi = ids.get("doi") or article.get("doi")
    found = {
        "pmid": ids.get("pmid"),
        "title": article.get("title"),
        "authors": ", ".join(authors[:AUTHORS_SHOWN]) + (" et al." if len(authors) > AUTHORS_SHOWN else ""),
        "journal": (article.get("journal") or {}).get("title"),
        "year": (article.get("publication_date") or {}).get("year"),
        "type": ", ".join(article.get("article_types") or []),
        "doi": f"https://doi.org/{doi}" if doi else None,
        "pmc": ids.get("pmc") or ids.get("pmcid"),
    }
    return {name: value for name, value in found.items() if value}


async def _papers(url: str, pmids: list[str], client: httpx.AsyncClient | None) -> list[dict[str, Any]]:
    answer = await _ask(url, "get_article_metadata", {"pmids": pmids}, client) if pmids else None
    return (answer or {}).get("articles") or []


async def _search(url: str, asked: Search, client: httpx.AsyncClient | None) -> dict[str, Any] | str:
    if (asked.query is None) == (asked.similar_to is None):
        return "Give query or similar_to, one of them."
    if asked.similar_to is not None:
        answer = await _ask(url, "find_related_articles", {"pmids": [asked.similar_to]}, client) or {}
        links = [link for one in answer.get("linksets") or [] for db in one.get("linksetdbs") or []
                 for link in db.get("links") or []]
        pmids = [p for p in dict.fromkeys(map(str, links)) if p != asked.similar_to]
        matched = len(pmids)
    else:
        arguments = {"query": asked.query, "max_results": asked.limit,
                     "sort": "pub_date" if asked.newest_first else "relevance",
                     **({"date_from": str(asked.since)} if asked.since else {})}
        found = await _ask(url, "search_articles", arguments, client)
        if found is None:
            return "PubMed could not read this search. Use fewer and simpler terms."
        pmids, matched = list(map(str, found.get("pmids") or [])), found.get("total_count") or 0
    pmids = pmids[:asked.limit]
    papers = [_paper(article) for article in await _papers(url, pmids, client)]
    at = {pmid: n for n, pmid in enumerate(pmids)}
    papers.sort(key=lambda paper: at.get(paper.get("pmid", ""), len(at)))
    return {"matched": matched, "papers": [
        {**{k: v for k, v in paper.items() if k != "pmc"}, "full_text": "pmc" in paper} for paper in papers]}


async def _pmid_of(url: str, paper: str, client: httpx.AsyncClient | None) -> str | None:
    """The PMID behind an id as it is written: a PMID, a PMC id or a DOI, with or without its link."""
    name = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*|pmid:?\s*)", "", paper.strip(), flags=re.IGNORECASE)
    if re.fullmatch(r"\d{1,9}", name):
        return name
    kind = "pmcid" if re.fullmatch(r"PMC\d+", name, re.IGNORECASE) else "doi"
    answer = await _ask(url, "convert_article_ids", {"ids": [name], "id_type": kind}, client) or {}
    found = next((str(r["pmid"]) for r in answer.get("records") or [] if r.get("pmid")), None)
    if found is None and kind == "doi":  # the converter knows only what PubMed Central holds
        answer = await _ask(url, "search_articles", {"query": f"{name}[doi]", "max_results": 2}, client) or {}
        pmids = answer.get("pmids") or []
        found = str(pmids[0]) if len(pmids) == 1 else None
    return found


async def _read(url: str, asked: Read, client: httpx.AsyncClient | None) -> dict[str, Any] | str:
    pmid = await _pmid_of(url, asked.paper, client)
    articles = await _papers(url, [pmid], client) if pmid else []
    if not articles:
        return "PubMed has no paper by that id."
    out = _paper(articles[0])
    pmc = out.pop("pmc", None)
    out["abstract"] = articles[0].get("abstract") or "none in PubMed"
    if not asked.full_text:
        out["full_text"] = "can be read" if pmc else "not in PubMed Central"
        return out
    answer = await _ask(url, "get_full_text_article", {"pmc_ids": [pmc]}, client) if pmc else None
    text = next((a.get("full_text") or "" for a in (answer or {}).get("articles") or []), "")
    if not text:
        out["full_text"] = "not available: only the abstract was read"
        return out
    parts = -(-len(text) // PART_CHARS)
    if asked.part > parts:
        return f"The text has {parts} part{'' if parts == 1 else 's'}."
    out["full_text"] = text[(asked.part - 1) * PART_CHARS:asked.part * PART_CHARS]
    if parts > 1:
        out["part"] = f"{asked.part} of {parts}"
        if asked.part > 1:
            del out["abstract"]
    return out


async def call(url: str, name: str, arguments: dict[str, Any], *,
               client: httpx.AsyncClient | None = None) -> tuple[str, bool] | None:
    """Run one of :data:`DEFINITIONS`: its text and whether it is an error; None for a name that is none of them. Raises
    ``ValidationError`` on arguments outside its schema, which the caller answers as for any tool."""
    try:
        if name == PREFIX + "search":
            answer = await _search(url, Search.model_validate(arguments), client)
        elif name == PREFIX + "read":
            answer = await _read(url, Read.model_validate(arguments), client)
        else:
            return None
    except PubMedUnavailable:
        return "PubMed did not answer. Try again later, or go on without it.", True
    return (answer, True) if isinstance(answer, str) else (json.dumps(answer, ensure_ascii=False), False)
