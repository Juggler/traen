"""The product wiki's page format as Pydantic models, and its caps, said once here.

A page is a folder under `wiki/product/` holding `README.md`: front matter (YAML between two `---`
lines), a single `# ` title, a body, then optionally `## Open questions` and `## Works when`, in that
order. The folder name is the page's ID, the folder above is its parent, and its non-underscore
sub-folders are its children. `check.py` enforces this file; `wiki/product/GUIDE.md` points authors
here for the caps.

Every cap counts the characters of whitespace-collapsed text (a run of spaces and line breaks is one
character), so re-wrapping a paragraph never changes a count, and Markdown link targets are not
counted, so linking is free.
"""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, StrictStr

SUMMARY_CAP_CHARS = 120
BODY_CAP_CHARS = 800
CRITERIA_CAP = 6
CRITERION_CAP_CHARS = 200
QUESTIONS_CAP = 6
QUESTION_CAP_CHARS = 200
PAGE_ID_CAP_CHARS = 40

PAGE_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

#: A page names no file with one of these extensions outside a `verified:` line.
CODE_EXTENSIONS = (".py", ".ts", ".js", ".svelte", ".sql", ".sh", ".tf", ".yml", ".yaml", ".toml")

PAGE_FILE = "README.md"
GUIDE_FILE = "GUIDE.md"
BUILD_DIR = "_build"
#: What the wiki's root folder may hold besides its own page and its child pages.
ROOT_EXTRAS = (GUIDE_FILE, BUILD_DIR)

OPEN_QUESTIONS = "Open questions"
WORKS_WHEN = "Works when"


class Intent(StrEnum):
    """What the owner wants of a function."""

    PROPOSED = "proposed"
    PLANNED = "planned"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    DROPPED = "dropped"


class Built(StrEnum):
    """How far a function exists in traen today."""

    NONE = "none"
    PARTIAL = "partial"
    DONE = "done"


class Verification(StrEnum):
    """Computed for a page, never written: how many of its criteria a resolving ref proves."""

    VERIFIED = "verified"
    PARTLY = "partly"
    UNVERIFIED = "unverified"
    NO_CRITERIA = "no criteria"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class PageFrontMatter(BaseModel):
    """The front matter of a product page; any other key is an error."""

    model_config = ConfigDict(extra="forbid")

    summary: StrictStr = Field(
        min_length=1,
        description=f"One line on what the function does, at most {SUMMARY_CAP_CHARS} characters.",
    )
    intent: Intent = Field(
        description="What the owner wants: proposed (an idea), planned (decided, not started), active (part of "
        "traen), deprecated (on its way out) or dropped (decided against; every child is dropped too).",
    )
    built: Built = Field(description="How far it exists in traen today: none, partial or done.")
    depends_on: list[StrictStr] = Field(
        default_factory=list,
        description="IDs of the pages this function needs; the viewer derives the inverse, 'needed by'.",
    )


class Problem(BaseModel):
    """One finding of the check: an error fails it, a warning only reports."""

    severity: Severity
    file: str = Field(description="The file, relative to the repository root, in posix form.")
    field: str = Field(description="The part of the file at fault: a front-matter key, a section or a line.")
    message: str = Field(description="What is wrong.")
    fix: str = Field(description="What to do about it.")

    def render(self) -> str:
        return f"{self.severity.value.upper()} {self.file} ({self.field}): {self.message}: {self.fix}"


class Criterion(BaseModel):
    """One `- AC-n: …` line of `## Works when`, with the refs on its `verified:` line."""

    id: str = Field(description="AC-n, unique on its page.")
    text: str = Field(description="The statement, whitespace collapsed; new ones read WHEN … THEN ….")
    refs: list[str] = Field(default_factory=list, description="Pytest node IDs or harness check IDs.")
    line: int = Field(description="The criterion's line in its file, 1-based.")


class Page(BaseModel):
    """One parsed page."""

    id: str
    file: str = Field(description="Its README.md, relative to the repository root.")
    parent: str | None = Field(default=None, description="The parent page's ID; None for the root.")
    children: list[str] = Field(default_factory=list, description="Child page IDs, in display order.")
    title: str = ""
    body: str = ""
    summary: str = ""
    intent: Intent | None = None
    built: Built | None = None
    depends_on: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    criteria: list[Criterion] = Field(default_factory=list)
    criteria_note: str = Field(default="", description="Text under `## Works when` on a page with no criteria.")
    valid_front_matter: bool = Field(default=False, description="False when the front matter did not parse.")


class RefState(BaseModel):
    ref: str
    resolved: bool


class MapReport(BaseModel):
    """Everything `check` found: the pages, in tree order, and the problems."""

    pages: list[Page]
    problems: list[Problem]
    refs: dict[str, bool] = Field(default_factory=dict, description="Every `verified:` ref -> resolves.")
    verification: dict[str, Verification] = Field(default_factory=dict, description="Product page ID -> state.")

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.severity is Severity.WARNING]

    def summary_line(self) -> str:
        states = {state: sum(1 for v in self.verification.values() if v is state) for state in Verification}
        errors, warnings = len(self.errors), len(self.warnings)
        return (
            f"product map: {len(self.pages)} pages; {errors} error{'s' * (errors != 1)}, "
            f"{warnings} warning{'s' * (warnings != 1)}; {states[Verification.VERIFIED]} verified, "
            f"{states[Verification.PARTLY]} partly, {states[Verification.UNVERIFIED]} unverified, "
            f"{states[Verification.NO_CRITERIA]} with no criteria"
        )


# ── The viewer's bundle: what `build` embeds in map.html as JSON ──────────────────────────────


class BundleCriterion(BaseModel):
    id: str
    html: str = Field(description="The statement, rendered from the Markdown subset after escaping.")
    refs: list[RefState]
    verified: bool


class BundlePage(BaseModel):
    """One page as the viewer shows it. HTML fields are rendered at build time from escaped text."""

    id: str
    title: str
    summary: str
    file: str
    parent: str | None
    children: list[str]
    intent: Intent | None
    built: Built | None
    verification: Verification | None
    body_html: str
    questions_html: list[str]
    criteria: list[BundleCriterion]
    criteria_note_html: str
    depends_on: list[str]
    needed_by: list[str]


class Bundle(BaseModel):
    """The whole map: the root page's ID and every page, keyed by ID."""

    root: str
    pages: dict[str, BundlePage]
