"""The citation check of the coach's evidence (``scripts/eval/evidence_citations.py``), its reading alone: what a
finding cites, whether a PubMed record is the paper the text names, and which numbers no cited abstract holds. No test
asks PubMed: ``fetch`` is given its answers in the cache."""

from __future__ import annotations

import json

import pytest

from scripts.eval import evidence_citations as check


def _paper(**overrides) -> check.Paper:
    record = {"pmid": "1", "author": "Rønnestad", "years": ("2010", "2011"), "title": "Strength for cyclists",
              "journal": "J", "abstract": "Twelve cyclists rode 5 % faster over 25 weeks."}
    return check.Paper(**(record | overrides))


def test_a_finding_gives_each_pmid_with_the_author_and_the_year_it_names():
    finding = ("**Weak.** Five of 12 did (Rønnestad 2011, PMID 11; Hopkins & Hewson 2001, PMID 12). Two did not "
               "(Barnes 2019, PMID 13, 20 athletes in all), nor here (PMID 14).")
    assert check.citations(finding) == [
        check.Citation("11", "Rønnestad", "2011"), check.Citation("12", "Hopkins", "2001"),
        check.Citation("13", "Barnes", "2019"), check.Citation("14", None, None)]


@pytest.mark.parametrize(("author", "year", "real", "same"), [
    ("Ronnestad", "2011", "Rønnestad", True),  # an accent is no other name
    ("Frandsen", "2010", "Schuster Brandt Frandsen", True),  # part of a long surname
    ("Dall'Agnol", "2011", "Dall' Agnol", True),
    ("Rønnestad", "2012", "Rønnestad", True),  # the online year and the issue's differ
    ("Rønnestad", "2013", "Rønnestad", False),
    ("Hansen", "2011", "Rønnestad", False),
    (None, None, "Rønnestad", True),  # a bare PMID names nobody
])
def test_a_record_is_the_paper_named_when_its_author_and_its_year_are(author, year, real, same):
    assert check.names_paper(check.Citation("1", author, year), _paper(author=real)) is same


def test_the_numbers_in_no_cited_abstract_are_named_but_not_a_citations_year_or_pmid():
    finding = "**Weak.** 12 cyclists rode 5.0 % faster, 7 % after 1,000 km (Rønnestad 2011, PMID 11)."
    assert check.unread_numbers(finding, [_paper()]) == ["7", "1000"]


def _cached(folder, *papers: check.Paper) -> None:
    for paper in papers:
        (folder / f"{paper.pmid}.json").write_text(json.dumps(paper.__dict__), encoding="utf-8")


def test_a_wrong_or_retracted_paper_is_counted_and_a_right_one_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "_ask", lambda pmids: [])  # PubMed knows none of what the cache lacks
    _cached(tmp_path, _paper(pmid="11"), _paper(pmid="12", author="Hansen"),
            _paper(pmid="13", types=("Journal Article", "Retracted Publication")))
    theme = tmp_path / "theme.md"
    head = "# Theme\n\nReviewed: 2026-12-10. Scope.\n\n## Findings\n\n"
    theme.write_text(head + "- **Weak.** Twelve were faster (Rønnestad 2011, PMID 11).\n", encoding="utf-8")
    lines, wrong = check.report(theme, tmp_path)
    assert wrong == 0 and not [line for line in lines if "WRONG" in line or "RULE" in line]
    wrong_ones = "".join(f"- **Weak.** Twelve were faster (Rønnestad 2011, PMID {n}).\n" for n in (12, 13, 14))
    theme.write_text(head + wrong_ones, encoding="utf-8")
    lines, wrong = check.report(theme, tmp_path)
    assert wrong == 3
    assert [word for word in ("PubMed has Hansen", "Retracted Publication", "PMID 14 is not in PubMed")
            if not any(word in line for line in lines)] == []
