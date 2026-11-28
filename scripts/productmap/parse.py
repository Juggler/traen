"""One page file read into a `Page`, with the problems that file alone shows.

The front matter, the title, the sections and their order, the bullets and criteria, every cap
(`schema.py`), the relative links and the code-path rule are all decided from the file itself; what
needs the whole tree (IDs, references, verification) is `check.py`'s.
"""

from __future__ import annotations

import difflib
import os
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote

import yaml
from pydantic import ValidationError

from scripts.productmap import schema
from scripts.productmap.schema import Criterion, Page, Problem, Severity

#: A Markdown link; the label may wrap across lines, the target may not.
LINK = re.compile(r"\[(?P<label>[^\]]*)\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\)")
#: A file path ending in a code extension: `traen/x.py`, `run.sh`, `../jobs.tf`.
CODE_PATH = re.compile(
    r"(?<![\w-])[\w./-]*[\w-](?:" + "|".join(re.escape(ext) for ext in schema.CODE_EXTENSIONS) + r")(?![\w-])"
)
CRITERION_LINE = re.compile(r"^[-*] (?P<id>AC-\d+):\s*(?P<text>.*)$")
BULLET = re.compile(r"^[-*]\s+(?P<text>.*)$")
HEADING = re.compile(r"^(?P<hashes>#{2,6})\s+(?P<name>.*?)\s*#*\s*$")
SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
VERIFIED = "verified:"

#: The sections a page may hold, in their order.
SECTIONS = (schema.OPEN_QUESTIONS, schema.WORKS_WHEN)


def collapse(text: str) -> str:
    """Runs of whitespace as one space, ends trimmed: the form every cap counts."""
    return " ".join(text.split())


def counted(text: str) -> int:
    """The characters a cap counts: whitespace collapsed, Markdown link targets dropped."""
    return len(collapse(LINK.sub(lambda m: f"[{m['label']}]", text)))


def suggest(value: str, choices: Iterable[str]) -> str:
    """`did you mean 'x'?` for the closest choice, or the empty string."""
    close = difflib.get_close_matches(value, sorted(choices), n=1, cutoff=0.6)
    return f"did you mean {close[0]!r}?" if close else ""


def resolve_link(target: str, page_dir: Path, root: Path) -> Path | None:
    """The file a relative link points at (fragment and query dropped), or None when it leaves `root`."""
    path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
    base = root if path_part.startswith("/") else page_dir
    candidate = Path(os.path.normpath(base / path_part.lstrip("/")))
    return candidate if candidate.is_relative_to(root) else None


class _File:
    """The problems found in one file."""

    def __init__(self, rel: str) -> None:
        self.rel = rel
        self.problems: list[Problem] = []

    def error(self, field: str, message: str, fix: str) -> None:
        self.problems.append(Problem(severity=Severity.ERROR, file=self.rel, field=field, message=message, fix=fix))


def _cap(sink: _File, field: str, what: str, text: str, cap: int, fix: str) -> None:
    n = counted(text)
    if n > cap:
        sink.error(field, f"{what} is {n:,} of {cap:,} characters", fix)


def _front_matter_problems(sink: _File, exc: ValidationError, model: type) -> None:
    """Pydantic's errors, said as the file, the key and the fix."""
    keys = list(model.model_fields)
    for err in exc.errors():
        loc = err["loc"]
        key = str(loc[0]) if loc else "front matter"
        kind, value = err["type"], err.get("input")
        if kind == "extra_forbidden":
            hint = suggest(key, keys)
            sink.error(key, f"unknown key {key!r}", f"the keys are {', '.join(keys)}" + (f"; {hint}" if hint else ""))
        elif kind == "missing":
            sink.error(key, f"required key {key!r} is missing", f"add '{key}: …' to the front matter")
        elif kind == "enum":
            values = [member.value for member in model.model_fields[key].annotation]
            sink.error(key, f"{key} {value!r} is not one of {', '.join(values)}",
                       suggest(str(value), values) or f"use one of {', '.join(values)}")
        elif kind == "list_type":
            sink.error(key, f"{key} is not a list", f"write it as a list: {key}: [a, b]")
        elif kind == "string_type":
            where = f"{key} item {int(loc[1]) + 1}" if len(loc) > 1 else key
            sink.error(key, f"{where} is not text", "write it as plain text, quoted if it holds ': '")
        else:
            sink.error(key, f"{key} is invalid ({err['msg']})", f"correct {key}")


def _bullets(sink: _File, rows: list[tuple[int, str]], field: str) -> list[str]:
    items: list[str] = []
    for n, line in rows:
        if not line.strip():
            continue
        if match := BULLET.match(line):
            items.append(match["text"])
        elif line[:1] in (" ", "\t") and items:
            items[-1] += " " + line.strip()
        else:
            sink.error(field, f"line {n} is not a bullet", "write each question as '- …'")
    return [collapse(item) for item in items]


def _criteria(sink: _File, rows: list[tuple[int, str]], field: str) -> tuple[list[Criterion], str]:
    """The criteria of `## Works when`, and its text when it holds no criterion."""
    criteria: list[Criterion] = []
    has_refs: list[bool] = []
    prose: list[str] = []
    for n, line in rows:
        stripped = line.strip()
        if not stripped:
            continue
        if match := CRITERION_LINE.match(line):
            criteria.append(Criterion(id=match["id"], text=match["text"], line=n))
            has_refs.append(False)
        elif BULLET.match(line):
            sink.error(field, f"line {n} is not a criterion", "write each criterion as '- AC-n: WHEN … THEN …'")
        elif line[:1] in (" ", "\t") and criteria:
            criterion = criteria[-1]
            if stripped.startswith(VERIFIED):
                if has_refs[-1]:
                    sink.error(criterion.id, f"a second verified: line (line {n})",
                               "put every ref on one verified: line, separated by commas")
                refs = [ref.strip() for ref in stripped[len(VERIFIED):].split(",") if ref.strip()]
                if not refs:
                    sink.error(criterion.id, "the verified: line names no ref",
                               "name a pytest node ID or a harness check ID, or remove the line")
                criterion.refs += refs
                has_refs[-1] = True
            elif has_refs[-1]:
                sink.error(criterion.id, f"text after the verified: line (line {n})",
                           "put the whole statement before the verified: line")
            else:
                criterion.text += " " + stripped
        elif stripped.startswith(VERIFIED):
            sink.error(field, f"the verified: line on line {n} is not under a criterion",
                       "indent it by two spaces under its criterion")
        else:
            prose.append(stripped)
    if prose and criteria:
        sink.error(field, "the section mixes text and criteria", "move the text into the body")
    seen: set[str] = set()
    for criterion in criteria:
        criterion.text = collapse(criterion.text)
        if criterion.id in seen:
            sink.error(criterion.id, f"{criterion.id} is used twice on this page", "give each criterion its own number")
        seen.add(criterion.id)
    return criteria, ("" if criteria else "\n".join(prose))


def parse_page(path: Path, root: Path, page_id: str) -> tuple[Page, list[Problem]]:
    """Read one page's `README.md`; `root` is the repository root links resolve inside."""
    rel = path.relative_to(root).as_posix()
    sink = _File(rel)
    page = Page(id=page_id, file=rel)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        sink.error("file", "the file is not UTF-8", "save it as UTF-8")
        return page, sink.problems
    lines = text.split("\n")

    body_start = 0
    if not lines or lines[0].strip() != "---":
        sink.error("front matter", "the page does not open with front matter",
                   "add it between two '---' lines at the top")
    else:
        close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if close is None:
            sink.error("front matter", "the front matter has no closing '---' line", "end it with a line of '---'")
            return page, sink.problems
        body_start = close + 1
        _read_front_matter(sink, page, "\n".join(lines[1:close]))

    _read_body(sink, page, lines, body_start)
    _code_paths(sink, lines)
    _links(sink, lines, body_start, path.parent, root)
    return page, sink.problems


def _read_front_matter(sink: _File, page: Page, raw: str) -> None:
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 2 if mark is not None else 2
        sink.error("front matter", f"the front matter is not valid YAML (line {line})",
                   "quote the value that holds ': ' or starts with a special character, e.g. summary: \"…\"")
        return
    if data is None:
        data = {}
    if not isinstance(data, dict):
        sink.error("front matter", "the front matter is not a set of 'key: value' lines", "write one key per line")
        return
    try:
        front = schema.PageFrontMatter.model_validate(data)
    except ValidationError as exc:
        _front_matter_problems(sink, exc, schema.PageFrontMatter)
        return
    page.valid_front_matter = True
    for key, value in front:
        setattr(page, key, value)
    _cap(sink, "summary", "summary", page.summary, schema.SUMMARY_CAP_CHARS,
         "shorten it; the detail belongs in the body")


def _read_body(sink: _File, page: Page, lines: list[str], start: int) -> None:
    rows = [(start + i + 1, line) for i, line in enumerate(lines[start:])]
    first = next((i for i, (_, line) in enumerate(rows) if line.strip()), None)
    if first is None or not rows[first][1].startswith("# "):
        sink.error("title", "the page has no '# ' title", "add '# <Title>' as the first line after the front matter")
        begin = first if first is not None else len(rows)
    else:
        page.title = rows[first][1][2:].strip()
        if not page.title:
            sink.error("title", "the '# ' title is empty", "write the page's name after '# '")
        begin = first + 1

    sections: dict[str | None, list[tuple[int, str]]] = {None: []}
    current: str | None = None
    order = -1
    skipping = False
    for n, line in rows[begin:]:
        if line.startswith("# ") or line.strip() == "#":
            sink.error("title", f"a second '# ' title on line {n}", "a page has one title: make it a child page")
            continue
        if heading := HEADING.match(line):
            level, name = len(heading["hashes"]), heading["name"]
            field = f"{heading['hashes']} {name}"
            if level > 2:
                sink.error(field, f"a heading below '## ' on line {n}",
                           "headings below '## ' are not part of a page: split it into child pages")
                continue
            if name not in SECTIONS:
                sink.error(field, f"unknown section '## {name}'",
                           f"the sections are {', '.join(repr('## ' + a) for a in SECTIONS)}, in that order; put "
                           "other text in the body or a child page")
                skipping = True
                continue
            skipping = False
            if name in sections:
                sink.error(field, f"'## {name}' appears twice", "merge the two into one section")
            elif SECTIONS.index(name) < order:
                sink.error(field, f"'## {name}' is out of order",
                           f"the sections go in this order: {', '.join(repr('## ' + a) for a in SECTIONS)}")
            order = max(order, SECTIONS.index(name))
            current = name
            sections.setdefault(name, [])
            continue
        if not skipping:
            sections.setdefault(current, []).append((n, line))

    page.body = "\n".join(line for _, line in sections[None]).strip()
    _cap(sink, "body", "body", page.body, schema.BODY_CAP_CHARS, "split it into child pages")
    _page_sections(sink, page, sections)


def _page_sections(sink: _File, page: Page, sections: dict[str | None, list[tuple[int, str]]]) -> None:
    questions_field = f"## {schema.OPEN_QUESTIONS}"
    page.questions = _bullets(sink, sections.get(schema.OPEN_QUESTIONS, []), questions_field)
    if len(page.questions) > schema.QUESTIONS_CAP:
        sink.error(questions_field, f"the section holds {len(page.questions)} of {schema.QUESTIONS_CAP} questions",
                   "answer some, or split the page into child pages")
    for i, question in enumerate(page.questions, 1):
        _cap(sink, questions_field, f"question {i}", question, schema.QUESTION_CAP_CHARS, "shorten it")

    works_field = f"## {schema.WORKS_WHEN}"
    page.criteria, page.criteria_note = _criteria(sink, sections.get(schema.WORKS_WHEN, []), works_field)
    if len(page.criteria) > schema.CRITERIA_CAP:
        sink.error(works_field, f"the section holds {len(page.criteria)} of {schema.CRITERIA_CAP} criteria",
                   "split the page into child pages, or merge criteria")
    for criterion in page.criteria:
        _cap(sink, criterion.id, criterion.id, criterion.text, schema.CRITERION_CAP_CHARS,
             "shorten it, or split it into two criteria")


def _code_paths(sink: _File, lines: list[str]) -> None:
    for n, line in enumerate(lines, 1):
        if line.strip().startswith(VERIFIED):
            continue
        for match in CODE_PATH.finditer(line):
            sink.error(f"text, line {n}", f"it names the code file {match.group(0)!r}",
                       "pages describe behaviour, not code: say what the function does, and name the test that "
                       "proves it on a verified: line")


def _links(sink: _File, lines: list[str], start: int, page_dir: Path, root: Path) -> None:
    text = "\n".join(lines[start:])
    for match in LINK.finditer(text):
        target = match["target"]
        if SCHEME.match(target) or target.startswith("#"):
            continue
        n = start + 1 + text.count("\n", 0, match.start("target"))
        resolved = resolve_link(target, page_dir, root)
        if resolved is None or not resolved.is_file():
            shown = target.split("#", 1)[0].split("?", 1)[0]
            sink.error(f"link, line {n}", f"the link target {shown!r} is not a file",
                       "fix the path: it is relative to this page's folder")
