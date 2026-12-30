"""Check an evidence theme's citations against PubMed: is each PMID the paper it is said to be, was it retracted,
and which of a finding's numbers are not in the abstracts it cites?

    uv run python scripts/eval/evidence_citations.py                         # every theme of the evidence skill
    uv run python scripts/eval/evidence_citations.py <theme file> [...]      # these files
    uv run python scripts/eval/evidence_citations.py --show 40623829 [...]   # print a paper's record and abstract

Free, and the gate never runs it: it needs the network (NCBI's E-utilities, no key), where ``plugin-skill`` holds
what a file alone can show. ``science/README.md`` ("The coach's evidence") says when to run it: before a theme
ships and before a review of one, since a wrong PMID sends Claude to another paper.

Per finding of a theme (``served_text._evidence_items``, the same reading ``plugin-skill`` has) it reports:

- a PMID PubMed does not know, or whose first author or year is not the one the text names (``Author 2025, PMID
  n``; the year within one, since the online version and the issue differ): **wrong**, and the exit code is 1;
- a paper PubMed marks retracted, or a retraction notice: **wrong** too;
- the numbers of the finding that stand in none of its papers' titles or abstracts: **to read**, never wrong by
  themselves. They come from a full text, a rounding or a sum, or they are a mistake, and only reading the paper
  tells which. A number the abstract does hold can still be said of the wrong group, which nothing here can see.

Answers are kept in ``--cache`` (a folder outside the repository), so a second run asks PubMed only for new ones.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.harness import paths, served_text  # noqa: E402

EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
#: How many records one request asks for, and how long a run waits between requests: NCBI allows three a second
#: without a key.
BATCH = 50
PAUSE_S = 0.5
TRIES = 6
DEFAULT_CACHE = Path(tempfile.gettempdir()) / "traen-pubmed"

_PMID = re.compile(r"PMID:? ?(\d+)")
#: What stands before a PMID when the text names the paper: the words since the last bracket or semicolon, and a year.
_NAMED = re.compile(r"(?:^|[(;])\s*(?P<who>[^();]*?)\s*(?P<year>(?:19|20)\d\d),\s*$")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORDS = {word: str(n) for n, word in enumerate(
    ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
     "eighteen nineteen twenty").split())}


@dataclass(frozen=True)
class Citation:
    """One PMID in a finding, with the first author and the year the text gives it (None where it gives none)."""

    pmid: str
    author: str | None
    year: str | None


@dataclass(frozen=True)
class Paper:
    """A PubMed record, as far as the check reads it."""

    pmid: str
    author: str
    years: tuple[str, ...]
    title: str
    journal: str
    abstract: str
    types: tuple[str, ...] = field(default=())

    @property
    def retracted(self) -> bool:
        return any("retract" in kind.lower() for kind in self.types)


def plain(text: str) -> str:
    """Letters without accents, in lower case: ``Rønnestad`` and ``Ronnestad`` are one name."""
    text = text.translate(str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "å": "a", "Å": "A", "ß": "ss",
                                         "ł": "l", "Ł": "L", "đ": "d", "ı": "i"}))
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def citations(finding: str) -> list[Citation]:
    """Every PMID of a finding, in order. ``finding`` is one line (``_evidence_items`` joins the wrapped ones)."""
    out = []
    for match in _PMID.finditer(finding):
        named = _NAMED.search(finding[:match.start()])
        who = re.split(r",| & | et al| and ", named["who"].strip())[0].strip() if named else ""
        out.append(Citation(match[1], who or None, named["year"] if named else None))
    return out


def names_paper(citation: Citation, paper: Paper) -> bool:
    """Whether the author and the year the text gives are the record's. A surname of several words may be given in
    part (``Frandsen`` for ``Schuster Brandt Frandsen``), and the year may be one off: PubMed often holds the online
    version's alone, and the text the issue's."""
    if citation.author is not None:
        said, real = (re.findall(r"[a-z]+", plain(name).replace("' ", "").replace("'", ""))
                      for name in (citation.author, paper.author))
        if not said or not real or not (set(said) <= set(real) or set(real) <= set(said)):
            return False
    return citation.year is None or any(abs(int(citation.year) - int(year)) <= 1 for year in paper.years)


def numbers(text: str) -> set[str]:
    """The numbers of a text, a spelled-out count to twenty too, thousands separators and trailing zeros dropped."""
    text = re.sub(r"(?<=\d)[,\u2009\u202f\u00a0](?=\d{3}\b)", "", text.replace("·", "."))
    found = set(_NUMBER.findall(text)) | {_WORDS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _WORDS}
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in found}


def unread_numbers(finding: str, papers: list[Paper]) -> list[str]:
    """The finding's numbers, its citations' years and PMIDs aside, that no cited title or abstract holds."""
    said = re.sub(r"\b(?:19|20)\d\d(?=[,;)]|, PMID| \()", " ", _PMID.sub(" ", finding))
    held = set().union(*(numbers(f"{p.title} {p.abstract}") for p in papers)) if papers else set()
    return sorted(numbers(said) - held, key=float)


def _paper(article: ElementTree.Element) -> Paper:
    def text(path: str) -> str:
        node = article.find(path)
        return "".join(node.itertext()).strip() if node is not None else ""

    first = article.find(".//AuthorList/Author")
    author = "" if first is None else first.findtext("LastName") or first.findtext("CollectiveName") or ""
    years = [article.findtext(".//JournalIssue/PubDate/Year") or (article.findtext(".//PubDate/MedlineDate") or "")[:4],
             *(node.text or "" for node in article.findall(".//ArticleDate/Year"))]
    parts = [f"{node.get('Label')}: {''.join(node.itertext())}" if node.get("Label") else "".join(node.itertext())
             for node in article.findall(".//Article/Abstract/AbstractText")]
    return Paper(
        pmid=text("./MedlineCitation/PMID"), author=author, years=tuple(sorted({y for y in years if y})),
        title=text(".//ArticleTitle"), journal=text(".//Journal/ISOAbbreviation"), abstract="\n".join(parts),
        types=tuple("".join(node.itertext()) for node in article.findall(".//PublicationTypeList/PublicationType")))


def _ask(pmids: list[str]) -> list[Paper]:
    query = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"})
    for attempt in range(TRIES):
        try:
            with urllib.request.urlopen(f"{EFETCH}?{query}", timeout=60) as answer:  # noqa: S310 (a fixed https host)
                root = ElementTree.fromstring(answer.read())  # noqa: S314 (NCBI's own record)
            return [_paper(article) for article in root.iter("PubmedArticle")]
        except (urllib.error.URLError, TimeoutError, ConnectionError, ElementTree.ParseError):
            if attempt == TRIES - 1:
                raise
            time.sleep(2 ** attempt)
    return []


def fetch(pmids: list[str], cache: Path) -> dict[str, Paper]:
    """The records of ``pmids``, from the cache where it has them. A PMID PubMed does not know is left out."""
    cache.mkdir(parents=True, exist_ok=True)
    found: dict[str, Paper] = {}
    wanted = []
    for pmid in dict.fromkeys(pmids):
        kept = cache / f"{pmid}.json"
        if kept.exists():
            raw = json.loads(kept.read_text(encoding="utf-8"))
            found[pmid] = Paper(**{**raw, "years": tuple(raw["years"]), "types": tuple(raw["types"])})
        else:
            wanted.append(pmid)
    for start in range(0, len(wanted), BATCH):
        if start:
            time.sleep(PAUSE_S)
        for paper in _ask(wanted[start:start + BATCH]):
            found[paper.pmid] = paper
            kept = cache / f"{paper.pmid}.json"
            part = kept.with_suffix(f".{time.monotonic_ns()}.part")
            part.write_text(json.dumps(paper.__dict__, ensure_ascii=False), encoding="utf-8")
            part.replace(kept)
    return found


def report(path: Path, cache: Path) -> tuple[list[str], int]:
    """The lines of one file's report, and how many of its citations are wrong."""
    text = path.read_text(encoding="utf-8")
    items = [(heading, item, citations(item)) for heading, item in served_text._evidence_items(text)]
    papers = fetch([c.pmid for _, _, cited in items for c in cited], cache)
    lines = [f"## {path.name}: {len(text)} characters (cap {served_text.SKILL_FILE_CAP_CHARS}), {len(items)} items, "
             f"{len(papers)} papers"]
    lines += [f"RULE: {problem}" for problem in served_text._evidence_problems(path.name, text)]
    wrong = 0
    for heading, item, cited in items:
        notes = []
        for citation in cited:
            paper = papers.get(citation.pmid)
            if paper is None:
                notes.append(f"WRONG: PMID {citation.pmid} is not in PubMed")
            elif paper.retracted:
                notes.append(f"WRONG: PMID {citation.pmid} is {', '.join(paper.types)}")
            elif not names_paper(citation, paper):
                notes.append(f"WRONG: PMID {citation.pmid} said {citation.author} {citation.year}, PubMed has "
                             f"{paper.author} {'/'.join(paper.years)}: {paper.title}")
        wrong += len(notes)
        known = [papers[c.pmid] for c in cited if c.pmid in papers]
        unread = unread_numbers(item, known) if known else []
        if unread:
            notes.append(f"to read: {', '.join(unread)} in no cited abstract")
        if notes:
            lines += [f"- [{heading}] {item[:110]}", *(f"    {note}" for note in notes)]
    lines.append(f"{wrong} wrong citation(s)")
    return lines, wrong


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("files", nargs="*", type=Path, help="theme files; every theme of the skill without one")
    parser.add_argument("--show", nargs="+", metavar="PMID", help="print these papers' records and abstracts instead")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help=f"where answers are kept ({DEFAULT_CACHE})")
    args = parser.parse_args(argv)
    if args.show:
        papers = fetch(args.show, args.cache)
        for pmid in args.show:
            paper = papers.get(pmid)
            print(f"PMID {pmid}: not in PubMed\n" if paper is None else
                  f"PMID {pmid} | {paper.author} {'/'.join(paper.years)} | {paper.journal} | {', '.join(paper.types)}\n"
                  f"{paper.title}\n{paper.abstract or '(no abstract)'}\n")
        return 0
    skill = paths.ROOT / served_text.SKILLS_DIR / served_text.EVIDENCE_SKILL
    total = 0
    for path in args.files or sorted((skill / "references").glob("*.md")):
        lines, wrong = report(path, args.cache)
        print("\n".join(lines) + "\n")
        total += wrong
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
