"""The ``product-map`` guard: the product wiki (`wiki/product/`) keeps its page format.

The guard is green on the real tree and red on a scratch copy that breaks one rule, each failure
naming its file, its field and its fix. A `verified:` ref that does not resolve is a warning and
never fails it (the owner's decision D-c, 2026-11-15). The computed verification (verified, partly,
unverified, no criteria) is proved here too.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import gate, product_map
from scripts.productmap import schema
from scripts.productmap.check import load_map

WIKI = "wiki/product"
PROBE_TEST = "tests/traen/test_productmap_probe.py"
PROBE_SOURCE = (
    "def test_alpha():\n    pass\n\n\n"
    "class TestBeta:\n    def test_gamma(self):\n        pass\n"
)


def _page(
    *, summary: str = "Does one thing.", intent: str = "active", built: str = "done", extra: str = "",
    title: str = "A page", body: str = "It works like this.", sections: str = "",
) -> str:
    return (
        f"---\nsummary: {summary}\nintent: {intent}\nbuilt: {built}\n{extra}---\n\n"
        f"# {title}\n\n{body}\n{sections}"
    )


def _plant(tree: Path, folder: str, text: str, name: str = "README.md") -> Path:
    path = tree / WIKI / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _fails(*needles: str) -> str:
    result = product_map.check_product_map()
    assert not result.ok, f"the planted offender passed:\n{result.detail}"
    for needle in needles:
        assert needle in result.detail, (needle, result.detail)
    return result.detail


def _passes() -> str:
    result = product_map.check_product_map()
    assert result.ok, result.detail
    return result.detail


def _report(tree: Path) -> schema.MapReport:
    return load_map(tree, tree / WIKI, set(gate.CHECKS))


# ── the real tree, and a valid plant ────────────────────────────────────────────────────────


def test_the_real_tree_passes():
    result = product_map.check_product_map()
    assert result.ok, result.detail
    assert result.detail.splitlines()[-1].startswith("product map: ")


def test_the_three_sample_formats_parse_and_pass(scratch_tree):
    """The approved samples' shapes: wrapped criteria, an indented verified: line, prose under Works when."""
    (scratch_tree / PROBE_TEST).write_text(PROBE_SOURCE, encoding="utf-8")
    # zz- IDs: no outline uses them, so the real pages P2 to P5 add never collide with these plants.
    _plant(scratch_tree, "data/zz-load", _page(
        title="Load", body="Every activity gets one load number.\nWrapped across\nlines.",
        sections="\n## Works when\n\n- AC-1: WHEN an activity has no usable pace THEN it still gets a load\n"
                 "  from its duration, named as such.\n- AC-2: WHEN a load is shown THEN it says what it was\n"
                 "  scored from.\n"))
    _plant(scratch_tree, "data/zz-load/zz-swim-load", _page(
        title="Swim load", extra="depends_on: [zz-load]\n",
        sections=f"\n## Works when\n\n- AC-1: WHEN a swim has only totals THEN it takes the largest estimate.\n"
                 f"  verified: {PROBE_TEST}::test_alpha\n- AC-2: WHEN there is no CSS THEN the flat rate.\n"))
    _plant(scratch_tree, "plan/zz-macroplan", _page(
        title="Macroplan", intent="proposed", built="none",
        sections="\n## Open questions\n\n- Where does the macroplan live: in traen, in the notes, or\n"
                 "  both?\n- Who changes it?\n\n## Works when\n\nNone yet: the open questions come first.\n"))
    _passes()
    report = _report(scratch_tree)
    pages = {p.id: p for p in report.pages}
    load, swim, macro = pages["zz-load"], pages["zz-swim-load"], pages["zz-macroplan"]
    assert [c.id for c in load.criteria] == ["AC-1", "AC-2"]
    assert load.criteria[0].text == (
        "WHEN an activity has no usable pace THEN it still gets a load from its duration, named as such.")
    assert swim.criteria[0].refs == [f"{PROBE_TEST}::test_alpha"]
    assert macro.questions[0] == "Where does the macroplan live: in traen, in the notes, or both?"
    assert macro.criteria == [] and macro.criteria_note.startswith("None yet")
    assert swim.parent == "zz-load" and load.children == ["zz-swim-load"]


# ── front matter ────────────────────────────────────────────────────────────────────────────


def test_a_page_without_front_matter_fails(scratch_tree):
    _plant(scratch_tree, "data/x", "# X\n\nBody.\n")
    _fails("data/x/README.md", "does not open with front matter", "add it between two '---' lines")


def test_malformed_front_matter_fails_and_says_to_quote(scratch_tree):
    _plant(scratch_tree, "data/x", _page(summary="Reads: the numbers: all of them"))
    _fails("data/x/README.md (front matter)", "is not valid YAML", "quote the value")


def test_an_unknown_key_fails_with_a_suggestion(scratch_tree):
    _plant(scratch_tree, "data/x", _page(extra="depend_on: [data]\n"))
    _fails("(depend_on)", "unknown key 'depend_on'", "did you mean 'depends_on'")


def test_a_missing_key_fails(scratch_tree):
    _plant(scratch_tree, "data/x", "---\nintent: active\nbuilt: done\n---\n\n# X\n\nBody.\n")
    _fails("(summary)", "required key 'summary' is missing")


def test_a_bad_value_fails_with_a_suggestion(scratch_tree):
    _plant(scratch_tree, "data/x", _page(intent="activ"))
    _fails("(intent)", "'activ' is not one of", "did you mean 'active'")


def test_a_list_written_as_a_scalar_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(extra="depends_on: data\n"))
    _fails("(depends_on)", "is not a list", "depends_on: [a, b]")


# ── title and sections ──────────────────────────────────────────────────────────────────────


def test_a_missing_title_fails(scratch_tree):
    _plant(scratch_tree, "data/x", "---\nsummary: S.\nintent: active\nbuilt: done\n---\n\nBody first.\n")
    _fails("(title)", "has no '# ' title", "add '# <Title>'")


def test_a_second_title_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(body="Body.\n\n# Another"))
    _fails("(title)", "a second '# ' title")


def test_an_unknown_section_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Notes\n\nMore.\n"))
    _fails("(## Notes)", "unknown section '## Notes'", "the sections are '## Open questions', '## Works when'")


def test_sections_out_of_order_fail(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- AC-1: WHEN a THEN b.\n\n"
                                                  "## Open questions\n\n- Q?\n"))
    _fails("(## Open questions)", "out of order")


def test_a_deeper_heading_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(body="Body.\n\n### Detail\n\nMore."))
    _fails("(### Detail)", "split it into child pages")


def test_a_question_that_is_not_a_bullet_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Open questions\n\nWhere does it live?\n"))
    _fails("(## Open questions)", "write each question as '- …'")


def test_a_bullet_that_is_not_a_criterion_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- it works\n"))
    _fails("(## Works when)", "'- AC-n: WHEN … THEN …'")


def test_a_duplicate_criterion_id_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- AC-1: WHEN a THEN b.\n"
                                                  "- AC-1: WHEN c THEN d.\n"))
    _fails("(AC-1)", "AC-1 is used twice")


def test_text_beside_criteria_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- AC-1: WHEN a THEN b.\n\nAlso this.\n"))
    _fails("(## Works when)", "move the text into the body")


# ── IDs and the folder tree ─────────────────────────────────────────────────────────────────


def test_a_duplicate_id_fails(scratch_tree):
    _plant(scratch_tree, "data/zz-dup", _page())
    _plant(scratch_tree, "ui/zz-dup", _page())
    _fails("page ID 'zz-dup' is also wiki/product/data/zz-dup", "rename one folder")


@pytest.mark.parametrize("folder", ["ZzBad", "zz_bad", "zz--bad", "-zzbad", "z" * 41])
def test_an_id_outside_the_rule_fails(scratch_tree, folder):
    _plant(scratch_tree, f"data/{folder}", _page())
    _fails(f"page ID '{folder}'", "rename the folder")


def test_a_non_page_file_in_a_page_folder_fails(scratch_tree):
    _plant(scratch_tree, "data", "Some notes.\n", name="notes.md")
    _fails("wiki/product/data/notes.md", "a page folder holds only README.md and child page folders")


def test_a_folder_without_a_page_fails(scratch_tree):
    _plant(scratch_tree, "data/orphan/child", _page())
    _fails("wiki/product/data/orphan", "has no README.md")


def test_an_underscore_folder_below_the_root_fails(scratch_tree):
    _plant(scratch_tree, "data/_drafts", _page())
    _fails("wiki/product/data/_drafts", "underscore folders live only at the wiki's root")


def test_the_root_keeps_its_guide_and_ignores_the_build(scratch_tree):
    _plant(scratch_tree, "", "# Guide\n", name="GUIDE.md")
    _plant(scratch_tree, "_build", "<html></html>\n", name="map.html")
    _passes()


def test_an_unknown_root_entry_fails(scratch_tree):
    _plant(scratch_tree, "_archive", _page())
    _fails("wiki/product/_archive", "the wiki's root holds")


@pytest.mark.parametrize("folder", ["_decisions/DEC-901-one-load", "_experiments/EXP-901-load-check"])
def test_the_wiki_keeps_no_decision_or_experiment_pages(scratch_tree, folder):
    """A decision is a row of `wiki/decisions.md` (`GUIDE.md`): a register folder is no part of the wiki."""
    _plant(scratch_tree, folder, _page())
    _fails(f"wiki/product/{folder.split('/')[0]}", "the wiki's root holds only README.md, GUIDE.md, _build and "
           "page folders")


# ── references ──────────────────────────────────────────────────────────────────────────────


def test_an_unresolved_depends_on_fails_with_a_suggestion(scratch_tree):
    _plant(scratch_tree, "data/x", _page(extra="depends_on: [dta]\n"))
    _fails("(depends_on)", "'dta' is no page", "did you mean 'data'")


def test_a_page_that_depends_on_itself_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(extra="depends_on: [x]\n"))
    _fails("(depends_on)", "names the page itself")


def test_a_decided_by_is_an_unknown_key(scratch_tree):
    _plant(scratch_tree, "data/x", _page(extra="decided_by: [D1]\n"))
    _fails("(decided_by)", "unknown key 'decided_by'", "the keys are summary, intent, built, depends_on")


def test_a_relative_link_that_does_not_resolve_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(body="See [the purpose](../nowhere.md)."))
    _fails("(link, line 9)", "'../nowhere.md' is not a file", "relative to this page's folder")


def test_a_link_to_a_folder_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(body="See [data](../)."))
    _fails("'../' is not a file")


def test_links_that_resolve_pass(scratch_tree):
    _plant(scratch_tree, "data/x", _page(
        body="See [the purpose](../../../purpose.md#problem), [Data](../README.md) and [a site](https://example.org)."))
    _passes()


@pytest.mark.parametrize("text", ["the sync in traen/sync/garmin.py", "see run.sh", "web/src/App.svelte",
                                  "the jobs.tf slot", "[ci](../../../../.github/workflows/checks.yml)"])
def test_a_code_path_in_a_page_fails(scratch_tree, text):
    _plant(scratch_tree, "data/x", _page(body=f"It is {text}."))
    _fails("(text, line 9)", "pages describe behaviour, not code")


def test_a_code_path_in_the_front_matter_fails(scratch_tree):
    _plant(scratch_tree, "data/x", _page(summary="Mirrors manual.py"))
    _fails("(text, line 2)", "pages describe behaviour, not code")


def test_a_code_path_on_a_verified_line_passes(scratch_tree):
    (scratch_tree / PROBE_TEST).write_text(PROBE_SOURCE, encoding="utf-8")
    _plant(scratch_tree, "data/x", _page(
        sections=f"\n## Works when\n\n- AC-1: WHEN a THEN b.\n  verified: {PROBE_TEST}::test_alpha\n"))
    _passes()


# ── caps ────────────────────────────────────────────────────────────────────────────────────


def test_the_summary_cap(scratch_tree):
    cap = schema.SUMMARY_CAP_CHARS
    _plant(scratch_tree, "data/x", _page(summary="s" * cap))
    _passes()
    _plant(scratch_tree, "data/x", _page(summary="s" * (cap + 1)))
    _fails("(summary)", f"summary is {cap + 1} of {cap} characters", "shorten it")


def test_the_body_cap_counts_collapsed_text_without_link_targets(scratch_tree):
    cap = schema.BODY_CAP_CHARS
    link = "[the purpose](../../../purpose.md)"  # counts as "[the purpose]", 13 characters
    filler = "word " * ((cap - 13) // 5)
    body = (filler + "x" * (cap - 13 - len(filler)) + link)
    _plant(scratch_tree, "data/x", _page(body=body.replace(" ", "\n  ", 3)))
    _passes()
    _plant(scratch_tree, "data/x", _page(body="b" * 1140))
    _fails("(body)", "body is 1,140 of 800 characters: split it into child pages")


def test_the_criteria_count_cap(scratch_tree):
    lines = "".join(f"- AC-{n}: WHEN {n} THEN ok.\n" for n in range(1, schema.CRITERIA_CAP + 2))
    _plant(scratch_tree, "data/x", _page(sections=f"\n## Works when\n\n{lines}"))
    _fails("(## Works when)", f"{schema.CRITERIA_CAP + 1} of {schema.CRITERIA_CAP} criteria")


def test_the_criterion_length_cap(scratch_tree):
    text = "WHEN " + "a" * (schema.CRITERION_CAP_CHARS - 5)
    _plant(scratch_tree, "data/x", _page(sections=f"\n## Works when\n\n- AC-1: {text}\n"))
    _passes()
    _plant(scratch_tree, "data/x", _page(sections=f"\n## Works when\n\n- AC-1: {text}a\n"))
    _fails("(AC-1)", f"AC-1 is {schema.CRITERION_CAP_CHARS + 1} of {schema.CRITERION_CAP_CHARS} characters")


def test_the_question_caps(scratch_tree):
    many = "".join(f"- Question {n}?\n" for n in range(schema.QUESTIONS_CAP + 1))
    _plant(scratch_tree, "data/x", _page(sections=f"\n## Open questions\n\n{many}"))
    _fails("(## Open questions)", f"{schema.QUESTIONS_CAP + 1} of {schema.QUESTIONS_CAP} questions")
    long = "q" * (schema.QUESTION_CAP_CHARS + 1)
    _plant(scratch_tree, "data/x", _page(sections=f"\n## Open questions\n\n- {long}\n"))
    _fails("(## Open questions)", f"question 1 is {schema.QUESTION_CAP_CHARS + 1} of {schema.QUESTION_CAP_CHARS}")


# ── intent ──────────────────────────────────────────────────────────────────────────────────


def test_a_dropped_page_with_a_live_child_fails(scratch_tree):
    _plant(scratch_tree, "plan/zz-old", _page(intent="dropped", built="none"))
    _plant(scratch_tree, "plan/zz-old/zz-part", _page(intent="planned", built="none"))
    _fails("wiki/product/plan/zz-old/zz-part/README.md (intent)", "its parent 'zz-old' is dropped",
           "set intent: dropped")


def test_a_dropped_page_with_dropped_children_passes(scratch_tree):
    _plant(scratch_tree, "plan/zz-old", _page(intent="dropped", built="none"))
    _plant(scratch_tree, "plan/zz-old/zz-part", _page(intent="dropped", built="none"))
    _passes()


# ── verified: warnings, never errors, and the computed state ────────────────────────────────


def test_a_broken_verified_ref_is_a_warning(scratch_tree):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- AC-1: WHEN a THEN b.\n"
                                                  "  verified: tests/traen/test_nothing_here.py::test_x, prodct-map\n"))
    detail = _passes()
    assert "WARNING wiki/product/data/x/README.md (AC-1)" in detail
    assert "'tests/traen/test_nothing_here.py::test_x' does not resolve" in detail
    assert "did you mean 'product-map'" in detail


def test_verification_is_computed(scratch_tree):
    (scratch_tree / PROBE_TEST).write_text(PROBE_SOURCE, encoding="utf-8")
    good = [f"{PROBE_TEST}::test_alpha", f"{PROBE_TEST}::TestBeta::test_gamma", f"{PROBE_TEST}::test_alpha[x-1]",
            "product-map"]
    bad = f"{PROBE_TEST}::test_missing"

    def works(*refs: str | None) -> str:
        lines = []
        for n, ref in enumerate(refs, 1):
            lines.append(f"- AC-{n}: WHEN {n} THEN ok.\n" + (f"  verified: {ref}\n" if ref else ""))
        return "\n## Works when\n\n" + "".join(lines)

    _plant(scratch_tree, "data/zz-all", _page(sections=works(*good)))
    _plant(scratch_tree, "data/zz-some", _page(sections=works(good[0], None)))
    _plant(scratch_tree, "data/zz-broken", _page(sections=works(f"{good[0]}, {bad}")))
    _plant(scratch_tree, "data/zz-none", _page(sections=works(None, bad)))
    _plant(scratch_tree, "data/zz-empty", _page())
    report = _report(scratch_tree)
    assert not report.errors, [p.render() for p in report.errors]
    v = report.verification
    assert v["zz-all"] is schema.Verification.VERIFIED
    assert v["zz-some"] is schema.Verification.PARTLY
    assert v["zz-broken"] is schema.Verification.UNVERIFIED  # one broken ref unproves its criterion
    assert v["zz-none"] is schema.Verification.UNVERIFIED
    assert v["zz-empty"] is schema.Verification.NO_CRITERIA
    assert report.refs[bad] is False and report.refs["product-map"] is True

