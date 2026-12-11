"""The notebook's mechanics: investigations, the preregistration ledger, the private folder and the lab's checks.

`research/README.md` says how the lab works; this module enforces the parts a rule must hold for everyone:

- **An investigation** is a folder `research/investigations/<id>/` whose `README.md` opens with a front matter
  block (`---` lines around `key: value` lines) holding `REQUIRED_KEYS`; `status` is one of `STATUSES`. The id is
  `<UTC date>-<slug>`, so folders sort by when they began.
- **The ledger** (`research/ledger.jsonl`) is append-only, one JSON object a line, in the order things happened.
  A `prereg` line freezes a preregistration: the file's text, line endings normalised to LF, hashes to the
  recorded sha256 for ever after. An amendment is a new file, registered on its own; the old one stays as it was.
  A `confirm` line records one confirmatory run: the prereg it ran under, the command, the exit code and the
  sha256 of its output log. A confirmatory analysis runs once per name; a second run states why (`rerun_reason`),
  so a reviewer sees every look at the held-out data (re-running for a luckier result is the commonest way
  automated researchers cheated: Anthropic's AAR, 2026, 67 % of the 39 methods flagged).
- **The private folder** holds whatever may carry an athlete's numbers: confirmatory logs, exports, figures. It is
  `TRAEN_RESEARCH_PRIVATE` or `~/traen-research-private`, and never inside a git work tree (`private_root`).
- **A redaction** (`redact`) takes out of an investigation's file, a frozen prereg included, text the public
  repository must not show (a date tied to the athlete, one of their values) that slipped in. The original goes to
  the private folder, and a `redact` line records the text's hash before and after, so a frozen plan stays
  verifiable from the private copy while the repository shows the redacted text. The pilot's researchers wrote an
  athlete's dates into frozen preregs (research/sessions/2026-12-11-pilot.md): a freeze must not force a leak.
- **`research/` holds text the public repository can show** (`check_tree`): Markdown, code and configuration in
  `TEXT_SUFFIXES`, the ledger, the research environment's lock, each file under `MAX_FILE_BYTES`. Data, figures
  and archives never enter it, synthetic ones included: commit the generator and its seed instead. No text names a
  home folder (`/home/<name>`, `/Users/<name>`, `C:\\Users\\<name>`): on the owner's PC its second part is a person's
  name, so the ledger records a command free of local paths (`public_command`). Whether a number or a date is an
  athlete's own is a judgement no check makes: the researcher, the reviewer and the principal make it
  (research/README.md, "Data").

`check_all` is what the repository's gate runs (`scripts/harness/data_kept.py`, `research-lab`) and what
`python -m research.lab check` prints.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

#: The front matter every investigation's README.md opens with.
REQUIRED_KEYS = ("id", "question", "lens", "topic", "status", "data", "started")
#: open: work in progress. finding: a claim waiting for or past review. negative: the investigation ran and the
#: answer is no (a metric, method or assumption does not do what was hoped), recorded as a result. inconclusive:
#: the test ran and could not decide (too little power, a confound), with the test that could; two of the pilot's
#: three investigations ended there. refuted: a claim the review or a later test broke. abandoned: stopped before
#: an answer, with the reason in the log. promoted: a finding the owner took into traen's own process (WORKLOG
#: decision, science/evidence.md).
STATUSES = ("open", "finding", "negative", "inconclusive", "refuted", "abandoned", "promoted")
#: The data tiers an investigation may name (research/README.md, "Data").
DATA_TIERS = ("synthetic", "public", "athlete", "none")

#: What research/ may hold besides the two named files below: text the repository can show.
TEXT_SUFFIXES = (".md", ".py", ".toml", ".txt", ".sql")
LEDGER_NAME = "ledger.jsonl"
LOCK_NAME = "uv.lock"
#: A larger file is almost always output or data that belongs in the private folder.
MAX_FILE_BYTES = 200_000
#: Folders under research/ that tools make and git ignores.
SKIPPED_DIRS = {".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}

PRIVATE_ENV = "TRAEN_RESEARCH_PRIVATE"

#: An absolute path into a home folder; its second part is usually a person's name.
_HOME_PATH = re.compile(r"(?:/home/|/Users/|\b[A-Za-z]:(?:\\\\|\\|/)Users(?:\\\\|\\|/))[\w.-][^/\\\s\"'`]*")

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class LabError(Exception):
    """A refusal the command line prints as its one line."""


def research_dir(root: Path | None = None) -> Path:
    return (root or ROOT) / "research"


def investigations_dir(root: Path | None = None) -> Path:
    return research_dir(root) / "investigations"


def ledger_path(root: Path | None = None) -> Path:
    return research_dir(root) / LEDGER_NAME


def now_utc() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def text_sha256(path: Path) -> str:
    """The sha256 of a text file with CRLF and CR normalised to LF, so a Windows checkout hashes as Linux does."""
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def front_matter(readme: Path) -> dict[str, str] | None:
    """The `key: value` lines between a README's opening `---` and the next one; None when it has none."""
    lines = readme.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        if sep and key.strip():
            fields[key.strip()] = value.strip()
    return None


def iter_investigations(root: Path | None = None) -> Iterator[tuple[Path, dict[str, str] | None]]:
    folder = investigations_dir(root)
    if not folder.is_dir():
        return
    for path in sorted(p for p in folder.iterdir() if p.is_dir() and p.name not in SKIPPED_DIRS):
        readme = path / "README.md"
        yield path, front_matter(readme) if readme.is_file() else None


def read_ledger(root: Path | None = None) -> list[dict]:
    path = ledger_path(root)
    if not path.is_file():
        return []
    entries = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LabError(f"{LEDGER_NAME} line {number} is not JSON ({exc.msg})") from None
        if not isinstance(entry, dict):
            raise LabError(f"{LEDGER_NAME} line {number} is not an object")
        entry["_line"] = number
        entries.append(entry)
    return entries


def append_ledger(entry: dict, root: Path | None = None) -> None:
    path = ledger_path(root)
    line = json.dumps({"at": now_utc(), **entry}, ensure_ascii=False, sort_keys=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


def resolve_investigation(name: str, root: Path | None = None) -> Path:
    """An investigation folder from its id, or from a path to it."""
    candidate = Path(name)
    if candidate.is_dir() and (candidate / "README.md").is_file():
        return candidate.resolve()
    folder = investigations_dir(root) / name
    if folder.is_dir():
        return folder
    raise LabError(f"no investigation {name!r} under research/investigations/")


def private_root(environ: dict[str, str] | None = None) -> Path:
    """The private folder: `TRAEN_RESEARCH_PRIVATE`, else `~/traen-research-private`; refused inside a git work tree.

    Whatever may carry an athlete's numbers lives here (research/README.md, "Data"), so a folder that git could
    see is refused even when it is ignored: an ignore rule is one edit from a public commit."""
    env = os.environ if environ is None else environ
    raw = env.get(PRIVATE_ENV) or str(Path.home() / "traen-research-private")
    folder = Path(raw).expanduser().resolve()
    for parent in (folder, *folder.parents):
        if (parent / ".git").exists():
            raise LabError(f"{folder} lies inside the git work tree {parent}: athlete data never enters git; "
                           f"set {PRIVATE_ENV} to a folder outside every repository")
    return folder


def new_investigation(slug: str, *, lens: str, topic: str, question: str, data: str,
                      root: Path | None = None, today: dt.date | None = None) -> Path:
    if not _SLUG.match(slug):
        raise LabError(f"slug {slug!r}: lowercase words joined by hyphens")
    tiers = [t.strip() for t in data.split(",") if t.strip()]
    unknown = [t for t in tiers if t not in DATA_TIERS]
    if not tiers or unknown:
        raise LabError(f"data {data!r}: a comma list of {', '.join(DATA_TIERS)}")
    day = (today or dt.datetime.now(dt.UTC).date()).isoformat()
    ident = f"{day}-{slug}"
    folder = investigations_dir(root) / ident
    if folder.exists():
        raise LabError(f"{folder} exists")
    folder.mkdir(parents=True)
    one_line = " ".join(question.split()) or "none yet: the researcher chooses"
    (folder / "README.md").write_text(_README.format(
        ident=ident, question=one_line, lens=lens, topic=topic, data=",".join(tiers), day=day), encoding="utf-8")
    (folder / "log.md").write_text(_LOG.format(ident=ident), encoding="utf-8")
    (folder / "prereg.md").write_text(_PREREG, encoding="utf-8")
    return folder


def frozen_chains(entries: list[dict]) -> dict[tuple[str, str], list[str]]:
    """Each frozen file's hashes in ledger order, keyed by (investigation, file): the text as registered, then the
    text after each redaction of it. The file must hash to the last one."""
    chains: dict[tuple[str, str], list[str]] = {}
    for entry in entries:
        key = (str(entry.get("investigation")), str(entry.get("file")))
        if entry.get("event") == "prereg" and key not in chains:
            chains[key] = [str(entry.get("sha256"))]
        elif entry.get("event") == "redact" and key in chains and entry.get("from_sha256") == chains[key][-1]:
            chains[key].append(str(entry.get("sha256")))
    return chains


def register(folder: Path, file_name: str = "prereg.md", root: Path | None = None) -> str:
    """Freeze a preregistration: record its hash in the ledger. Registering the same text again is a no-op."""
    path = folder / file_name
    if not path.is_file():
        raise LabError(f"{path} does not exist")
    text = path.read_text(encoding="utf-8")
    if _PREREG_UNFILLED in text:
        raise LabError(f"{path} still holds the template's placeholder lines: fill it in before freezing it")
    digest = text_sha256(path)
    chain = frozen_chains(read_ledger(root)).get((folder.name, file_name))
    if chain:
        if digest in chain:
            return chain[0]
        raise LabError(f"{folder.name}/{file_name} was registered with other text: a frozen prereg never changes; "
                       "write an amendment file and register that")
    append_ledger({"event": "prereg", "investigation": folder.name, "file": file_name, "sha256": digest}, root)
    return digest


def registered_prereg(folder: Path, file_name: str, root: Path | None = None) -> str:
    """The frozen hash of a registered prereg whose text is as frozen (or as last redacted through `redact`);
    refused when unregistered or edited since."""
    path = folder / file_name
    chain = frozen_chains(read_ledger(root)).get((folder.name, file_name))
    if not chain:
        raise LabError(f"{folder.name}/{file_name} is not registered: run `python -m research.lab register "
                       f"{folder.name}` before any confirmatory analysis")
    if not path.is_file() or text_sha256(path) != chain[-1]:
        raise LabError(f"{folder.name}/{file_name} changed after it was registered: a confirmatory run needs the "
                       "plan exactly as frozen")
    return chain[0]


def redact(folder: Path, file_name: str, replacements: Sequence[tuple[str, str]], root: Path | None = None,
           environ: dict[str, str] | None = None) -> tuple[str, str]:
    """Replace text the public repository must not show in one of an investigation's files, frozen or not; the
    original goes to `<private>/<id>/redacted/`, and a `redact` line records the hashes before and after.

    Refused when a frozen file is not as frozen (or as last redacted), or when a text to replace is absent; the
    refusal never echoes the text, which may be the private detail itself."""
    path = (folder / file_name).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        raise LabError(f"{folder.name}/{file_name}: not a file of this investigation")
    if not replacements:
        raise LabError("name at least one text to replace: --replace OLD NEW")
    chain = frozen_chains(read_ledger(root)).get((folder.name, file_name))
    before = text_sha256(path)
    if chain and before != chain[-1]:
        raise LabError(f"{folder.name}/{file_name} changed after it was frozen: restore the frozen text, then redact")
    original = path.read_bytes()
    text = original.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    for number, (old, new) in enumerate(replacements, start=1):
        if not old or old not in text:
            raise LabError(f"{folder.name}/{file_name}: replacement {number}'s text is not in the file")
        text = text.replace(old, new)
    keep = private_root(environ) / folder.name / "redacted"
    keep.mkdir(parents=True, exist_ok=True)
    (keep / f"{file_name.replace('/', '_')}.{before[:12]}").write_bytes(original)
    path.write_text(text, encoding="utf-8", newline="\n")
    after = text_sha256(path)
    append_ledger({"event": "redact", "investigation": folder.name, "file": file_name, "from_sha256": before,
                   "sha256": after, "replacements": len(replacements)}, root)
    return before, after


def public_command(command: Sequence[str], private: Path) -> str:
    """A command as the ledger keeps it, free of local paths: the private folder written `$LAB_PRIVATE_ROOT`, the
    interpreter running the lab `python`, the repository's root `.` and the home folder `~`."""
    text = " ".join(command)
    for local, public in ((str(private), "$LAB_PRIVATE_ROOT"), (sys.executable, "python"), (str(ROOT), "."),
                          (str(Path.home()), "~")):
        if len(local) > 1:
            text = text.replace(local, public)
    return text


def earlier_confirms(folder: Path, name: str, root: Path | None = None) -> list[dict]:
    return [e for e in read_ledger(root) if e.get("event") == "confirm"
            and e.get("investigation") == folder.name and e.get("name") == name]


# ── checks ──────────────────────────────────────────────────────────────────────────────────────────────────────


def check_tree(root: Path | None = None) -> list[str]:
    """research/ holds only text the public repository can show; the offences, one line each."""
    base = research_dir(root)
    offences: list[str] = []
    if not base.is_dir():
        return offences
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(base.parent).as_posix()
            if path.parent == base and name in (LEDGER_NAME, LOCK_NAME):
                if name == LEDGER_NAME and path.stat().st_size > MAX_FILE_BYTES * 5:
                    offences.append(f"{rel}: over {MAX_FILE_BYTES * 5:,} bytes; the ledger holds hashes, not output")
                continue
            if path.suffix.lower() not in TEXT_SUFFIXES:
                offences.append(f"{rel}: research/ keeps text only ({', '.join(TEXT_SUFFIXES)}); data, figures and "
                                "archives go to the private folder, synthetic data as its generator and seed")
            elif path.stat().st_size > MAX_FILE_BYTES:
                offences.append(f"{rel}: {path.stat().st_size:,} bytes, over {MAX_FILE_BYTES:,}: output belongs "
                                "in the private folder")
    for path in _text_files(base):
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if _HOME_PATH.search(line):
                offences.append(f"{path.relative_to(base.parent).as_posix()}:{number}: names a home folder; write a "
                                "path from the repository's root, `~` or `$LAB_PRIVATE_ROOT`")
                break
    return offences


def _text_files(base: Path) -> Iterator[Path]:
    """The text research/ shows (its notes, code and ledger), not the lock or tool folders."""
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIPPED_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() in TEXT_SUFFIXES or (path.parent == base and name == LEDGER_NAME):
                if path.stat().st_size <= MAX_FILE_BYTES * 5:
                    yield path


def check_investigations(root: Path | None = None) -> list[str]:
    offences: list[str] = []
    for folder, fields in iter_investigations(root):
        rel = f"research/investigations/{folder.name}"
        if fields is None:
            offences.append(f"{rel}/README.md: missing, or opens with no front matter")
            continue
        missing = [k for k in REQUIRED_KEYS if not fields.get(k)]
        if missing:
            offences.append(f"{rel}/README.md: front matter lacks {', '.join(missing)}")
        if fields.get("id") and fields["id"] != folder.name:
            offences.append(f"{rel}/README.md: id {fields['id']!r} is not the folder's name")
        if fields.get("status") and fields["status"] not in STATUSES:
            offences.append(f"{rel}/README.md: status {fields['status']!r} is not one of {', '.join(STATUSES)}")
        tiers = [t.strip() for t in fields.get("data", "").split(",") if t.strip()]
        if any(t not in DATA_TIERS for t in tiers):
            offences.append(f"{rel}/README.md: data {fields.get('data')!r} names a tier outside "
                            f"{', '.join(DATA_TIERS)}")
    return offences


def check_ledger(root: Path | None = None) -> list[str]:
    """Every frozen prereg is as frozen or as last redacted through `redact`, every redaction starts from its file's
    current text, and every confirmatory run names a prereg registered before it."""
    try:
        entries = read_ledger(root)
    except LabError as exc:
        return [f"research/{exc}"]
    offences: list[str] = []
    chains: dict[tuple[str, str], list[str]] = {}
    first_line: dict[tuple[str, str], int] = {}
    frozen: dict[str, set[str]] = {}
    for entry in entries:
        where = f"research/{LEDGER_NAME} line {entry['_line']}"
        event = entry.get("event")
        investigation = entry.get("investigation")
        if not isinstance(investigation, str) or not investigation:
            offences.append(f"{where}: names no investigation")
            continue
        key = (investigation, str(entry.get("file", "")))
        if event == "prereg":
            if key in chains:
                if entry.get("sha256") not in chains[key]:
                    offences.append(f"{where}: {investigation}/{key[1]} registered a second time with other text")
                continue
            chains[key] = [str(entry.get("sha256"))]
            first_line[key] = entry["_line"]
            frozen.setdefault(investigation, set()).add(str(entry.get("sha256")))
        elif event == "redact":
            if key in chains:
                if entry.get("from_sha256") != chains[key][-1]:
                    offences.append(f"{where}: redacts {investigation}/{key[1]} from a text that was not its "
                                    "current one")
                else:
                    chains[key].append(str(entry.get("sha256")))
        elif event == "confirm":
            if entry.get("prereg_sha256") not in frozen.get(investigation, set()):
                offences.append(f"{where}: a confirmatory run of {investigation} under no prereg registered "
                                "before it")
        else:
            offences.append(f"{where}: unknown event {event!r}")
    for key, chain in chains.items():
        where = f"research/{LEDGER_NAME} line {first_line[key]}"
        path = investigations_dir(root) / key[0] / key[1]
        if not path.is_file():
            offences.append(f"{where}: {key[0]}/{key[1]} is gone; a frozen prereg stays")
        elif text_sha256(path) != chain[-1]:
            offences.append(f"{where}: {key[0]}/{key[1]} changed after it was frozen; restore it, put a change of "
                            "plan in an amendment file and take out private text with `python -m research.lab "
                            "redact`")
    return offences


def check_all(root: Path | None = None) -> list[str]:
    return [*check_tree(root), *check_investigations(root), *check_ledger(root)]


# ── templates ───────────────────────────────────────────────────────────────────────────────────────────────────

_PREREG_UNFILLED = "<!-- fill in -->"

_README = """---
id: {ident}
question: {question}
lens: {lens}
topic: {topic}
status: open
data: {data}
started: {day}
---

# {question}

The investigation's summary, kept current by its researcher: what is being tested and why it matters for an
athlete or for traen, what was found, at which evidence level (research/README.md, "Evidence"), and what is
left open. The working record is `log.md`; the frozen plan `prereg.md`; the claim, once there is one,
`finding.md`; the review `review.md`.
"""

_LOG = """# Log: {ident}

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.
"""

_PREREG = f"""# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

## Hypothesis
{_PREREG_UNFILLED} The claim, stated so that a result could show it false.

## What would refute it
{_PREREG_UNFILLED} The observation that would count against it, with its threshold.

## Data and split
{_PREREG_UNFILLED} Source and tier; the exploration window and the held-out window (or independent data) the
confirmatory analysis uses; what is excluded and why. Name a window by a calendar boundary or by its rule ("from
the first day traen holds a threshold speed"), never by a date tied to the athlete (a test, an illness, a race):
the script finds that date in the private data, and this file is public once frozen.

## Baseline
{_PREREG_UNFILLED} What the claim is compared with: traen's current method where one exists, and a naive one.

## Analysis
{_PREREG_UNFILLED} The exact procedure, the primary metric, the test or interval, how many comparisons and their
correction, the script that runs it.

## Power
{_PREREG_UNFILLED} What this design can decide: the effect it has a fair chance to detect, or the bound it can set,
on the held-out data's size and spread (simulate it on the exploration data where no formula fits). A design that
cannot decide is redesigned or dropped, not run.

## Decision rule
{_PREREG_UNFILLED} What result supports, refutes or leaves the hypothesis undecided.
"""
