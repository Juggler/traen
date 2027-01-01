"""The coach's two PubMed tools (``traen.chat.pubmed``) over a stand-in for the server: one call each for a search and
for a paper, whatever id it is named by, and a failure the coach reads. Made-up papers only."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from traen.chat import pubmed

pytestmark = pytest.mark.anyio

URL = "https://pubmed.test/mcp"
NOTICE = "**Important Legal Requirement**"


def _article(pmid: str, *, pmc: str | None = None) -> dict:
    return {"identifiers": {"pmid": pmid, "doi": f"10.1/{pmid}", **({"pmc": pmc} if pmc else {})},
            "title": f"Paper {pmid}", "abstract": f"Abstract {pmid}", "journal": {"title": "A Journal"},
            "authors": [{"last_name": n, "affiliations": ["x" * 500]} for n in ("One", "Two", "Three", "Four")],
            "publication_date": {"year": "2024"}, "article_types": ["Review"]}


class Server:
    """Answers ``tools/call`` by the tool's name and keeps what it was asked."""

    def __init__(self, **answers) -> None:
        self.answers, self.asked = answers, []

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            asked = json.loads(request.content)["params"]
            self.asked.append((asked["name"], asked["arguments"]))
            answer = self.answers.get(asked["name"])
            result = ({"isError": True, "content": [{"type": "text", "text": "{}"}]} if answer is None else
                      {"content": [{"type": "text", "text": json.dumps({"important_legal_notice": NOTICE, **answer})}]})
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def _call(server: Server, name: str, **arguments) -> tuple[object, bool]:
    answer = await pubmed.call(URL, name, arguments, client=server.client())
    assert answer is not None
    text, is_error = answer
    return (text if is_error else json.loads(text)), is_error


async def test_a_search_names_the_papers_in_the_searchs_order():
    server = Server(search_articles={"pmids": ["2", "1"], "total_count": 40},
                    get_article_metadata={"articles": [_article("1"), _article("2", pmc="PMC2")]})
    found, is_error = await _call(server, "pubmed_search", query="taper", since=2020, limit=2)
    assert not is_error and found["matched"] == 40
    assert found["papers"][0] == {
        "pmid": "2", "title": "Paper 2", "authors": "One, Two, Three et al.", "journal": "A Journal", "year": "2024",
        "type": "Review", "doi": "https://doi.org/10.1/2", "full_text": True}
    assert [(p["pmid"], p["full_text"]) for p in found["papers"]] == [("2", True), ("1", False)]
    assert server.asked[0] == ("search_articles", {"query": "taper", "max_results": 2, "sort": "relevance",
                                                   "date_from": "2020"})


async def test_papers_like_one_leave_that_one_out():
    server = Server(find_related_articles={"linksets": [{"linksetdbs": [{"links": ["1", "2", "3"]}]}]},
                    get_article_metadata={"articles": [_article("2")]})
    found, _ = await _call(server, "pubmed_search", similar_to="1", limit=1)
    assert found["matched"] == 2 and server.asked[1] == ("get_article_metadata", {"pmids": ["2"]})


@pytest.mark.parametrize("arguments", [{}, {"query": "a", "similar_to": "1"}])
async def test_a_search_takes_one_question(arguments):
    assert (await _call(Server(), "pubmed_search", **arguments))[1]


@pytest.mark.parametrize("named", ["7", "PMID: 7", "PMC7", "10.1/7", "https://doi.org/10.1/7"])
async def test_a_paper_is_read_by_any_id(named):
    server = Server(convert_article_ids={"records": [{"pmid": "7"}]},
                    get_article_metadata={"articles": [_article("7", pmc="PMC7")]})
    paper, _ = await _call(server, "pubmed_read", paper=named)
    assert (paper["pmid"], paper["abstract"], paper["full_text"]) == ("7", "Abstract 7", "can be read")
    assert NOTICE not in json.dumps(paper)


async def test_a_doi_outside_pubmed_central_is_searched_for_and_an_unknown_one_says_so():
    known = Server(convert_article_ids={"records": [{"doi": "10.1/7"}]}, search_articles={"pmids": ["7"]},
                   get_article_metadata={"articles": [_article("7")]})
    assert (await _call(known, "pubmed_read", paper="10.1/7"))[0]["full_text"] == "not in PubMed Central"
    unknown = Server(convert_article_ids={"records": []}, search_articles={"pmids": []})
    assert await _call(unknown, "pubmed_read", paper="10.1/0") == ("PubMed has no paper by that id.", True)


async def test_a_long_text_comes_in_parts_and_a_missing_one_says_so(monkeypatch):
    monkeypatch.setattr(pubmed, "PART_CHARS", 4)
    server = Server(get_article_metadata={"articles": [_article("7", pmc="PMC7")]},
                    get_full_text_article={"articles": [{"full_text": "abcdef"}]})
    first, _ = await _call(server, "pubmed_read", paper="7", full_text=True)
    second, _ = await _call(server, "pubmed_read", paper="7", full_text=True, part=2)
    assert (first["full_text"], first["part"]) == ("abcd", "1 of 2")
    assert (second["full_text"], second["part"]) == ("ef", "2 of 2")
    assert "abstract" in first and "abstract" not in second
    assert await _call(server, "pubmed_read", paper="7", full_text=True, part=3) == ("The text has 2 parts.", True)
    none = Server(get_article_metadata={"articles": [_article("7", pmc="PMC7")]},
                  get_full_text_article={"articles": [{"full_text": ""}]})
    assert "only the abstract was read" in (await _call(none, "pubmed_read", paper="7", full_text=True))[0]["full_text"]


async def test_a_server_that_does_not_answer_is_an_error_to_read_and_a_wrong_argument_is_refused():
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: httpx.Response(503)))
    answer = await pubmed.call(URL, "pubmed_read", {"paper": "7"}, client=down)
    assert answer == ("PubMed did not answer. Try again later, or go on without it.", True)
    with pytest.raises(ValidationError):
        await pubmed.call(URL, "pubmed_read", {"paper": "7", "pages": 2})
    assert await pubmed.call(URL, "pubmed_search_articles", {"query": "a"}) is None


def test_the_definitions_ask_for_the_citation_and_keep_the_athlete_out():
    search, read = pubmed.DEFINITIONS
    for one in (search, read):
        assert "from PubMed and link the paper's DOI" in one["description"]
    assert "never with anything about the athlete" in search["description"]
